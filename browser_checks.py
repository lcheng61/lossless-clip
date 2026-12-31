"""Run with Playwright for Python and Google Chrome installed."""
import json
import subprocess

import clip
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright
from test_clip import fixture


def check(page, root):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(8000)
    page.goto(Path("index.html").resolve().as_uri())
    page.evaluate("""() => {
      window.micCalls = 0;
      window.webkitSpeechRecognition = class { start() { window.micCalls++ } };
    }""")
    for pattern in ("testsrc", "color"):
        video = root / (pattern + ".mp4")
        fixture(video, pattern=pattern)
        page.set_input_files("#file-input", video)
        page.wait_for_function("state.duration === 4 && timelineCanvas.width > 0")
        assert page.is_disabled("#btn-undo")
        assert page.inner_text("#key-toggle") == "Show I-frames"
        page.click("#key-toggle")
        page.wait_for_function("keyTimes !== null")
        assert page.evaluate("keyTimes") == [0, 1, 2, 3]
        assert page.inner_text("#key-toggle") == "Hide I-frames"
        pixel = "timelineCanvas.getContext('2d').getImageData(Math.floor(timelineCanvas.width/4)+1,5,1,1).data[2]"
        assert page.evaluate(pixel) == 176
        page.click("#key-toggle")
        assert page.evaluate(pixel) != 176
        assert page.evaluate("state.segments[0].keep")
        canvas = page.locator("#timeline-canvas")
        box = canvas.bounding_box()
        assert box["width"] > 100
        page.mouse.move(box["x"] + 10, box["y"] + 20)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"]/2, box["y"] + 20, steps=5)
        page.mouse.up()
        assert page.evaluate("state.segments[0].keep")
        assert page.is_disabled("#btn-undo")
        page.click("#btn-cut-here")
        page.click("#btn-cut-here")  # duplicate cut should not use an undo step
        page.locator(".seg-toggle").last.click()
        before = page.evaluate("state.segments")
        assert len(before) == 2 and not before[1]["keep"]
        canvas.click(position={"x": 12, "y": 12})
        assert page.evaluate("buildKeepList()") == []
        page.keyboard.press("Control+z")
        assert page.evaluate("state.segments") == before
        page.click("#deep-analyze-btn")
        page.wait_for_function("!state.analyzing")
        assert page.evaluate("state.segments") != before
        page.click("#btn-undo")
        assert page.evaluate("state.segments") == before
        assert page.locator(".seg-toggle").last.inner_text() == "Remove"
        assert "Segment 1" in page.inner_text("#ffmpeg-code-block")
        page.keyboard.press("Meta+z")
        assert page.evaluate("buildKeepList()") == [{"start": 0, "end": 4}]
        page.click("#btn-undo")
        assert page.locator(".seg-toggle").count() == 1
        assert page.is_disabled("#btn-undo")
        page.click("#analyze-btn")
        page.wait_for_function("!state.analyzing")
        status = page.inner_text("#analysis-status")
        assert ("No issues detected" if pattern == "testsrc" else "Flagged 1 segment") in status
        print(pattern, page.evaluate("state.segments"))
        assert page.evaluate("timelineCanvas.width > 0 && micCalls === 0")
        assert page.evaluate("state.segments.length === 1")
        assert page.evaluate("state.segments[0].keep") == (pattern == "testsrc")
        if pattern == "color":
            page.click(".seg-toggle")
        page.evaluate("previewVideo.currentTime = 2")
        page.click("#btn-cut-here")
        assert page.locator(".seg-toggle").count() == 2
        page.locator(".seg-toggle").last.click()
        page.locator("#smart-cut").check()
        assert "--smart-cut" in page.inner_text("#ffmpeg-code-block")
        with page.expect_download() as info:
            page.click("#btn-download-json")
        data = json.loads(info.value.path().read_text())
        assert data["export_mode"] == "smart"
        page.locator("#smart-cut").uncheck()
        assert data["keep"] == [{"start": 0, "end": 2}], data
        page.set_viewport_size({"width": 650, "height": 800})
        page.wait_for_function("timelineCanvas.width === timelineCanvas.offsetWidth * devicePixelRatio")
    page.evaluate("""() => {
      rawSegs.push({start: 1, end: 2, reason: 'blur', confidence: 1},
                   {start: 1, end: 2.5, reason: 'exposure', confidence: 1},
                   {start: 3, end: 5, reason: 'blur', confidence: 1});
      mergeSegments();
      renderTimeline();
    }""")
    assert page.evaluate("buildKeepList()") == [
        {"start": 0, "end": 1}, {"start": 2.5, "end": 3}]
    canvas.click(position={"x": 10, "y": 10})
    assert page.evaluate("buildKeepList()") == [{"start": 2.5, "end": 3}]
    for ext, gop in [('mov', 17), ('mp4', 1)]:
        path = root / ('markers.' + ext)
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=size=160x90:duration=2:rate=30000/1001',
                        '-c:v', 'libx264', '-g', str(gop), path], check=True)
        expected, _ = clip.probe_video(path)
        times = page.evaluate("""async bytes =>
            syncTimes(new Blob([new Uint8Array(bytes)]))""", list(path.read_bytes()))
        assert len(times) == len(expected)
        assert all(abs(t-u) < 1e-6 for t, u in zip(times, expected))
    page.evaluate("""() => {
      HTMLMediaElement.prototype.load = function() {
        this.dispatchEvent(new Event('error'));
      };
    }""")
    page.click("#analyze-btn")
    page.wait_for_function("!state.analyzing")
    assert "Analysis failed" in page.inner_text("#analysis-status")
    assert page.evaluate("buildKeepList()") == [{"start": 2.5, "end": 3}]
    assert canvas.is_visible() and page.is_enabled("#analyze-btn")
    page.click("#btn-undo")
    assert page.evaluate("buildKeepList()") == [
        {"start": 0, "end": 1}, {"start": 2.5, "end": 3}]
    assert not errors, errors


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        check(browser.new_page(), Path(directory))
        browser.close()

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
        fixture(video, pattern=pattern, gop=15)
        page.set_input_files("#file-input", video)
        page.wait_for_function("state.duration === 4 && timelineCanvas.width > 0")
        assert page.is_disabled("#btn-undo")
        assert page.is_disabled("#btn-redo")
        assert page.inner_text("#key-toggle") == "Show Key Frames"
        page.click("#key-toggle")
        page.wait_for_function("keyTimes !== null")
        assert page.evaluate("keyTimes") == [0, .5, 1, 1.5, 2, 2.5, 3, 3.5]
        assert page.inner_text("#key-toggle") == "Hide Key Frames"
        pixel = "timelineCanvas.getContext('2d').getImageData(Math.floor(timelineCanvas.width/4)+1,5,1,1).data[2]"
        assert page.evaluate(pixel) == 176
        page.click("#key-toggle")
        assert page.evaluate(pixel) != 176
        assert page.evaluate("state.segments[0].keep")
        canvas = page.locator("#timeline-canvas")
        canvas.scroll_into_view_if_needed()
        box = canvas.bounding_box()
        assert box["width"] > 100
        page.mouse.move(box["x"] + 10, box["y"] + 20)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"]/2, box["y"] + 20, steps=5)
        page.mouse.up()
        assert page.evaluate("state.segments[0].keep")
        assert page.is_disabled("#btn-undo")
        def mark(fraction):
            canvas.click(position={"x": min(box["width"] - 1, box["width"] * fraction), "y": 25})

        def scrub(fraction, target):
            canvas.scroll_into_view_if_needed()
            rect = canvas.bounding_box()
            page.mouse.move(rect["x"] + rect["width"] * fraction, rect["y"] + 20)
            page.wait_for_function("previewVideo.paused && !previewVideo.seeking")
            time = page.evaluate("previewVideo.currentTime")
            assert abs(time - target) < .02, time
            page.wait_for_timeout(200)
            assert page.evaluate("previewVideo.currentTime") == time

        page.evaluate("previewVideo.play()")
        scrub(.31, 1.24)
        page.mouse.move(0, 0)
        assert page.evaluate("previewVideo.paused && !previewVideo.muted")
        mark(.25)
        assert page.evaluate("anchor !== null && state.segments.length === 1")
        page.keyboard.press("Escape")
        assert page.evaluate("anchor === null")
        mark(.28)
        mark(.29)
        assert page.evaluate("anchor === 1 && state.segments.length === 1")
        mark(.47)
        before = page.evaluate("state.segments")
        assert before[1]["start"] == 1 and before[1]["end"] == 2
        assert len(before) == 3 and not before[1]["keep"]
        mark(.375)
        assert page.evaluate("buildKeepList()") == [{"start": 0, "end": 4}]
        page.keyboard.press("Control+z")
        assert page.evaluate("state.segments") == before
        page.click("#btn-redo")
        assert page.is_disabled("#btn-redo")
        assert page.evaluate("buildKeepList()") == [{"start": 0, "end": 4}]
        page.click("#btn-undo")
        mark(0)
        mark(.125)
        assert page.is_disabled("#btn-redo")
        mark(.875)
        mark(1)
        original_url = page.evaluate("previewVideo.src")
        saved = page.evaluate("buildKeepList()")
        assert len(saved) == 2
        page.click("#cut-preview")
        assert page.inner_text("#cut-preview") == "Uncut the clip"
        assert page.is_hidden("#segments-section")
        assert page.evaluate("timelineDuration() === state.duration && clean.duration === 2")
        assert page.evaluate("previewVideo.src") == original_url
        assert page.evaluate("buildKeepList()") == saved
        assert page.evaluate("timelineCanvas.getContext('2d').getImageData(Math.floor(timelineCanvas.width*.375),30,1,1).data[0]") in (108, 109)
        assert page.is_visible("#preview-section #clean-play")
        scrub(.4, 1.6)
        assert page.evaluate("getComputedStyle(videoFrame, '::after').opacity") == '0.5'
        scrub(.625, 2.5)
        assert page.evaluate("getComputedStyle(videoFrame, '::after').opacity") == '0'
        mark(.625)
        assert abs(page.evaluate("previewVideo.currentTime") - 2.5) < .03
        mark(0)
        page.click("#clean-play")
        page.wait_for_function("!previewVideo.paused")
        scrub(.175, .7)
        page.click("#clean-play")
        page.wait_for_function("previewVideo.currentTime >= 2 && !previewVideo.paused", timeout=1400)
        page.wait_for_function("clean.finished && previewVideo.paused")
        assert abs(page.evaluate("previewVideo.currentTime") - 3.5) < .03
        page.click("#cut-preview")
        assert page.is_visible("#segments-section")
        assert page.evaluate("timelineCanvas.getContext('2d').getImageData(Math.floor(timelineCanvas.width*.375),30,1,1).data[0]") == 217
        assert page.evaluate("buildKeepList()") == saved
        page.click("#btn-undo")
        page.click("#btn-undo")
        assert page.evaluate("state.segments") == before
        page.keyboard.press("Control+Shift+z")
        page.keyboard.press("Control+y")
        assert page.evaluate("buildKeepList()") == saved
        assert page.is_disabled("#btn-redo")
        page.click("#btn-undo")
        page.click("#btn-undo")
        page.locator(".seg-toggle").nth(1).click()
        page.keyboard.press("Control+z")
        assert page.evaluate("state.segments") == before
        page.click("#deep-analyze-btn")
        page.wait_for_function("!state.analyzing")
        analyzed = page.evaluate("state.segments")
        assert analyzed != before
        page.click("#btn-undo")
        page.keyboard.press("Meta+Shift+z")
        assert page.evaluate("state.segments") == analyzed
        assert "Deep analysis complete" in page.inner_text("#analysis-status")
        page.click("#btn-undo")
        assert page.evaluate("state.segments") == before
        assert page.locator(".seg-toggle").nth(1).inner_text() == "Remove"
        page.locator("#export-section details").evaluate("el => el.open = true")
        assert "Segment 1" in page.inner_text("#ffmpeg-code-block")
        page.keyboard.press("Meta+z")
        assert page.evaluate("buildKeepList()") == [{"start": 0, "end": 4}]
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
        mark(.5)
        mark(1)
        assert page.locator(".seg-toggle").count() == 2
        page.locator("#smart-cut").check()
        assert "--smart-cut" in page.inner_text("#ffmpeg-code-block")
        page.evaluate('window.showSaveFilePicker = undefined')
        page.click("#btn-download-json")
        page.click('#cuts-dialog [value="cancel"]')
        page.wait_for_function('!btnDownloadJson.disabled')
        page.click("#btn-download-json")
        with page.expect_download() as info:
            page.click('#cuts-dialog [value="download"]')
        data = json.loads(info.value.path().read_text())
        assert data["export_mode"] == "smart"
        page.locator("#smart-cut").uncheck()
        assert data["keep"] == [{"start": 0, "end": 2}], data
        page.click("#btn-undo")
        assert page.is_enabled("#btn-redo")
        page.set_viewport_size({"width": 650, "height": 800})
        page.wait_for_function("timelineCanvas.width === timelineCanvas.offsetWidth * devicePixelRatio")
    page.evaluate("""() => {
      rawSegs.push({start: 1, end: 2, reason: 'blur', confidence: 1},
                   {start: 1.08, end: 2.41, reason: 'exposure', confidence: 1},
                   {start: 3, end: 5, reason: 'blur', confidence: 1});
      mergeSegments();
      renderTimeline();
    }""")
    assert page.evaluate("buildKeepList()") == [
        {"start": 0, "end": 1}, {"start": 2.5, "end": 3}]
    mark(0)
    mark(.25)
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

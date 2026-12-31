"""Browser-only MP4 export, with FFmpeg as an independent test oracle."""
import json
from pathlib import Path
import subprocess
import tempfile

from playwright.sync_api import sync_playwright


def media(*args):
    return subprocess.check_output(['ffmpeg', '-v', 'error', '-xerror', *args])


def make_video(path, hevc=False, audio=True, rate='30'):
    media('-f', 'lavfi', '-i', f'testsrc2=size=320x180:rate={rate}:duration=5',
          *(['-f', 'lavfi', '-i', 'aevalsrc=0.25*sin(2*PI*(220+220*floor(t))*t):s=48000:d=5',
             '-c:a', 'aac'] if audio else []),
          '-c:v', 'libx265' if hevc else 'libx264', '-g', '30',
          *(['-pix_fmt', 'yuv420p10le', '-x265-params', 'open-gop=0:log-level=error'] if hevc else ['-sc_threshold', '0']),
          path)


def frames(path):
    data = media('-i', path, '-an', '-fps_mode', 'passthrough', '-f', 'framemd5', '-')
    return [line.split(b',')[-1] for line in data.splitlines() if not line.startswith(b'#')]


def check(page, root):
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.set_default_timeout(8000)
    origin = 'https://editor.test/'
    for path in ['index.html', 'keyframes.js', 'browser-export.js', 'vendor/mediabunny.min.js',
                 'quality.js', 'quality-model.js']:
        page.route(origin + path, lambda route: route.fulfill(path=route.request.url[len(origin):]))
    page.goto(origin + 'index.html')
    page.evaluate('window.showSaveFilePicker = undefined')
    requests = []
    page.on('request', lambda r: requests.append(r.url))
    path = root / 'source.mp4'
    make_video(path)
    page.set_input_files('#file-input', path)
    page.wait_for_function('keyTimes !== null')
    page.evaluate("""() => {
      rawSegs.push({start:0,end:1,reason:'blur',confidence:1},
                   {start:2,end:3,reason:'blur',confidence:1},
                   {start:4,end:5,reason:'blur',confidence:1});
      mergeSegments(); refreshEdit();
    }""")
    page.evaluate("""async () => {
      const root = await navigator.storage.getDirectory();
      window.jsonHandle = await root.getFileHandle('my-edit.json', {create:true});
      window.showSaveFilePicker = async opts => {
        window.pickerName = opts.suggestedName;
        return jsonHandle;
      };
    }""")
    page.click('#btn-download-json')
    page.wait_for_function('!btnDownloadJson.disabled')
    assert page.evaluate('pickerName') == 'cuts.json'
    assert page.evaluate("async () => JSON.parse(await (await jsonHandle.getFile()).text()).keep") == [
        {'start': 1, 'end': 2}, {'start': 3, 'end': 4}]
    page.evaluate("""() => { window.showSaveFilePicker = async () => {
      throw new DOMException('Dismissed', 'AbortError');
    }; }""")
    page.click('#btn-download-json')
    page.wait_for_function('!btnDownloadJson.disabled')
    page.evaluate('window.showSaveFilePicker = undefined')
    page.click('#export-lossless')
    page.wait_for_function("cutsDialog.open && cutsDialog.returnValue === 'cancel'")
    page.click('#cuts-dialog [value=download]')
    page.wait_for_function('!saving')
    assert 'download started' in page.evaluate('saveStatus.textContent')
    page.evaluate('''() => {
      window.showSaveFilePicker = undefined;
      const canShare = navigator.canShare;
      Object.defineProperty(navigator, 'canShare', {value: ({files}) => files?.[0]?.type === 'video/mp4'});
      window.shareCalls = [];
      navigator.share = async payload => shareCalls.push(payload.files[0].name);
    }''')
    page.evaluate('window.showSaveFilePicker = undefined')
    original = frames(path)
    for mode in ['lossless', 'smart']:
        downloads = []
        page.once('download', lambda d: downloads.append(d))
        page.click('#export-' + mode)
        page.wait_for_function('cutsDialog.open')
        assert page.locator('#share-cuts').is_visible()
        with page.expect_download():
            page.click('#cuts-dialog [value=download]')
        page.wait_for_function('!saving')
        status = page.inner_text('#save-status')
        print(mode, status, flush=True)
        assert 'download started' in status, status
        if not downloads:
            page.wait_for_event('download')
        out = root / (mode + '.mp4')
        downloads[0].save_as(out)
        streams = json.loads(subprocess.check_output(['ffprobe', '-v', 'error',
            '-show_streams', '-of', 'json', out]))['streams']
        print([(s['codec_name'], s['start_time'], s['duration'], s['nb_frames']) for s in streams])
        assert [s['codec_name'] for s in streams] == ['h264', 'aac']
        assert all(abs(float(s['duration']) - 2) < .05 for s in streams)
        assert frames(out) == original[30:60] + original[90:120]
        # The two selected seconds carry distinct 440 Hz and 880 Hz tones.
        pcm = memoryview(media('-i', out, '-vn', '-ac', '1', '-ar', '48000',
                               '-f', 's16le', '-')).cast('h')
        for start, hz in [(0, 440), (48000, 880)]:
            window = pcm[start+4800:start+43200]
            crossings = sum(x < 0 <= y for x, y in zip(window, window[1:]))
            assert abs(crossings / .8 - hz) < 4, crossings
    # Use a real browser file stream, replacing only the native picker UI.
    page.evaluate("""async () => {
      const root = await navigator.storage.getDirectory();
      window.outputFile = await root.getFileHandle('direct.mp4', {create:true});
      window.showSaveFilePicker = async () => outputFile;
    }""")
    for hevc in (False, True):
        source = root / ('hevc.mp4' if hevc else 'fractional.mov')
        make_video(source, hevc=hevc, audio=False, rate='30000/1001')
        # Direct mux test also covers machines without an HEVC preview decoder.
        page.set_input_files('#file-input', source)
        result = page.evaluate("""async () => {
          const file = document.querySelector('#file-input').files[0];
          const times = await syncTimes(file);
          return await saveLocalMp4(file, [{start:0, end:times[1]},
            {start:times[2], end:times[4]}], 5.005, false, new AbortController().signal, () => {});
        }""")
        assert 'saved' in result
        with page.expect_download() as info:
            page.evaluate("""async () => {
              const a = document.createElement('a');
              a.href = URL.createObjectURL(await outputFile.getFile());
              a.download = 'direct.mp4';
              a.click();
            }""")
        out = root / ('direct-' + source.name + '.mp4')
        info.value.save_as(out)
        original = frames(source)
        assert frames(out) == original[:30] + original[60:120]
        print(source.name, 'disk export verified')
    assert cancel_preserves_file(page)
    assert not errors, errors
    assert not [url for url in requests if url.startswith('http')]


def cancel_preserves_file(page):
    return page.evaluate("""async () => {
      const original = await outputFile.getFile();
      const controller = new AbortController();
      try {
        await saveLocalMp4(document.querySelector('#file-input').files[0],
          [{start:0, end:5.005}], 5.005, false, controller.signal, () => controller.abort());
      } catch (error) {
        const after = await outputFile.getFile();
        return error.name === 'AbortError' && after.size === original.size &&
          after.lastModified === original.lastModified;
      }
      return false;
    }""")


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome')
        check(browser.new_page(), Path(directory))
        browser.close()

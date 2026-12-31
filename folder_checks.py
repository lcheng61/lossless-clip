"""Exercise a real folder input and browser-private output directory in Chrome."""
from pathlib import Path
import tempfile
from playwright.sync_api import sync_playwright
from test_clip import fixture
from export_checks import frames


def check(page, root):
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.set_default_timeout(8000)
    origin = 'https://editor.test/'
    for path in ['index.html', 'keyframes.js', 'browser-export.js', 'vendor/mediabunny.min.js',
                 'quality.js', 'quality-model.js']:
        page.route(origin + path, lambda route: route.fulfill(path=route.request.url[len(origin):]))
    page.goto(origin+'index.html')
    source = root / 'camera'
    source.mkdir()
    fixture(source / 'clip10.mp4', pattern='color')
    fixture(source / 'clip2.mp4')
    (source / 'notes.txt').write_text('ignore')
    (source / 'sub').mkdir()
    fixture(source / 'sub/clip2.mp4')
    page.evaluate('window.showDirectoryPicker = undefined')
    with page.expect_file_chooser() as picker:
        page.click('#open-folder')
    picker.value.set_files(source)
    page.wait_for_function('keyTimes !== null')
    assert page.locator('#video-list option').count() == 3
    assert page.text_content('#file-name-label') == 'clip2.mp4'
    assert page.is_disabled('#previous-video')
    page.evaluate("""() => {
      window.localFile = state.videoFile;
      window.showOpenFilePicker = async () => [{getFile: async () => localFile}];
    }""")
    page.click('#browse-btn')
    page.wait_for_function("batch.length === 1 && keyTimes !== null")
    page.evaluate("""async () => {
      const root = await navigator.storage.getDirectory();
      const source = await root.getDirectoryHandle('camera', {create:true});
      const sub = await source.getDirectoryHandle('sub', {create:true});
      for (const [dir, name] of [[source,'clip2.mp4'], [source,'clip10.mp4'], [sub,'clip2.mp4']]) {
        const handle = await dir.getFileHandle(name, {create:true});
        const writer = await handle.createWritable();
        await writer.write(localFile);
        await writer.close();
      }
      window.showDirectoryPicker = async ({mode}) => {
        if (mode !== 'read') throw Error('Source must be read-only');
        return source;
      };
    }""")
    page.click('#open-folder')
    page.wait_for_function("batch.length === 3 && keyTimes !== null")
    assert page.locator('#video-list option').last.text_content() == 'camera/sub/clip2.mp4'
    page.evaluate("""() => {
      rawSegs.push({start:1, end:3, reason:'manual', confidence:1});
      mergeSegments(); refreshEdit();
    }""")
    page.click('#next-video')
    page.wait_for_function('keyTimes !== null')
    assert page.text_content('#file-name-label') == 'clip10.mp4'
    assert page.evaluate('buildKeepList()') == [{'start':0,'end':4}]
    page.select_option('#video-list', index=2)
    page.wait_for_function('keyTimes !== null')
    assert page.is_disabled('#next-video')
    assert page.evaluate('buildKeepList()') == [{'start':0,'end':4}]
    page.select_option('#video-list', index=0)
    page.wait_for_function('keyTimes !== null')
    assert page.evaluate('buildKeepList()') == [{'start':0,'end':1},{'start':3,'end':4}]
    page.evaluate("""() => {
      window.showDirectoryPicker = async ({mode}) => {
        if (mode !== 'readwrite') throw Error('Expected folder write access');
        const root = await navigator.storage.getDirectory();
        return root.getDirectoryHandle('exports', {create:true});
      };
    }""")
    page.click('#choose-destination')
    page.wait_for_function('destination !== null')
    for i, button in enumerate(['export-lossless', 'export-smart']):
        page.click('#'+button)
        page.wait_for_function('!saving')
        expected = ['clip2_cut.mp4','clip2_cut (2).mp4'][i]
        status = page.inner_text('#save-status')
        assert expected in status, status
    with page.expect_download() as info:
        page.evaluate("""async () => {
          const a = document.createElement('a');
          a.download = 'saved.mp4';
          a.href = URL.createObjectURL(await (await destination.getFileHandle('clip2_cut.mp4')).getFile());
          a.click();
        }""")
    info.value.save_as(root/'saved.mp4')
    original = frames(source/'clip2.mp4')
    assert frames(root/'saved.mp4') == original[:30] + original[90:]
    page.click('#next-video')
    page.wait_for_function('keyTimes !== null')
    assert page.evaluate("destination.name === 'exports'")
    assert page.evaluate("""async () => {
      const controller = new AbortController();
      try {
        await saveLocalMp4(state.videoFile, buildKeepList(), state.duration, false,
          controller.signal, () => controller.abort(), destination);
      } catch (error) {
        const names = [];
        for await (const name of destination.keys()) names.push(name);
        return error.name === 'AbortError' && names.length === 2 && !names.includes('clip10_cut.mp4');
      }
      return false;
    }""")
    page.click('#clear-destination')
    assert page.evaluate('destination === null')
    assert not errors, errors
    print('Folder selection, switching, draft restore, output names and decoded frames passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome')
        check(browser.new_page(), Path(directory))
        browser.close()

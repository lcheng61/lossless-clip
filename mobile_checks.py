"""Playwright touch checks. Install Chromium/Chrome and WebKit before running."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright
from test_clip import fixture


def drag(page, start, end, vertical=False):
    # CDP touch input exercises browser scrolling and compatibility clicks.
    rect = page.locator('#timeline-canvas').bounding_box()
    client = page.context.new_cdp_session(page)
    for i in range(11):
        fraction = start + (end - start) * i / 10
        point = {'x': rect['x'] + rect['width'] * fraction,
                 'y': rect['y'] + rect['height']/2 - (10*i if vertical else 0)}
        client.send('Input.dispatchTouchEvent', {
            'type': 'touchMove' if i else 'touchStart', 'touchPoints': [point]})
    client.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
    client.detach()
    page.wait_for_timeout(300)


def check(browser, path, width, height):
    page = browser.new_page(viewport=dict(width=width, height=height),
                            device_scale_factor=2, is_mobile=True, has_touch=True)
    page.set_default_timeout(6000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(Path('index.html').resolve().as_uri())
    page.evaluate('window.showOpenFilePicker = undefined')
    with page.expect_file_chooser() as picker:
        page.tap('#browse-btn')
    picker.value.set_files(path)
    canvas = page.locator('#timeline-canvas')
    canvas.wait_for()
    page.wait_for_function('keyTimes && previewVideo.readyState >= 1')
    assert page.evaluate('previewVideo.playsInline')
    assert 'Drag' in page.inner_text('#timeline-hint')

    def layout():
        page.wait_for_timeout(350)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert page.evaluate('timelineCanvas.height === timelineCanvas.offsetHeight * devicePixelRatio')
        assert page.evaluate('timelineCanvas.width === timelineCanvas.offsetWidth * devicePixelRatio')
        assert page.evaluate("""[...document.querySelectorAll('.btn,.seg-toggle')]
          .every(el => !el.offsetWidth || el.offsetHeight >= 44)""")
        print(browser.browser_type.name, page.viewport_size, canvas.bounding_box(), flush=True)

    def tap(f):
        canvas.tap(position={'x': canvas.bounding_box()['width']*f, 'y': 26})

    layout()
    if browser.browser_type.name == 'chromium':
        canvas.scroll_into_view_if_needed()
        drag(page, .1, .72)
        assert page.evaluate('previewVideo.paused && Math.abs(previewVideo.currentTime - 2.88)<.03')
        assert page.evaluate('anchor === null && !undoStack.length')
        start = page.evaluate('scrollY')
        drag(page, .5, .5, vertical=True)
        assert page.evaluate('scrollY') > start
        assert page.evaluate('anchor === null && !undoStack.length')
    tap(.25)
    page.tap('#cancel-mark')
    assert page.evaluate('anchor === null')
    tap(.25)
    if browser.browser_type.name == 'chromium':
        drag(page, .3, .8)
        assert page.evaluate('anchor === 1 && !undoStack.length')
    tap(.75)
    assert page.evaluate('buildKeepList()') == [{'start':0,'end':1},{'start':3,'end':4}]
    page.tap('#btn-undo')
    page.tap('#btn-redo')
    page.tap('#key-toggle')
    page.set_viewport_size(dict(width=height,height=width))
    layout()
    page.tap('#cut-preview')
    assert page.is_visible('#clean-play')
    if browser.browser_type.name == 'chromium':
        canvas.scroll_into_view_if_needed()
        drag(page, .2, .6)
        assert page.evaluate("previewVideo.paused && videoFrame.classList.contains('removed')")
    page.tap('#cut-preview')
    tap(.5)
    assert page.evaluate('buildKeepList()') == [{'start':0,'end':4}]
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
        path = Path(directory) / ('a-long-camera-file-name-' * 4 + '.mp4')
        fixture(path, gop=15)
        for engine in (pw.chromium, pw.webkit):
            browser = engine.launch(**({'channel': 'chrome'} if engine == pw.chromium else {}))
            for width, height in [(390,844), (820,1180), (320,568)]:
                check(browser, path, width, height)
            browser.close()

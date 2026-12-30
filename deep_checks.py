"""Exercise the local quality model with generated video in Chrome."""
from pathlib import Path
import subprocess
import tempfile

from playwright.sync_api import sync_playwright


def check(page, root):
    page.set_default_timeout(10000)
    page.goto(Path('index.html').resolve().as_uri())
    requests = []
    page.on('request', lambda req: requests.append(req.url))
    for name, effect in [('clean', 'null'), ('noise', 'noise=alls=90:allf=u'),
                         ('blur', 'gblur=sigma=2.5')]:
        path = root / (name + '.mp4')
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=size=640x360:duration=2:rate=12', '-vf', effect,
                        '-c:v', 'libx264', '-crf', '12', path], check=True)
        page.set_input_files('#file-input', path)
        page.wait_for_function('!deepBtn.disabled')
        for button in ['#analyze-btn', '#deep-analyze-btn']:
            page.click(button)
            page.wait_for_function('!state.analyzing')
            segments = page.evaluate('state.segments')
            print(name, button, segments)
            expected = {
                'clean': ('full', 'full'),
                'noise': ('full', 'noise'),
                'blur': ('blur', 'soft'),
            }[name][int(button == '#deep-analyze-btn')]
            assert len(segments) == 1 and segments[0]['reason'] == expected
            assert segments[0]['keep'] == (expected == 'full')
            assert 'complete' in page.inner_text('#analysis-status')
            assert page.is_enabled('#analyze-btn') and page.is_enabled('#deep-analyze-btn')
    assert not [url for url in requests if url.startswith('http')]


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as d, sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome')
        check(browser.new_page(), Path(d))
        browser.close()

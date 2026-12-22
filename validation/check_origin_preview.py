"""Exercise the private Origin preview renderer with no COM or page access."""
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys

from PIL import Image


def render(exe, images, valid=True):
    result = subprocess.run([exe, '--origin-preview'], input=json.dumps(images).encode(),
                            capture_output=True, timeout=65, creationflags=subprocess.CREATE_NO_WINDOW)
    if not valid:
        assert result.returncode != 0 and not result.stdout
        return
    assert result.returncode == 0, result.stderr
    image = Image.open(BytesIO(result.stdout))
    image.load()
    return image.convert('RGB')


def verify(exe):
    svg = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 300" width="600" height="300">
  <text x="50" y="60" font-size="20">Time (h)</text>
  <path d="M 50,43 L 124,43" style="stroke:black;stroke-width:2;stroke-linecap:butt"/>
  <path d="M 50,155 L 480,155" style="stroke:red;stroke-width:2;stroke-linecap:butt"/>
</svg>"""
    image = render(exe, [svg])
    assert image.size == (2400, 1200)
    assert image.getpixel((470, 172)) == (255, 255, 255), 'Extra overline remains'
    assert image.getpixel((400, 620)) == (255, 0, 0), 'Source graph segment lost'
    assert image.crop((195, 180, 480, 264)).convert('L').getextrema()[0] < 80
    pair = render(exe, [svg, svg])
    assert pair.size == (2800, 700)
    assert pair.crop((0, 0, 1400, 700)).tobytes() == pair.crop((1400, 0, 2800, 700)).tobytes()
    for invalid in (svg.replace('</svg>', '<script>1</script></svg>'),
                    svg.replace('stroke:red', 'stroke:url(https://example.invalid/x)'), '<svg>'):
        render(exe, [invalid], False)
    print('Origin previews: cleaned text, retained curve, both panels and rejected unsafe input')


if __name__ == '__main__':
    verify(Path(sys.argv[1]).resolve())

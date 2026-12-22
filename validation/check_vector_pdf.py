"""Validate the standalone native SVG to PDF converter without a GUI.
Set VECTOR_PDF_TEST_BIN to the test executable if it is not dist/EchemSpan.exe.
Requires Pillow, Poppler pdfinfo/pdftoppm, and pypdf (in the venv or
build/vector-pdf/pylibs).
"""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import sys

ROOT = Path(__file__).resolve().parents[1]
TEMP = ROOT / "build" / "vector-pdf"
BIN = Path(os.environ.get("VECTOR_PDF_TEST_BIN", ROOT / "dist" / "EchemSpan.exe"))
TEMP.mkdir(parents=True, exist_ok=True)
WORK = Path(tempfile.mkdtemp(prefix="run-", dir=TEMP))
svg = WORK / "fixture.svg"
pdf = WORK / "fixture.pdf"
node = r'''
require('./prototype/ui/chart.js');
require('./prototype/ui/vector.js');
const fs=require('fs');
let count=Number(process.argv[2]||5000);
let x=Array.from({length:count},(_,i)=>5*i/(count-1)), y=x.map(v=>Math.sin(v));
y[2500]=NaN;
let scene={width:400,height:200,box:[50,20,320,150],limits:[0,5,-1,1],rightLimits:[0,100],xlabel:'Voltage 电压 mV·cm⁻²',ylabel:'Current 电流 Li₂O',rightLabel:'效率',grid:true,series:[{x,y,color:'#d02030',label:'Series 曲线'},{x:[0,5],y:[10,90],axis:1,color:'#2040d0',label:'Right 右轴'}]};
fs.writeFileSync(process.argv[1],globalThis.EchemVector(scene));
'''
subprocess.run(['node', '-e', node, str(svg)], cwd=ROOT, check=True)
src = svg.read_text(encoding='utf-8')
assert src.count('L') >= 4997 and 'M' in src and 'clipPath' in src
subprocess.run([str(BIN), '--vector-pdf-check', str(svg), str(pdf)], check=True, timeout=150)
pdfinfo = shutil.which('pdfinfo')
if not pdfinfo:
    raise RuntimeError('Poppler pdfinfo unavailable')
bindir = Path(pdfinfo).parent

def tool(name, *args):
    return subprocess.check_output([str(bindir / (name + '.exe')), *map(str, args)], text=True, encoding='utf-8', errors='replace')
info = tool('pdfinfo', pdf)
size = re.search(r'Page size:\s+([\d.]+) x ([\d.]+) pts', info)
assert size and abs(float(size[1])-144) < .01 and abs(float(size[2])-72) < .01, info
# pdftotext/pdfimages are not included in every Poppler distribution. The
# fallback pypdf parser can be installed in build/vector-pdf/pylibs for testing.
if shutil.which('pdftotext') and shutil.which('pdfimages'):
    text = subprocess.check_output([shutil.which('pdftotext'), '-layout', str(pdf), '-'], text=True, encoding='utf-8')
    images = subprocess.check_output([shutil.which('pdfimages'), '-list', str(pdf)], text=True)
    assert len(images.strip().splitlines()) == 2, images
else:
    sys.path.insert(0, str(TEMP / 'pylibs'))
    from pypdf import PdfReader
    page = PdfReader(str(pdf)).pages[0]
    text = page.extract_text()
    assert len(page.images) == 0
    assert page['/Resources'].get('/Font'), 'No embedded text font'
for label in ['Voltage', '电压', 'Current', '电流', '效率', '曲线', '右轴', '⁻²', '₂']:
    assert label in text, (label, text)
# Exercise a document beyond WebView2 NavigateToString's 2 MiB limit.
large_svg = WORK / 'large.svg'
large_pdf = WORK / 'large.pdf'
subprocess.run(['node', '-e', node, str(large_svg), '160000'], cwd=ROOT, check=True)
assert large_svg.stat().st_size > 2 * 1024 * 1024
subprocess.run([str(BIN), '--vector-pdf-check', str(large_svg), str(large_pdf)], check=True, timeout=150)
assert large_pdf.stat().st_size > 1000
sys.path.insert(0, str(TEMP / 'pylibs'))
from pypdf import PdfReader
content = PdfReader(str(large_pdf)).pages[0].get_contents().get_data()
# The red scientific series is separated into two subpaths at NaN; every
# other input point must survive printing. Check decoded PDF vector operators.
red = re.search(rb'(?:0?\.8157)\s+(?:0?\.1255)\s+(?:0?\.1882)\s+RG(.*?)\nS\s', content, re.S)
assert red, 'Red series missing from PDF vector content'
lines = red.group(1).splitlines()
assert sum(line.strip().endswith(b' l') for line in lines) == 159997
assert sum(line.strip().endswith(b' m') for line in lines) == 2
# Render at the original scene resolution and verify both series colors.
png_base = WORK / 'render'
subprocess.run([str(bindir / 'pdftoppm.exe'), '-png', '-r', '200', '-singlefile', str(pdf), str(png_base)], check=True)
from PIL import Image
image = Image.open(str(png_base) + '.png').convert('RGB')
assert image.size == (400, 200), image.size
pixels = list(image.get_flattened_data() if hasattr(image, 'get_flattened_data') else image.getdata())
assert sum(r > 140 and r > g * 1.4 and r > b * 1.3 for r,g,b in pixels) > 100
assert sum(b > 100 and b > r * 1.3 and b > g * 1.1 for r,g,b in pixels) > 100
for name, malicious in {
    'script': src.replace('</svg>', '<script>alert(1)</script></svg>'),
    'image': src.replace('</svg>', '<image href="file:///secret"/></svg>'),
    'external_clip': src.replace('url(#plot1)', 'url(file:///secret)'),
    'dimensions': src.replace('width="400"', 'width="NaN"', 1),
}.items():
    bad = WORK / ('invalid-' + name + '.svg')
    bad.write_text(malicious, encoding='utf-8')
    result = subprocess.run([str(BIN), '--vector-pdf-check', str(bad), str(WORK / ('invalid-' + name + '.pdf'))], capture_output=True, timeout=150)
    assert result.returncode != 0, name
print('Vector PDF: dimensions, extracted text, full-point paths, line breaks, color, no raster images and rejection cases passed.')

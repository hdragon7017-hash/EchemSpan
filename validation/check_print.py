"""Validate native publication encoders with Pillow and Poppler."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import zlib
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
js = """
require('./prototype/ui/print.js');
const fs=require('fs');
const w=3360,h=1950,rgba=new Uint8Array(w*h*4).fill(255);
for(let i=0;i<w*h;i+=29){rgba[4*i]=123;rgba[4*i+1]=56;rgba[4*i+2]=34;}
(async()=>{for(const k of ['pdf','tiff'])fs.writeFileSync(process.argv[1]+'.'+k,await publicationFile(k,rgba,w,h));})();
"""
with TemporaryDirectory(dir=ROOT/'build') as tmp:
    path=Path(tmp)/'图'
    subprocess.run(['node','-e',js,path],check=True,cwd=ROOT)
    pdf=path.with_suffix('.pdf')
    subprocess.run(['pdfinfo',pdf],check=True,stdout=subprocess.PIPE)
    subprocess.run(['pdftoppm','-scale-to','300','-singlefile','-png',pdf,path],check=True)
    with Image.open(path.with_suffix('.png')) as preview:
        preview.load()
        assert preview.width==300
    with Image.open(path.with_suffix('.tiff')) as im:
        im.load()
        assert im.mode=='RGB' and im.size==(3360,1950) and im.info['dpi']==(600,600)
        assert im.getpixel((0,0))==(123,56,34) and im.getpixel((1,0))==(255,255,255)
        assert im.tobytes()==zlib.decompress(pdf.read_bytes().split(b'stream\n',1)[1])
    print('600 dpi TIFF and PDF, 3360 x 1950, RGB bytes identical')

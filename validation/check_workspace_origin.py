"""Verify an editable graph and read its stored coordinates in an isolated Origin session."""
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from PIL import Image
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from origin_output import origin_session
from plot_limits import origin_axis_range
from symmetric_native import ENGINE

exe = Path(sys.argv[1]).resolve()
source = Path(sys.argv[2]).resolve()
result = subprocess.run([ENGINE,'--analyze','tafel',source,'{}'],capture_output=True,check=True,
                        creationflags=subprocess.CREATE_NO_WINDOW,timeout=30)
plot = json.loads(result.stdout)['plots'][0]
plot.update(limits=[-.6,.6,-2,2.5],rightLimits=None,grid=True,serif=True,textSize=15)
with TemporaryDirectory(dir=ROOT/'build') as td:
 target=Path(td).resolve()/'曲线.opju'
 p=subprocess.run([exe,'--origin-scene',target],input=json.dumps(plot).encode(),capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=110)
 print(p.returncode,p.stderr.decode('utf8','replace')[:400],flush=True)
 assert p.returncode==0 and target.is_file()
 with Image.open(target.with_suffix('.png')) as im:
  print(target.stat().st_size,im.size,flush=True)
  im.verify()
 import originpro as op
 with origin_session(op,RuntimeError):
  assert op.open(str(target),readonly=True)
  graph=op.find_graph('EchemSpan')
  print([(b.name,b.lname,b[0].cols) for b in op.pages('w')],flush=True)
  sheet=next(b[0] for b in op.pages('w') if b.lname=='EchemSpan Data')
  assert graph and sheet
  print("plots",len(graph[0].plot_list()),"limits",graph[0].xlim,graph[0].ylim,flush=True)
  assert len(graph[0].plot_list())==len(plot['series'])
  np.testing.assert_allclose(graph[0].xlim,origin_axis_range(plot['limits'][:2]),rtol=1e-12)
  np.testing.assert_allclose(graph[0].ylim,origin_axis_range(plot['limits'][2:]),rtol=1e-12)
  for i,series in enumerate(plot["series"]):
   for j,k in enumerate(("x","y")):
    v=sheet.to_list(i*2+j)
    np.testing.assert_array_equal(v[:len(series[k])],series[k])
  print("all Origin worksheet XY points exact",flush=True)

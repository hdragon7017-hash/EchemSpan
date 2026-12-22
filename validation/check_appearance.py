"""Exercise theme buttons across fresh Edge processes in a private profile."""
import os
from pathlib import Path
import subprocess
import tempfile

edge = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe"
ui = (Path(__file__).resolve().parents[1] / "prototype/ui").as_uri()
html = f"""<!doctype html><meta charset="utf-8">
<link rel="stylesheet" href="{ui}/theme.css">
<script src="{ui}/theme.js"></script><main id="root"></main>
<script>
const root=document.getElementById('root');
root.append(appearanceControl(false));
const selected=()=>root.querySelector('[aria-pressed="true"]').dataset.appearance;
const theme=()=>document.documentElement.dataset.theme;
const system=matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';
const click=id=>root.querySelector('[data-appearance="'+id+'"]').click();
"""
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
    page = Path(directory) / 'test.html'
    for initial, target in [('system', 'light'), ('light', 'dark'), ('dark', 'system')]:
        page.write_text(html + f"""
const before=selected()==='{initial}' && theme()===('{initial}'==='system'?system:'{initial}');
click('{target}');
root.replaceChildren(appearanceControl(true));
const after=selected()==='{target}' && theme()===('{target}'==='system'?system:'{target}');
if(before&&after)document.body.innerHTML='<b>PASS</b>';
</script>""", encoding="utf8")
        proc = subprocess.run([edge, '--headless', '--disable-gpu', '--no-first-run',
                               '--disable-background-networking', '--dump-dom',
                               f'--user-data-dir={directory}/profile', page.as_uri()],
                              timeout=25, check=True, capture_output=True,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        assert b'<body><b>PASS</b>' in proc.stdout, proc.stdout[-400:]
        print(initial, '->', target, 'OK')

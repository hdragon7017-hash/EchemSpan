"""Validate XLSX values against native Tafel results and reject invalid curves."""
import json
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import tempfile
from openpyxl import load_workbook

ROOT=Path(__file__).resolve().parents[1]
ENGINE=ROOT/'prototype/bin/EchemSpan-Symmetric.exe'
source=ROOT/'samples/synthetic_chi_case1.txt'
p=subprocess.run([str(ENGINE),'--analyze','tafel',str(source),json.dumps({'auto':False,'bounds':[-.06,-.03,.03,.06],'area':1.13})],capture_output=True,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
data=json.loads(p.stdout)
payload={'route':'tafel','samples':[{'name':'=sample & test','metadata':{'reference_electrode':'Ag/AgCl','notes':'=check'},'options':{'area':1.13},'data':data},{'name':'第二样品','options':{'area':1.13},'data':data}]}
with tempfile.TemporaryDirectory() as td:
    src=Path(td)/'input.json';out=Path(td)/'result.xlsx'
    src.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf8')
    subprocess.run([str(ENGINE),'--xlsx',str(src),str(out)],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    book=load_workbook(BytesIO(out.read_bytes()),read_only=False,data_only=False)
    assert book["Index"].max_row==7
    assert book["Index"]["B2"].value=="S1_T1_"
    summary=list(book['Summary'].values)
    assert summary[1][0]=='=sample & test' and book['Summary']['A2'].data_type=='s'
    assert any(row[0]=='第二样品' for row in summary)
    assert any(row[2:5]==('Experiment','reference_electrode','Ag/AgCl') for row in summary)
    assert any(row[2:5]==('Experiment','notes','=check') for row in summary)
    assert not any(cell.data_type=='f' for row in book['Summary'] for cell in row)
    for sample in (1, 2):
      for i,table in enumerate(data['tables']):
        rows=list(book[f'S{sample}_T{i+1}_1'].values)
        assert list(rows[0])==table['headers']
        for expected,actual in zip(table['rows'],rows[1:],strict=True):
            assert list(actual[:len(expected)])==expected
      for i,plot in enumerate(data['plots']):
        rows=iter(book[f'S{sample}_P{i+1}_1'].values);next(rows)
        for series in plot['series']:
            for x,y in zip(series['x'],series['y'],strict=True):
                row=next(rows)
                assert row[3]==x and (row[5] if series.get('axis')==1 else row[4])==y
        assert next(rows,None) is None
    book.close()
    print('Excel verified',len(data['tables']),'tables and',len(data['plots']),'plots')

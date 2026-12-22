'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {spawnSync}=require('node:child_process');
const {series}=require('../ui/tafel-figure.js');

function example(){
  return {plots:[{series:[{x:[-.3,0,.3],y:[.3,0,.3]}]}],
    tables:[{rows:[]},{rows:[['c',-1,0,1,3,-.3,-.1],['a',1,0,1,3,.1,.3]]}],
    metrics:[['eq',0,'V'],['log',0,'']],params:{bounds:[-.3,-.1,.1,.3]}};
}
const entry=(data=example(),name='Zn')=>({name,item:{data}});

test('single graph uses classic colors, 120-point applied fits and crossing',()=>{
  const e=entry(),before=JSON.stringify(e),out=series([e],'both');
  assert.equal(out.length,4);
  assert.deepEqual([out[0].color,out[0].marker,out[0].width,out[0].label],['#1f77b4','circle',1.6,'Zn data']);
  assert.equal(out[1].color,'#ff7f0e');assert.equal(out[2].color,'#ff7f0e');
  assert.deepEqual([out[1].x.length,out[1].x[0],out[1].x.at(-1)],[120,-.3,0]);
  assert.deepEqual([out[2].x.length,out[2].x[0],out[2].x.at(-1)],[120,0,.3]);
  for(const x of [out[1],out[2]]) for(let i=0;i<120;i++) assert.equal(x.y[i],(x===out[1]?-1:1)*x.x[i]+0);
  assert.deepEqual([out[3].x,out[3].y,out[3].marker,out[3].label],[[0],[0],'x','Zn E_eq']);
  out[0].x[0]=999;
  assert.equal(JSON.stringify(e),before);
});

test('batch colors and sample labels match both and fit modes',()=>{
  const a=entry(),b=entry(example(),'Cu'); b.color='#abcdef';
  const all=series([a,b],'both',2);
  assert.equal(all.length,8);
  assert.deepEqual(all.map(s=>s.color),['#1f77b4','#1f77b4','#1f77b4','#1f77b4','#abcdef','#abcdef','#abcdef','#abcdef']);
  assert.deepEqual(all.map(s=>s.label),['Zn','Zn cathodic fit','Zn anodic fit','Zn E_eq','Cu','Cu cathodic fit','Cu anodic fit','Cu E_eq']);
  assert.equal(series([a,b],'fit').length,6);
  assert.deepEqual(series([a,b],'raw').map(s=>s.label),['Zn','Cu']);
});

test('pending data stays raw and never invents a fit',()=>{
  const pending=entry({plots:[{series:[{x:[1,2],y:[3,4]}]}],params:{preview:true}},'Pending');
  pending.item.pending={hasData:true};
  assert.equal(series([pending],'raw').length,1);
  assert.throws(()=>series([pending],'both'),/fit/i);
  assert.throws(()=>series([pending],'fit'),/fit/i);
  assert.equal(series([entry(),pending],'both').length,5);
  assert.equal(series([entry(),pending],'fit').length,3);
  assert.throws(()=>series([pending,pending],'fit'),/fit/i);
});

test('malformed coordinates, fit and style are rejected without inference',()=>{
  assert.throws(()=>series([],'raw'));
  assert.throws(()=>series([entry()],'other'));
  assert.throws(()=>series([entry()],'raw',0));
  assert.equal(series([entry()],'raw',16)[0].width,16); // 12 pt at 96 px/in
  assert.throws(()=>series([entry()],'raw',16.01));
  const bad=entry();bad.item.data.plots[0].series[0].y[0]=null;
  assert.throws(()=>series([bad],'raw'));
  const nofit=entry();nofit.item.data.tables[1].rows[0][1]=null;
  assert.throws(()=>series([nofit],'both'));
  assert.equal(series([nofit],'raw').length,1);
  const stale=entry();stale.item.data.metrics[1][1]=.5;assert.throws(()=>series([stale],'fit'));
  const invalid=entry();invalid.color='red';assert.throws(()=>series([invalid],'raw'));
});

test('real Rust applied coefficients and measurements', {skip:!process.env.ECHEMSPAN_TEST_EXE},()=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'tafel-figure-'));
  const source=path.join(dir,'synthetic.csv');
  try {
    const rows=['Potential (V),Current (A)'];
    for(let i=-30;i<=30;i++){const x=i/100;rows.push(`${x},${10**Math.abs(x)/1000}`);}
    fs.writeFileSync(source,rows.join('\n'));
    const p=spawnSync(process.env.ECHEMSPAN_TEST_EXE,['--analyze','tafel',source,
      JSON.stringify({auto:false,bounds:[-.3,-.1,.1,.3],area:1})],{encoding:'utf8',windowsHide:true});
    assert.equal(p.status,0,p.stderr||p.error?.message);
    const data=JSON.parse(p.stdout),out=series([entry(data)],'both');
    assert.deepEqual(out[0].x,data.plots[0].series[0].x);
    assert.deepEqual(out[0].y,data.plots[0].series[0].y);
    for(let i=0;i<2;i++)for(let j=0;j<120;j++)assert.equal(out[i+1].y[j],data.tables[1].rows[i][1]*out[i+1].x[j]+data.tables[1].rows[i][2]);
    assert.deepEqual(out[3].x,[data.metrics[0][1]]);assert.deepEqual(out[3].y,[data.metrics[1][1]]);
  } finally {if(fs.existsSync(source))fs.unlinkSync(source);fs.rmdirSync(dir);}
});

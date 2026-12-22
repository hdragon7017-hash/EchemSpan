const { test } = require('node:test');
const assert = require('node:assert/strict');
const { envelope, lower, ticks } = require('../ui/plot.js');

test('Duplicate times and the viewport boundary keep neighboring samples',()=>{
  const x=[0,1,1,2,3,4];
  assert.equal(lower(x,1),1);
  assert.deepEqual(envelope(x,x,1,3,200),[0,1,2,3,4,5]);
});

test('Full duration preserves the high, low and endpoints of each screen column',()=>{
  const x=Float64Array.from({length:307715},(_,i)=>i/100);
  const y=x.map((n,i)=>i%991===0?200:i%641===0?-190:Math.sin(n));
  const w=1000, max=x.at(-1);
  const ids=envelope(x,y,0,max,w);
  assert.ok(ids.length<=4*(w+1));
  const set=new Set(ids);
  assert.ok(ids.every((v,i)=>i===0||v>ids[i-1]));
  const bins=new Map();
  for(let i=0;i<x.length;i++){
    const k=Math.floor(x[i]*(w/max));
    if(!bins.has(k))bins.set(k,[i,i,i,i]);
    const entry=bins.get(k);
    if(y[i]<y[entry[1]])entry[1]=i;
    if(y[i]>y[entry[2]])entry[2]=i;
    entry[3]=i;
  }
  for(const bin of bins.values())assert.ok(bin.every(i=>set.has(i)));
  const zoom=envelope(x,y,6,7,w);
  assert.equal(zoom.length,103);
  assert.equal(zoom[1],600);
});

test('Voltage ticks cross zero and stay inside the axis',()=>{
  const marks=ticks(-21,21,6);
  assert.ok(marks.includes(0));
  assert.ok(marks.every(x=>x>=-21&&x<=21));
});

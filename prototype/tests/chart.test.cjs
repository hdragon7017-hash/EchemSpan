const {test}=require('node:test');
const assert=require('node:assert/strict');
const chart=require('../ui/chart.js');

test('classic legends use multiple columns, avoid dense corners and reject overflow',()=>{
 const s={box:[0,0,500,200],limits:[0,10,0,10],textSize:12,series:[]};
 for(let i=0;i<15;i++)s.series.push({label:'sample '+i,x:[9],y:[9]});
 const l=chart.legendLayout(s);assert.ok(l.widths.length>1);assert.equal(l.entries.length,15);
 assert.equal(l.x,6);assert.equal(l.y,6); // upper right contains the data
 assert.ok(l.x+l.width<=500&&l.y+l.height<=200);
 assert.throws(()=>chart.legendLayout({...s,series:[{label:'very long '.repeat(100),x:[1],y:[1]}]}),/Legend does not fit/);
});

function fixture(){
  const calls=[], listeners={};
  const ctx=new Proxy({}, {get(o,k){if(k in o)return o[k];return (...args)=>calls.push([k,...args]);},set(o,k,v){o[k]=v;return true;}});
  const canvas={width:0,height:0,getContext:()=>ctx,getBoundingClientRect:()=>({left:0,top:0,width:200,height:100}),
    addEventListener:(n,f)=>listeners[n]=f,removeEventListener:n=>delete listeners[n]};
  const scene={width:200,height:100,box:[20,10,180,80],limits:[0,4,0,4],rightLimits:[0,40],
    xticks:[[0,'zero'],[4,'four']],yticks:[[0,'0'],[4,'4']],rightTicks:[[40,'40']],
    series:[{label:'data',color:'#123456',width:1,axis:0,x:[0,2,NaN,1,4],y:[1,4,NaN,2,0]}]};
  return {canvas,scene,calls,listeners};
}

test('full-cell cycling uses outward bottom, left and right ticks in both views',()=>{
  for(const publication of [false,true]){
    const f=fixture();
    Object.assign(f.scene,{route:'full_cycling',plotIndex:0,publication,grid:false,
      rightLabel:'Coulombic efficiency (%)',rightTicks:[[0,'0'],[40,'40']]});
    chart.mount(f.canvas,f.scene);
    const has=(method,x,y)=>f.calls.some(c=>c[0]===method&&c[1]===x&&c[2]===y);
    assert.ok(has('lineTo',20,85)&&has('moveTo',15,80)&&has('lineTo',185,80));
    if(publication)assert.ok(has('lineTo',100,84)&&has('lineTo',16,45)&&has('lineTo',184,45));
    assert.ok(f.calls.some(c=>c[0]==='fillText'&&c[1]===f.scene.rightLabel));
  }
});

test('keeps NaN gaps and nonmonotone source order',()=>{
  const f=fixture();chart.mount(f.canvas,f.scene);
  assert.ok(f.calls.some(c=>c[0]==='lineTo'&&c[1]===100&&c[2]===10));
  assert.ok(f.calls.some(c=>c[0]==='moveTo'&&c[1]===60&&c[2]===45));
  assert.ok(f.calls.some(c=>c[0]==='lineTo'&&c[1]===180&&c[2]===80));
  assert.ok(f.calls.some(c=>c[0]==='fillText'&&c[1]==='zero'));
});
test('hover uses original values and supports zoom, reset and cleanup',()=>{
  const f=fixture();let value='';const instance=chart.mount(f.canvas,f.scene,v=>value=v);
  f.listeners.pointermove({clientX:100,clientY:10});assert.equal(value,'data  2 , 4');
  instance.zoom(.5);f.calls.length=0;instance.reset();assert.ok(f.calls.some(c=>c[0]==='fillText'&&c[1]==='four'));
  instance.destroy();assert.equal(Object.keys(f.listeners).length,0);
});
test('right axis and wheel zoom remain operational',()=>{
  const f=fixture();f.scene.series.push({x:[1,2],y:[10,40],axis:1,marker:'hollow'});
  chart.mount(f.canvas,f.scene);assert.ok(f.calls.some(c=>c[0]==='arc'&&c[2]===10));
  let prevented=false;f.listeners.wheel({clientX:100,clientY:45,deltaY:-1,preventDefault(){prevented=true;}});assert.ok(prevented);
});
test('export follows pan and zoom on both axes without cropping the source or changing reset ticks',()=>{
  const f=fixture(), instance=chart.mount(f.canvas,f.scene);
  assert.deepEqual(instance.snapshot(),f.scene);
  instance.zoom(.5);
  const view=instance.snapshot();
  assert.deepEqual(view.limits,[1,3,1,3]);
  assert.deepEqual(view.rightLimits,[10,30]);
  assert.equal(view.series,f.scene.series);
  for(const [labels,lo,hi] of [[view.xticks,1,3],[view.yticks,1,3],[view.rightTicks,10,30]]){
    assert.ok(labels.length>1&&labels.every(([v])=>v>=lo&&v<=hi));
  }
  f.listeners.pointerdown({clientX:100,clientY:45});
  f.listeners.pointermove({clientX:140,clientY:62.5});
  f.listeners.pointerup({clientX:140,clientY:62.5});
  const moved=instance.snapshot();
  assert.deepEqual(moved.limits,[.5,2.5,1.5,3.5]);
  assert.deepEqual(moved.rightLimits,[15,35]);
  assert.deepEqual(view.limits,[1,3,1,3]);
  assert.deepEqual(f.scene.limits,[0,4,0,4]);
  instance.reset();
  assert.deepEqual(instance.snapshot(),f.scene);
  instance.destroy();
});
test('dense series keeps extrema, order, gaps and clips descending traces',()=>{
  const x=Array.from({length:10000},(_,i)=>i),y=x.map(()=>0);y[2000]=99;y[2001]=-99;y[2002]=NaN;
  const ids=chart.lineIndices(x,y,chart.order(x),1000,3000,100);
  assert.ok(ids.length<1000);assert.ok([2000,2001,2002].every(i=>ids.includes(i)));
  assert.ok(ids.every((v,i)=>i===0||ids[i-1]<v));
  const descending=x.slice().reverse();assert.equal(chart.order(descending),-1);
  const [a,b]=chart.visible(descending,-1,1000,3000);assert.ok(a>6900&&b<9100);
  assert.equal(chart.order([1,3,2]),0);assert.equal(chart.order([1,NaN]),0);
});
test('scatter width zero draws markers without connecting stroke',()=>{
  const f=fixture();f.scene.series=[{x:[1,2],y:[1,2],width:0,marker:'circle'}];chart.mount(f.canvas,f.scene);
  const first=f.calls.findIndex(c=>c[0]==='arc');
  assert.ok(first>=0);assert.equal(f.calls.slice(0,first).filter(c=>c[0]==='stroke').length,0);
});

test('range selection sorts reverse drag and validates distinct finite measured points',()=>{
  const f=fixture(), result=[];const instance=chart.mount(f.canvas,f.scene);
  instance.selectRange((...args)=>result.push(args));
  f.listeners.pointerdown({clientX:180,clientY:40});f.listeners.pointermove({clientX:20,clientY:40});
  assert.ok(f.calls.some(c=>c[0]==='fillRect'&&c[1]===20&&c[3]===160));
  f.listeners.pointerup({clientX:20,clientY:40});assert.deepEqual(result,[[0,4]]);
  instance.selectRange((...args)=>result.push(args));
  f.listeners.pointerdown({clientX:20,clientY:40});f.listeners.pointerup({clientX:60,clientY:40});
  assert.deepEqual(result[1],[null,null,'invalid']);
});
test('range cancellation, zoom coordinates and cleanup',()=>{
  const f=fixture(), result=[];const instance=chart.mount(f.canvas,f.scene);
  instance.selectRange((...args)=>result.push(args));f.listeners.keydown({key:'Escape'});
  assert.deepEqual(result,[[null,null]]);
  instance.zoom(.5);instance.selectRange((...args)=>result.push(args));
  f.listeners.pointerdown({clientX:20,clientY:40});f.listeners.pointerup({clientX:180,clientY:40});
  assert.deepEqual(result[1],[null,null,'invalid']);
  f.scene.series[0].x=[1,2,3];f.scene.series[0].y=[1,2,3];
  instance.selectRange((...args)=>result.push(args));f.listeners.pointerdown({clientX:20,clientY:40});f.listeners.pointerup({clientX:180,clientY:40});
  assert.deepEqual(result[2],[1,3]);
  instance.selectRange((...args)=>result.push(args));instance.selectRange(null);instance.destroy();assert.equal(result.length,3);
});

test('paper preview respects the output aspect ratio and maps offsets through letterboxing',()=>{
  const f=fixture();f.scene.paperInches=[2,1];
  f.canvas.getBoundingClientRect=()=>({left:0,top:0,width:400,height:100});
  const instance=chart.mount(f.canvas,f.scene);
  assert.equal(f.canvas.width,200);assert.equal(f.canvas.height,100);
  f.listeners.wheel({clientX:120,clientY:45,deltaY:-1,preventDefault(){}});
  assert.deepEqual(instance.snapshot().limits.slice(0,2),[0,3.2]);
  instance.destroy();
});

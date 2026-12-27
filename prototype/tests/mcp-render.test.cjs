'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {scene,build}=require('../ui/mcp-render.js');
test('scene matches desktop limits, dual axis and plot overrides',()=>{
  const plot={series:[{x:[0,2],y:[1,3],label:'a'},{x:[0,2],y:[90,105],axis:1,label:'b'},{x:[0,2],y:[2,4],label:'c'}]};
  const s=scene(plot,'full_rate',0);
  assert.deepEqual(s.limits,[-.1,2.1,0,4.15]);
  assert.deepEqual(s.rightLimits,[0,110]);
  assert.deepEqual(s.box,[88,32,890,588]);
  assert.equal(s.outside,true);
  assert.deepEqual(scene({...plot,limits:[1,2,3,4]},'full_rate',1).limits,[1,2,3,4]);
});
test('Tafel uses actual Origin adapter',async()=>{
  const old=globalThis.Advanced;
  globalThis.Advanced={tafelOrigin:item=>({path:item.path,area:item.applied.area})};
  try{assert.deepEqual(await build({route:'tafel',items:[{path:'a',options:{area:2},data:{}}]}),{path:'a',area:2});}finally{globalThis.Advanced=old;}
});
test('book uses ordered verified audit data and Origin styling',async()=>{
  const advanced=globalThis.Advanced,books=globalThis.NativeBooks;
  globalThis.Advanced={originBook:book=>({...book,styled:true})};
  globalThis.NativeBooks={build:async ({entries,route,invoke,scene:makeScene})=>{
    const audits=[];
    for(const e of entries)audits.push(JSON.parse(new TextDecoder().decode(await invoke('workspace_analyze',{path:e.item.path,route,en:false,options:{_audit:true}}))));
    assert.equal(typeof makeScene,'function');return {audits};
  }};
  try{
    const result=await build({route:'aurbach',items:[{path:'a',options:{},data:{},audit:{revision:'1'}},{path:'b',options:{},data:{},audit:{revision:'2'}}]});
    assert.deepEqual(result,{audits:[{revision:'1'},{revision:'2'}],styled:true});
  }finally{globalThis.Advanced=advanced;globalThis.NativeBooks=books;}
});
test('rejects mismatched audit requests',async()=>{
  const advanced=globalThis.Advanced,books=globalThis.NativeBooks;
  globalThis.Advanced={originBook:x=>x};
  globalThis.NativeBooks={build:async ({invoke})=>invoke('workspace_analyze',{path:'wrong',route:'aurbach',en:false,options:{_audit:true}})};
  try{await assert.rejects(build({route:'aurbach',items:[{path:'a',options:{},data:{},audit:{}}]}),/Unexpected audit/);}finally{globalThis.Advanced=advanced;globalThis.NativeBooks=books;}
});
test('real book builder creates a multi-sample symmetric export',async()=>{
  require('../ui/comparison.js');require('../ui/advanced.js');require('../ui/publication.js');require('../ui/books.js');
  const data={revision:'r',metrics:[['duration',2],['cycles',2],['skipped',0],['stages',1]],plots:[{title:'Voltage',xlabel:'Time',ylabel:'Voltage',series:[{label:'V',x:[0,1,2],y:[0,1,0],color:'#5084ac',width:1}]}],tables:[]};
  const audit={...data,audit:{removed:0,preplating:false,omitted:0,corrections:0}};
  const result=await build({route:'symmetric_cycle',items:[{path:'C:\\a.ndax',options:{},data,audit},{path:'C:\\b.ndax',options:{},data,audit}]});
  assert.equal(result.samples.length,2);
  assert.equal(result.plots.length,3);
  assert.deepEqual(result.plots[0].series.map(s=>s.color),['#97B4CD','#EB8182']);
  assert.ok(result.samples.every(s=>s.audit.length>0));
});

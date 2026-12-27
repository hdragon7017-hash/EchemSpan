'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {merge}=require('../ui/presets.js');
require('../ui/comparison.js');
require('../ui/advanced.js');
require('../ui/publication.js');
const {build,auditHalf}=require('../ui/books.js');
const preset={name:'Cu',area_cm2:1.13,cathodic_range_v:[-.12,-.06],anodic_range_v:[.06,.12],export_range_v:[-.18,.18]};
const doc={format:'tafel-analyzer-parameter-templates',version:1,startup_default:'Cu',templates:[preset]};
test('legacy presets: preserve defaults, explicit raw export bounds and native names',()=>{
  const {values,active}=merge(doc,[],null);
  assert.equal(active,'Cu');
  assert.deepEqual(values[0].options,{area:1.13,auto:false,bounds:[-.12,-.06,.06,.12]});
  assert.deepEqual(values[0].style.exportRange,[-.18,.18]);
  const existing=[{name:'CU',options:{area:2}}];
  assert.deepEqual(merge(doc,existing,'CU'),{values:existing,added:0,active:'CU'});
  for(const invalid of [{area_cm2:0},{area_cm2:true},{area_cm2:'NaN'},{export_range_v:[3,1]}])
    assert.throws(()=>merge({...doc,templates:[{...preset,...invalid}]},existing,null));
  assert.throws(()=>merge({...doc,startup_default:'missing'},[],null));
  assert.throws(()=>merge({...doc,templates:[preset,preset]},[],null));
});
const p={series:[{x:[1,2,4],y:[99,98,0],label:'CE',color:'#664433'}],xlabel:'Cycle',ylabel:'CE (%)'};
const item={path:'X.ndax',data:{revision:'123',plots:[p],tables:[{rows:[[1,6,1,2,.48,.4752,99,''],[2,7,3,4,.48,.4704,98,''],[4,9,7,8,.48,0,0,'']]}],params:{activation:1},metrics:[['Activation',1],['N',3],['Formal',3],['Onset',null]]}};
const audit={records:[[null,5,1,2,3,4,.4,.3,75,1],[1,6,3,4,5,6,.48,.4752,99,1.01],[2,7,5,6,5,6,.48,.4704,98,1.01],[4,9,7,8,5,6,.48,0,0,1.01]],area:1,programCurrent:1,programCapacity:.5};
const invoke=async()=>Buffer.from(JSON.stringify({...item.data,audit}));
const scene=(plot,route,plotIndex)=>({...plot,route,plotIndex,width:1120,height:650,limits:[0,5,-5,110]});
test('full-cell workspaces audit skipped requests without inventing raw records or empty plots',async()=>{
  const records=[[1,4,1,1,100,2,11,12],[2,5,1,null,null,2,13,14]];
  for(const route of ['full_cycling','full_rate'])for(const [cycles,omitted] of [[[1],[2,30]],[[],[30]]]){
    const data={revision:'v',params:{cycles,omitted,mass:10,formation:3},
      plots:[{series:[{x:[1],y:[100],label:'capacity'}]}],metrics:[],tables:[]};
    if(cycles.length)data.plots.push({series:[{x:[0,1],y:[3,4],label:'Cycle 1'},{x:[0,1],y:[4,3],label:''}]});
    const item={path:'cell.ndax',data,applied:{cycles:[...cycles,...omitted]}};
    const book=await build({route,entries:[{item}],scene,
      invoke:async()=>Buffer.from(JSON.stringify({...data,audit:{records}}))});
    assert.equal(book.plots.length,cycles.length+1);
    const [raw,audit]=book.samples[0].audit;
    assert.equal(raw.rows.length,2);
    assert.deepEqual(audit.rows.map(row=>row[3]),[...cycles,...omitted]);
    assert.deepEqual(audit.rows.at(-1).slice(3),[30,null,null,null,null,30]);
    if(cycles.length)assert.deepEqual(audit.rows[1].slice(3),[2,5,2,13,14,2]);
  }
});
test('empty half-cell selection exports overpotentials and records the skipped request',async()=>{
  const data={revision:'v',params:{activation:0,cycles:[],omitted:[30]},
    plots:[{series:[]},{series:[{x:[1,2],y:[5,6],label:'Plating'}]}],
    metrics:[],tables:[{rows:[[1,6,3,4,1,1,99,'']]},{rows:[['Formal',1,6,5,1,2,3,4,'']]}]};
  const sample={path:'profiles.ndax',data,applied:{cycles:[30]}};
  const book=await build({route:'cycle_profiles',entries:[{item:sample}],scene,
    invoke:async()=>Buffer.from(JSON.stringify({...data,audit:{...audit,raw:[]}}))});
  assert.deepEqual(book.plots.map(p=>p.plotIndex),[1]);
  const sheets=book.samples[0].audit;
  assert.ok(!sheets.some(s=>s.title==='BranchData'));
  assert.deepEqual(sheets.find(s=>s.title==='Metadata').rows.at(-1),['Skipped formal cycles','30','cycles']);
});
test('CE journal and full graph keep gaps, program targets, pre-activation audit and explicit start',async()=>{
  const book=await build({entries:[{item,first:2,cutoff:3}],route:'long_ce',invoke,scene});
  assert.deepEqual(book.plots.map(g=>g.series[0].x),[[2],[1,2,4]]);
  const [cycles,ranges]=book.samples[0].audit;
  assert.deepEqual(cycles.rows.map(r=>r.at(-1)),['no','no','yes','no']);
  assert.deepEqual(ranges.rows[0].slice(7,9),[1,.5]);
  assert.equal(cycles.rows[0][2],null);
  assert.deepEqual(p.series[0].x,[1,2,4]);
  await assert.rejects(build({entries:[{item,cutoff:8}],route:'long_ce',scene,invoke}));
  await assert.rejects(build({entries:[{item}],route:'long_ce',scene,invoke:async()=>Buffer.from(JSON.stringify({...item.data,audit,revision:'124'}))}));
});
test('BranchData uses measured capacity, correct instrument steps and 35% dip window',()=>{
  const s={cycle:1,x:[0,.48],y:[.02,.03]};
  const data={...item.data,plots:[{series:[s,{...s,y:[-.04,-.05]}]}],tables:[...item.data.tables,{rows:[['正式',1,6,-50,30,null,null,null,'']]}]};
  const [branches,meta,over,method]=auditHalf({data,name:'test',source:'A',onset:1,options:{}},{...audit,raw:[[.1,.58],[.2,.68]]},'cycle_profiles',1);
  assert.deepEqual(branches.rows[0].slice(2,8),['Plating',3,1,.2,0,-.04]);
  assert.deepEqual(branches.rows[2].slice(2,8),['Stripping',4,1,.1,0,.02]);
  assert.equal(over.rows[0][5],null);assert.match(method.rows[1][0],/35%/);
  assert.equal(meta.rows[2][1],12);
});

test('Aurbach publication labels use the programmed protocol and optional electrode area',async()=>{
  const plot={series:[{x:[0,1],y:[0.1,0.2],label:'trace'}],xlabel:'Time',ylabel:'Voltage'};
  const data={revision:'a',plots:[plot],metrics:[['CE',96.375],['QT',4],['QC',0.5],['QS',3],['n',5]],tables:[]};
  const audit={elapsed:[0,3600],steps:[],current:1.2,target:4.8,duration:1500,cutoff:1,offset:0,removed:0,later:0};
  const sample={path:'A.ndax',data,applied:{area:2}};
  const invoke=async()=>Buffer.from(JSON.stringify({...data,audit}));
  const opts={entries:[{item:sample}],route:'aurbach',invoke,scene};
  const book=await build(opts);
  assert.equal(book.classicLayout,false);
  const classic=await build({...opts,classicLayout:true});
  assert.equal(classic.classicLayout,true);
  await assert.rejects(build({...opts,classicLayout:'yes'}));
  assert.equal(book.plots[0].ce,96.375);
  assert.deepEqual(book.plots[0].aurbachAnnotations,[0.6,2.4,0.25]);
  assert.equal(book.samples[0].audit.find(t=>t.title==='Curve').rows[1][2],3600);
  for(const area of [undefined,0,-1]){
    const noArea=await build({...opts,entries:[{item:{...sample,applied:{area}}}]});
    assert.equal(noArea.plots[0].aurbachAnnotations,undefined);
  }
});

test('classic full cycling retains user axes, keys and untouched input data',async()=>{
  const curves=[{x:[1,2],y:[130,127],label:'source.ndax'},{x:[1,2],y:[97,99],axis:1,label:'CE'}];
  const data={revision:'fresh',params:{cycles:[1,2],omitted:[],mass:1,formation:0},plots:[{series:curves,rightLimits:[95,101]}],metrics:[],tables:[{headers:['Current (mA)'],rows:[[1],[1]]}]};
  const sample={path:'source.ndax',data,applied:{loading:1.31}};
  const opts={route:'full_cycling',entries:[{item:sample,name:'Sample A'}],classicLayout:true,
    scene:(...args)=>({...scene(...args),limits:[0,3,120,140]}),
    invoke:async()=>Buffer.from(JSON.stringify({...data,audit:{records:[[1,1,1,1,97,1,1,2]]}}))};
  const [plot]=(await build(opts)).plots;
  assert.equal(plot.series[0].label,'Sample A');assert.equal(curves[0].label,'source.ndax');
  assert.equal(plot.limits[2],0);assert.ok(plot.limits[3]>=140);
  assert.deepEqual(plot.rightLimits,[0,110]);assert.match(plot.fullCell.condition,/1\.31/);
  assert.deepEqual(data.plots[0].rightLimits,[95,101]);
  const [standard]=(await build({...opts,classicLayout:false})).plots;
  assert.deepEqual(standard.limits,[0,3,120,140]);assert.match(standard.fullCell.condition,/1\.31/);
  sample.styles=[{y:[110,155],right:[93,104]}];
  const [custom]=(await build(opts)).plots;
  assert.deepEqual(custom.limits,[0,3,110,155]);assert.deepEqual(custom.rightLimits,[93,104]);
});

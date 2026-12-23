const test=require('node:test');
const assert=require('node:assert/strict');
require('../ui/advanced.js');
const {styleScene,project,load,publish}=global.Advanced;
const scene={xlabel:'E (V)',ylabel:'j',grid:true,limits:[0,1,2,4],rightLimits:[0,100],
  series:[{width:0,x:[2,1],y:[3,null]},{width:2,x:[1,2],y:[4,3]}]};
test('style changes preserve order, gaps, scatter and original arrays',()=>{
  const out=styleScene(scene,{x:[-1,4],width:4,right:[5,99],colors:{1:'#223345'},legend:false});
  assert.deepEqual(out.limits,[-1,4,2,4]);
  assert.equal(out.series[0].width,0);assert.equal(out.series[1].width,4);
  assert.equal(scene.series[1].width,2);assert.equal(out.series[0].y,scene.series[0].y);
  assert.deepEqual(scene.limits,[0,1,2,4]);assert.equal(out.series[1].color,'#223345');
  assert.deepEqual(out.rightLimits,[5,99]);assert.equal(out.hideLegend,true);
  for(const x of [[1,1],[1,null],[3,2],[-Infinity,2],[1e20,1e20+1e5]])assert.throws(()=>styleScene(scene,{x}));
});
test('project stores applied parameters not uncommitted values, preserves selection',async()=>{
  const item={path:'synthetic/test/1.txt',applied:{area:1.13},options:{area:3},data:{revision:'abc'},styles:{0:{y:[1,5]}}};
  const doc=project('tafel',{items:[item,{...item,path:'synthetic/2.txt'}],active:1});
  assert.equal(doc.samples[0].options.area,1.13);
  assert.equal(doc.samples[1].name,'2.txt');
  assert.throws(()=>project('tafel',{items:[item,{error:'bad'}]}));
  await publish((cmd,data)=>{
    assert.equal(cmd,'workspace_publish');assert.equal(data[0],1);
    assert.deepEqual(JSON.parse(new TextDecoder().decode(data.slice(1))),doc);
  },1,doc);
  const db=new Map(),titles={tafel:true};
  const encode=value=>new TextEncoder().encode(JSON.stringify(value)).buffer;
  const read=async(cmd,args)=>{
    if(cmd==='workspace_project')return encode(doc);
    assert.equal(args.options.area,1.13);return encode({plots:[scene]});
  };
  await assert.rejects(load((cmd,args)=>args?.path==='synthetic/2.txt'?Promise.reject(Error('bad')):read(cmd,args),false,db,titles,p=>p));
  assert.equal(db.size,0);
  await load(read,false,db,titles,p=>p);
  assert.equal(db.get('tafel').active,1);assert.equal(db.get('tafel').items.length,2);
  assert.deepEqual(db.get('tafel').items[0].styles[0].y,[1,5]);
});

test('embedded Tafel rows distinguish unknown skip counts from real zeroes across recalculation and save',async()=>{
  const encode=value=>new TextEncoder().encode(JSON.stringify(value)).buffer;
  const samples=[{}, {skipped:[2,0,4]}, {skipped:null}, {skipped:null,pending:{status:'待计算',error:'',hasData:true}}]
    .map((extra,i)=>({path:'sample'+i+'.csv',revision:'abc',options:{},styles:{},...extra}));
  const doc={route:'tafel',samples,active:2},db=new Map();
  await load(async cmd=>encode(cmd==='workspace_project'?doc:{plots:[],revision:'abc',skipped:[0,0,0]}),false,db,{tafel:true},p=>p);
  const state=db.get('tafel');
  assert.deepEqual(state.items.map(i=>i.data.skipped),[[0,0,0],[2,0,4],undefined,undefined]);
  for(const item of state.items)global.Advanced.restoreSkipped(item.data,item.importSkipped);
  const saved=project('tafel',state);
  assert.deepEqual(saved.samples.map(i=>i.skipped),[undefined,[2,0,4],null,null]);
  assert.equal(Object.hasOwn(saved.samples[0],'skipped'),false);
  assert.equal(Object.hasOwn(state.items[2].data,'skipped'),false);
});

test('publication presets preserve coordinates, discontinuities, axes and explicit overrides',()=>{
  for(const route of ['tafel','aurbach','long_ce','cycle_profiles','full_rate','full_cycling','symmetric_rate','symmetric_cycle']){
    const data={...scene,route,width:1120,height:650,series:[
      {x:[1,2,3],y:[1,null,3],color:'#222222',width:0,marker:'circle'},
      {x:[1,2],y:[100,110],axis:1,width:1,color:'#00FF00'}]};
    const before=JSON.stringify(data);
    const paper=styleScene(data,{publication:true});
    assert.equal(paper.serif,true);
    assert.equal(paper.grid,false);
    assert.equal(paper.series[0].width,0);
    assert.equal(paper.series[0].y,data.series[0].y);
    assert.equal(paper.series[1].axis,1);
    assert.equal(paper.series[1].x,data.series[1].x);
    assert.deepEqual(paper.limits,data.limits);
    const custom=styleScene(data,{publication:true,grid:true,serif:false,width:2.4,right:[80,103],colors:{1:'#123456'}});
    assert.equal(custom.series[1].color,'#123456');
    assert.equal(custom.series[1].width,2.4);
    assert.equal(custom.grid,true);
    assert.equal(custom.serif,false);
    assert.deepEqual(custom.rightLimits,[80,103]);
    assert.equal(JSON.stringify(data),before);
  }
  assert.throws(()=>styleScene(scene,{publication:1}));
});

test('a changed extracted input is rejected before replacing the workspace', async()=>{
  const encode=v=>new TextEncoder().encode(JSON.stringify(v)).buffer;
  const sample={path:'synthetic.csv',options:{},styles:{},revision:'sha256:'+'a'.repeat(64)};
  for(const pending of [undefined,{status:'待计算',error:'',hasData:true}]){
    const doc={route:'tafel',active:0,samples:[{...sample,pending}]};
    const sessions=new Map();
    const invoke=async cmd=>encode(cmd==='workspace_project'?doc:{plots:[],revision:'sha256:'+'b'.repeat(64)});
    await assert.rejects(load(invoke,true,sessions,{tafel:true},p=>p),/Project input changed/);
    assert.equal(sessions.size,0);
  }
});

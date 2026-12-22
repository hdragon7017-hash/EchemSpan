const test=require('node:test');
const assert=require('node:assert/strict');
const {groups,prepare,suggest}=require('../ui/intake.js');
require('../ui/advanced.js');
const {project,load}=globalThis.Advanced;
test('group mixed files by instrument and suggested method; leave ambiguous NDAX unassigned',()=>{
  const files=[{kind:'ndax',path:'synthetic/全电池/倍率/1.ndax'},{kind:'ndax',path:'synthetic/a-ACE.ndax'},
    {kind:'summary',path:'synthetic/汇总.xlsx'},{kind:'summary',path:'synthetic/汇总.csv'},{kind:'cex',path:'synthetic/对称/1.cex'}];
  const result=groups(files);
  assert.deepEqual(result.map(x=>x.method),['full_rate','aurbach','long_ce','symmetric_cycle']);
  assert.equal(result[2].paths.length,2);
  assert.equal(suggest({kind:'ndax',path:'unknown.ndax'}),'');
  assert.throws(()=>groups([...files,{kind:'project',path:'x.esproj'}]));
});
test('a dropped project follows the project loader; refuse empty intake',async()=>{
  const fn=files=>(cmd,args)=>{assert.equal(cmd,'native_intake');assert.equal(args.classify,true);return {files,missed:[],ignored:0};};
  assert.deepEqual(await prepare(fn([{kind:'project',path:'old.tafelproj'}]),['old.tafelproj'],null,false,{}),{project:'old.tafelproj'});
  await assert.rejects(prepare(fn([]),['folder'],null,false,{}));
});
test('never auto-fit unfinished input or access missing original files; round trip metadata',async()=>{
  const pending={status:'导入失败',error:'missing',hasData:false};
  const failed={path:'tmp/1.txt',options:{area:1.13},revision:'0-1900',pending,error:'missing',metadata:{sample_name:'A',notes:'check'}};
  const wait={...failed,path:'tmp/2.txt',revision:'120-1400',pending:{status:'待计算',error:'',hasData:true}};
  const doc=project('tafel',{items:[failed,wait],active:0});
  const db=new Map(),encode=d=>new TextEncoder().encode(JSON.stringify(d)).buffer;
  let count=0;
  const invoke=(cmd,args)=>{
    if(cmd==='workspace_project')return encode(doc);
    assert.equal(cmd,'workspace_analyze');assert.equal(args.route,'tafel_preview');
    assert.equal(args.path,'tmp/2.txt');count++;
    return encode({plots:[],metrics:[]});
  };
  await load(invoke,false,db,{tafel:true},()=>{});
  const items=db.get('tafel').items;
  assert.equal(items[0].metadata.notes,'check');assert.equal(items[0].metadata.sample_name,'A');
  assert.equal(items[0].data,undefined);assert.equal(count,1);
  assert.deepEqual(items[1].data.metrics,[]);
  doc.samples[0].pending.status='成功';
  await assert.rejects(load(invoke,false,new Map(),{tafel:true},()=>{}));
});

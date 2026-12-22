const test=require('node:test');
const assert=require('node:assert/strict');
const {matching,resultRows,statusOf}=require('../ui/lab-layout.js');
const {merge}=require('../ui/presets.js');
const t=(zh,en)=>en;
const items=[
 {path:'synthetic/CE/First.csv',metadata:{sample_name:'示例A',test_conditions:'20 mA'},data:{metrics:[['CE',0,'%'],['J',1/3,'mA']]}},
 {path:'synthetic/CE/bad.csv',error:'Incomplete',pending:{status:'导入失败'}},
 {path:'synthetic/CE/wait.csv',pending:{status:'待计算'},error:'pending',data:{metrics:[]}},
 {path:'synthetic/CE/Last.csv',data:{metrics:[['J',1.2345678901234567,'mA'],['CE',null,'%'],['J',3,'A']]}}
];
test('classic selectors filter by display name, original file, experimental metadata and saved status',()=>{
 const original=structuredClone(items);
 assert.deepEqual(matching(items,'示例',''),[0]);
 assert.deepEqual(matching(items,' FIRST ','ok'),[0]);
 assert.deepEqual(matching(items,'20 MA',''),[0]);
 assert.deepEqual(matching(items,'','failed'),[1]);
 assert.deepEqual(matching(items,'','pending'),[2]);
 assert.deepEqual(matching(items,'','ok'),[0,3]);
 assert.deepEqual(matching(items,'not here',''),[]);
 assert.equal(statusOf({error:'retry'}),'failed');
 assert.deepEqual(items,original);
});
test('batch table aligns each unit and preserves precision, missing data and zero',()=>{
 const info=resultRows(items,[0,1,2,3],t);
 assert.deepEqual(info.headers,['Sample','Status','CE (%)','J (mA)','J (A)']);
 assert.deepEqual(info.row(0),['示例A','Analyzed',0,1/3,null]);
 assert.deepEqual(info.row(1),['bad.csv','Check input',null,null,null]);
 assert.deepEqual(info.row(2),['wait.csv','Pending',null,null,null]);
 assert.deepEqual(info.row(3),['Last.csv','Analyzed',null,1.2345678901234567,3]);
});
test('legacy preset transfer keeps both the native default and original files intact',()=>{
 const row={name:'TemplateA',area_cm2:1.13,cathodic_range_v:[-.06,-.03],anodic_range_v:[.03,.06],export_range_v:[-.2,.2]};
 const doc={format:'tafel-analyzer-parameter-templates',version:1,templates:[row],startup_default:'TemplateA'};
 const before=structuredClone(doc),value=merge(doc,[],null);
 assert.equal(value.active,'TemplateA');assert.equal(value.added,1);
 assert.deepEqual(value.values[0].options,{area:1.13,auto:false,bounds:[-.06,-.03,.03,.06]});
 assert.deepEqual(value.values[0].style.exportRange,[-.2,.2]);
 const local=[{name:'templatea',options:{area:2}}];
 assert.deepEqual(merge(doc,local,'templatea'),{values:local,active:'templatea',added:0});
 assert.throws(()=>merge({...doc,templates:[{...row,area_cm2:0}]},[],null));
 assert.deepEqual(doc,before);
});

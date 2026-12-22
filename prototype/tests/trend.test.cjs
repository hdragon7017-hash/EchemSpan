'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
for(const source of ['trend-data','trend-plot','vector','advanced'])require('../ui/'+source+'.js');
const {TrendData:D,TrendPlot:P,Advanced:A}=globalThis;
function item(path='synthetic/raw/abc.txt',density=1){
  return {path,applied:{area:1.24},options:{area:999},
    data:{revision:'xx',metrics:[['E',0],['log',Math.log10(density)],['density',density]],
      tables:[null,{rows:[['c',-10,1,.99,5,-.05,-.01],['a',20,1,.98,6,.01,.05]]}]}};
}
test('each frozen trend record uses the applied area, branch bounds and slope convention',()=>{
  const state={items:[item(),item('synthetic/alternate/abc.txt',5)]};
  const frozen=JSON.stringify(state.items.map(i=>i.data));
  const q=D.request(state,true);
  assert.notEqual(q.inputs[0].group,q.inputs[1].group);
  const r=q.inputs[0].record;
  assert.equal(r.area_cm2,1.24);
  assert.deepEqual(r.cathodic_range_v,[-.05,-.01]);
  assert.equal(D.value(r,'beta_cathodic'),100);
  assert.equal(D.value(r,'beta_anodic'),50);
  assert.equal(r.potential_v,0);
  assert.equal(JSON.stringify(state.items.map(i=>i.data)),frozen);
  state.items[1].data.tables[1].rows[0][1]=1;
  state.items.push({path:'missing.csv',error:'no fit'});
  const again=D.request(state,true);
  assert.match(again.inputs[1].record.reason,/Invalid Tafel slope/);
  assert.equal(again.inputs[2].record.reason,'no fit');
  assert.equal(again.inputs[2].include,false);
});
test('trend edits survive removal, insertion and a portable project without source paths',()=>{
  const state={items:[item(),item('synthetic/alternate/abc.txt',5)],active:0};
  D.initialize(state,false);
  Object.assign(state.items[1].trend,{group:'Zn 2',label:'重复 2',numeric_x:1.5});
  state.trend.settings.mode='numeric';state.trend.baseline_key='Zn 2|1.5|1';
  state.items.shift();state.items.push(item('synthetic/raw/new.txt',8));
  const doc=A.project('tafel',state);
  assert.equal(doc.trend.inputs[0].group,'Zn 2');
  assert.notEqual(doc.trend.inputs[0].id,doc.trend.inputs[1].id);
  assert.ok(!JSON.stringify(doc.trend).includes('synthetic/raw/'));
  const loaded=D.restore({items:[item('temp/abc.txt'),item('temp/new.txt')]},doc,false);
  assert.deepEqual(D.persist(loaded),doc.trend);
  assert.equal(D.request(loaded,false).baseline_key,state.trend.baseline_key);
  assert.throws(()=>D.restore({items:[item('wrong.txt'),item('new.txt')]},doc,false));
  doc.trend.inputs[1].id=doc.trend.inputs[0].id;
  assert.throws(()=>D.restore({items:[item('abc.txt'),item('new.txt')]},doc,false));
});
test('legacy records match duplicate paths by ID and do not count the single fit twice',()=>{
  const input=(record_id,group)=>({record_id,group,include:true,label:group,numeric_x:null});
  const source='synthetic/old/file.txt';
  const state={items:[item(),item(),item()],snapshot:{single:{name:'single'},rows:[
    {source,metadata:{experiment_date:'2025-11-20'}},{source,metadata:{reference_electrode:'Zn'}}],
    trend:{version:1,inputs:[input(source+'#2','second'),input(source,'first')],settings:D.defaults(false),baseline_key:'second||1'}}};
  const s=D.restore(state,{legacyImport:true},false);
  assert.equal(s.items[0].trend.include,false);
  assert.equal(s.items[1].trend.group,'first');
  const q=D.request(s,false);
  assert.deepEqual(q.inputs.slice(0,2).map(i=>i.group),['second','first']);
  assert.equal(q.inputs[0].record.reference_electrode,'Zn');
  assert.equal(q.inputs[1].record.experiment_date,'2025-11-20');
  assert.equal(q.baseline_key,'second||1');
  state.snapshot.trend.inputs[0].record_id=source;
  assert.throws(()=>D.restore(state,{legacyImport:true},false));
});
test('trend SVG shares log-scale gap handling and preserves text safely',()=>{
  const settings={...D.defaults(false),log_y:true};
  const summary={key:'k',group:'样品 <A&>',count:2,x:null,mean:2,sample_sd:2.5};
  const included=[.1,3.9].map(density=>({group:summary.group,record:{density_ma_cm2:density}}));
  const scene=P.scene({settings,included,summaries:[summary],regressions:[]},false);
  assert.equal(scene.skipped,1);
  assert.equal(scene.points[0].sd,null);
  const svg=EchemVector(scene);
  assert.match(svg,/样品 &lt;A&amp;&gt;/);
  assert.match(svg,/circle/);
  assert.doesNotMatch(svg,/NaN|Infinity/);
});
test('numeric trend preserves the descriptive fit and flags a large X offset',()=>{
  const settings={...D.defaults(true),mode:'numeric',descriptive_regression:true};
  const group='A';
  const summaries=[0,1,2].map(i=>({x:1e12+i,group,mean:i+1,sample_sd:null}));
  const included=summaries.map(i=>({group,numeric_x:i.x,record:{density_ma_cm2:i.mean}}));
  const scene=P.scene({settings,included,summaries,regressions:[{group,slope:1,intercept:1-1e12,r_squared:1}]},true);
  assert.equal(scene.illConditioned,true);
  const svg=EchemVector(scene);
  assert.match(svg,/stroke-dasharray/);assert.match(svg,/R² = 1/);
  assert.doesNotMatch(svg,/NaN|Infinity/);
});

test('the two-page Origin export uses frozen measurements, fits, units and area',()=>{
  const sample=item('synthetic/raw/Demo-02.txt',7.5);
  sample.data.tables[0]={rows:[[-.05,-.004,Math.log10(4/1.24)],[.03,.002,Math.log10(2/1.24)]]};
  const out=A.tafelOrigin(sample);
  assert.equal(out.source,'Demo-02.txt');
  assert.equal(out.area,1.24);
  assert.equal(out.measured,sample.data.tables[0].rows);
  assert.deepEqual(out.fits,[[-10,1,.99,5,-.05,-.01],[20,1,.98,6,.01,.05]]);
  assert.deepEqual(out.cross,[0,Math.log10(7.5),7.5]);
  assert.throws(()=>A.tafelOrigin({...sample,error:'invalid fit'}));
});

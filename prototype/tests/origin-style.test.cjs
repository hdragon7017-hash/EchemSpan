'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
require('../ui/advanced.js');
require('../ui/comparison.js');
const {originScene,originBook,publish}=global.Advanced;
const {combine}=global.Comparison;
const palette=['#97B4CD','#EB8182','#FEB48A','#FEB8F9'];
const points={x:[0,1,2],y:[1,null,3]};
const plot=(route,series,plotIndex=0)=>({route,plotIndex,xlabel:'Time',ylabel:'Voltage',limits:[0,2,-1,4],series});
const identity=(p,route,plotIndex)=>({...p,route,plotIndex,limits:[0,2,-1,4]});
const line=(more={})=>({...points,width:1.5,marker:'none',color:'#000000',...more});

test('every direct Origin payload uses thesis colors without mutating the scene',async()=>{
 for(const route of ['tafel','aurbach','long_ce','cycle_profiles','symmetric_cycle','symmetric_rate','full_cycling','full_rate']){
  const input=plot(route,[line({width:0,marker:'circle'}),line({dash:[4,2]})]);
  const before=JSON.stringify(input);let sent;
  await publish(async(cmd,data)=>{assert.equal(cmd,'workspace_publish');sent=JSON.parse(new TextDecoder().decode(data.slice(1)));},3,input,{sampleIndex:1});
  assert.equal(sent.originStyled,true);assert.equal(sent.route,route);assert.equal(sent.plotIndex,0);
  assert.equal(sent.series[0].color,palette[1]);assert.equal(sent.series[0].width,0);assert.equal(sent.series[0].radius,7.5);
  assert.equal(sent.series[1].width,3);assert.deepEqual(sent.series[1].dash,[4,2]);
  assert.deepEqual(sent.series.map(s=>s.y),input.series.map(s=>s.y));assert.deepEqual(sent.limits,input.limits);
  assert.equal(JSON.stringify(input),before);
 }
});

test('sample identity survives sorting and duplicate labels in overlay and book',async()=>{
 const entries=[{name:'Same',onset:1,plot:plot('long_ce',[line({width:0,marker:'circle'})])},
  {name:'Same',onset:9,plot:plot('long_ce',[line({width:0,marker:'hollow'})])}];
 const overlay=combine(entries,'long_ce',identity);
 assert.deepEqual(overlay.series.map(s=>s.originSampleIndex),[1,0]);
 const result=originScene(overlay,{sampleOrder:['Same','Same']});
 assert.deepEqual(result.series.map(s=>s.color),[palette[1],palette[0]]);
 assert.deepEqual(result.series.map(s=>s.marker),['hollow','circle']);
 const book={route:'long_ce',samples:entries,plots:[overlay,{...overlay,originSampleIndex:1,series:[line()]}]};
 let sent;await publish(async(_cmd,data)=>{sent=JSON.parse(new TextDecoder().decode(data.slice(1)));},6,book);
 assert.deepEqual(sent.plots[0].series.map(s=>s.color),[palette[1],palette[0]]);
 assert.equal(sent.plots[1].series[0].color,palette[1]);
 assert.equal(book.plots[1].series[0].color,'#000000');
});

test('paired cycle profiles and explicit overrides retain semantics',()=>{
 const input=plot('cycle_profiles',[line({cycle:5}),line({cycle:5,dash:[5,3]}),line({cycle:10}),line({cycle:10,dash:[5,3]})]);
 const styled=originScene(input);
 assert.deepEqual(styled.series.map(s=>s.color),[palette[0],palette[0],palette[1],palette[1]]);
 assert.deepEqual(styled.series[1].dash,[5,3]);assert.deepEqual(styled.series[3].dash,[5,3]);
 const custom=originScene(input,{style:{width:2.2,colors:{1:'#123456'}}});
 assert.equal(custom.series[1].color,'#123456');assert.equal(custom.series[1].width,2.2);
 assert.equal(custom.series[1].cycle,5);
});

test('right-axis and Tafel roles preserve their markers and independent axes',()=>{
 const input=plot('full_cycling',[line({width:0,marker:'circle'}),line({axis:1,width:0,marker:'hollow'})]);input.rightLimits=[95,100];
 const out=originScene(input,{sampleIndex:2});
 assert.deepEqual(out.series.map(s=>s.color),[palette[2],palette[2]]);
 assert.deepEqual(out.series.map(s=>s.axis??0),[0,1]);assert.deepEqual(out.rightLimits,[95,100]);
 const tafel=originScene(plot('tafel',[line({width:0,marker:'circle'}),line(),line(),line({width:0,marker:'x'})]));
 assert.deepEqual(tafel.series.map(s=>s.color),[palette[0],palette[1],palette[2],palette[3]]);
 assert.equal(tafel.series[3].marker,'x');
});


test('filtered selected samples keep global colors and per-sample custom colors',()=>{
 const entries=[{name:'Same',originSampleIndex:0,plot:plot('full_cycling',[line()])},
  {name:'Same',originSampleIndex:3,plot:plot('full_cycling',[line()])}];
 const overlay=combine(entries,'full_cycling',identity);
 const styles=originScene(overlay,{sampleOrder:['Same','Same'],explicitIndexColors:{3:'#112233'}});
 assert.deepEqual(styles.series.map(s=>s.color),[palette[0],'#112233']);
 const book=originBook({samples:[{name:'Same',originSampleIndex:0},{name:'Same',originSampleIndex:3,color:'#112233',originExplicitColor:true}],plots:[overlay]});
 assert.deepEqual(book.plots[0].series.map(s=>s.color),[palette[0],'#112233']);
});

test('both Origin routes use the approved style and keep paired branches distinct',()=>{
 const approved=require('../../templates/ThesisStyle/ThesisStyle.json');
 const input=plot('cycle_profiles',[line({cycle:1}),line({cycle:1}),line({cycle:2}),line({cycle:2})]);
 const original=JSON.stringify(input);
 const quick=originScene(input);
 const complete=originBook({plots:[input],samples:[{name:'Demo'}]}).plots[0];
 assert.deepEqual(quick,complete);
 assert.deepEqual(quick.series.map(s=>s.color),[0,0,1,1].map(i=>approved.colors[i]));
 assert.deepEqual(quick.series.map(s=>!!s.dash?.length),[false,true,false,true]);
 assert.ok(quick.series.every(s=>s.width===approved.line_pt));
 assert.equal(JSON.stringify(input),original);
 const scatter=originScene(plot('cycle_profiles',[line({width:0}),line({width:0}),line({width:0})],1));
 assert.deepEqual(scatter.series.map(s=>s.color),approved.colors.slice(0,3));
 assert.equal(scatter.series[0].radius*2,approved.marker.size_pt);
 assert.equal(originScene(input,{style:{grid:true}}).grid,true);
});

test('Tafel measured, branches and intersection colors agree in quick and fitted projects',()=>{
 const input=plot('tafel',[line(),line(),line(),line()]);
 const style={colors:{1:'#112233'}};
 const item={path:'Sample.txt',data:{tables:[{rows:[]},{rows:[]}],metrics:[]},styles:[style]};
 const fitted=global.Advanced.tafelOrigin(item,1);
 assert.deepEqual(fitted.colors,originScene(input,{sampleIndex:1,style}).series.map(s=>s.color));
});

test('rate label remains above the final complete discharge when a stage ends early',()=>{
 require('../ui/publication.js');
 const item={data:{tables:[{}, {headers:['First cycle','Last cycle','Current (mA)'],rows:[[1,1,1],[2,3,2]]}]}};
 const chart={series:[{x:[1,2],y:[90,89]}]};
 const original=global.Publication.fullDetails(item,'full_rate',chart);
 const result=global.Publication.fullDetails(item,'full_rate',chart,{origin:true});
 assert.deepEqual(result.notes.map(n=>[n.x,n.y,n.text]),[[1,90,'1'],[2,89,'2']]);
 assert.equal(original.notes[1].x,2.5);
});

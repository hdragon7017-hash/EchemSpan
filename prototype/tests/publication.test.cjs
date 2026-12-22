const test=require('node:test');
const assert=require('node:assert/strict');
const {build,layouts}=require('../ui/publication.js');
function makeScene(plot,route,index){
 const values=plot.series.flatMap(s=>s.x.filter(Number.isFinite));
 const ys=plot.series.filter(s=>!s.axis).flatMap(s=>s.y.filter(Number.isFinite));
 return {...plot,route,plotIndex:index,limits:plot.limits||[Math.min(...values)-1,Math.max(...values)+1,Math.min(...ys)-1,Math.max(...ys)+1],rightLimits:plot.series.some(s=>s.axis===1)?[0,110]:null};
}
const plot=()=>({xlabel:'X',ylabel:'Y',series:[{label:'data',x:[0,1,100],y:[0,1,2],color:'#123456'}]});
test('all eight routes preserve computed data and labels',()=>{
 for(const route of Object.keys(layouts)){
  const input=plot(),before=structuredClone(input),s=build(input,route,0,makeScene);
  assert.equal(s.route,route);assert.equal(s.width,576);assert.equal(s.height,432);assert.equal(s.xlabel,'X');assert.deepEqual(input,before);assert.deepEqual(s.series[0].x,[0,1,100]);
 }
 assert.equal(Object.keys(layouts).length,8);
});
test('symmetric plots default to full duration even with saved zoom',()=>{
 for(const route of ['symmetric_cycle','symmetric_rate']){const p=plot();p.limits=[0,2,0,3];p.xticks=[[1,'1']];const s=build(p,route,0,makeScene);assert.ok(s.limits[1]>=100);assert.equal(s.xticks,undefined);assert.deepEqual(p.limits,[0,2,0,3]);}
});
test('fitted series and right axis remain intact',()=>{
 const p=plot();p.series.push({label:'fit',x:[0,1],y:[2,3]},{label:'CE',axis:1,x:[0,1],y:[98,99]});p.rightLabel='CE';
 const s=build(p,'full_cycling',0,makeScene,{width:7,height:5});assert.equal(s.width,672);assert.deepEqual(s.rightLimits,[0,110]);assert.equal(s.rightLabel,'CE');assert.equal(s.series[1].label,'fit');
});
test('invalid inputs fail without modifying the source',()=>{
 const p=plot();assert.throws(()=>build(p,'missing',0,makeScene));assert.throws(()=>build(p,'tafel',0,makeScene,{width:NaN}));assert.throws(()=>build(p,'tafel',0,makeScene,{height:31}));
 p.series[0].y=[0];assert.throws(()=>build(p,'tafel',0,makeScene));assert.deepEqual(p.series[0].y,[0]);
 assert.throws(()=>build({series:[{x:[null],y:[null]}]},'tafel',0,makeScene));
 assert.throws(()=>build(plot(),'tafel',0,()=>({limits:[0,0,0,1]})));
});
test('PNG embeds correct 600 dpi physical dimensions and rejects truncation',()=>{
 const {pngDpi}=require('../ui/publication.js');
 const input=Uint8Array.from(Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aWQAAAAASUVORK5CYII=','base64'));
 const out=pngDpi(input),data=new DataView(out.buffer),pos=33;
 assert.equal(Buffer.from(out.slice(pos+4,pos+8)).toString(),'pHYs');assert.equal(data.getUint32(pos+8),23622);assert.equal(data.getUint32(pos+12),23622);assert.equal(out[pos+16],1);
 assert.equal(Buffer.from(pngDpi(out)).equals(Buffer.from(out)),true);
 assert.throws(()=>pngDpi(input.slice(0,-1)));
});
test('SVG contains axis labels, annotation and both fitted lines',()=>{
 require('../ui/chart.js');require('../ui/vector.js');const p=plot();p.xlabel='Potential (V)';p.ylabel='log(j)';p.notes=[{relative:true,x:.5,y:.5,text:'current 2 mA',align:'center'}];p.series.push({label:'Cathodic fit',x:[0,1],y:[0,1],color:'#d95f0e'},{label:'Anodic fit',x:[1,2],y:[1,2],color:'#1b9e77'});
 const s=build(p,'tafel',0,makeScene),svg=globalThis.EchemVector(s);for(const text of ['Potential (V)','log(j)','current 2 mA','Cathodic fit','Anodic fit','#d95f0e','#1b9e77'])assert.ok(svg.includes(text),text);
});
test('symmetric axes match classic aspect ratio',()=>{const s=build(plot(),'symmetric_cycle',0,makeScene),[l,t,r,b]=s.box;assert.ok(Math.abs((b-t)/(r-l)-14.96/30)<1e-12);});
test('Tafel legend has framed keys in SVG and can be hidden',()=>{
 require('../ui/chart.js');require('../ui/vector.js');
 const p=plot();p.series[0].marker='circle';p.series[0].width=2;
 const s=build(p,'tafel',0,makeScene),svg=globalThis.EchemVector(s);
 assert.equal(s.classicLegend,true);assert.match(svg,/stroke="#777"/);assert.ok(svg.includes('>data</text>'));
 assert.doesNotMatch(globalThis.EchemVector({...s,hideLegend:true}),/stroke="#777"/);
});
test('publication legends preserve all labels in multiple columns or report overflow',()=>{
 require('../ui/chart.js');require('../ui/vector.js');
 const p=plot();p.series=Array.from({length:22},(_,i)=>({label:'S'+i,x:[0,1],y:[0,1],color:'#123456'}));
 for(const route of Object.keys(layouts)){
  const s=build(p,route,0,makeScene),l=globalThis.EchemChart.legendLayout(s),svg=globalThis.EchemVector(s);
  assert.ok(l.widths.length>1);for(const line of p.series)assert.ok(svg.includes('>'+line.label+'</text>'));
 }
 const s=build({...p,series:[{...p.series[0],label:'long '.repeat(300)}]},'tafel',0,makeScene);
 assert.throws(()=>globalThis.EchemVector(s),/Legend does not fit/);
 assert.doesNotThrow(()=>globalThis.EchemVector({...s,hideLegend:true}));
});
test('long synthetic full-cell sample names wrap at the default figure size without losing characters in SVG',()=>{
 require('../ui/chart.js');require('../ui/vector.js');
 const labels=['Synthetic cycling sample A — '+'test-series-'.repeat(4),'合成倍率示例 B — '+'synthetic-stage-'.repeat(4)];
 for(const [i,route] of ['full_cycling','full_rate'].entries()){
  const p=plot();p.series[0].label=labels[i];const s=build(p,route,0,makeScene);
  const l=globalThis.EchemChart.legendLayout(s),lines=l.columns.flat().flatMap(e=>e.lines);
  assert.ok(lines.length>1);assert.equal(lines.join(''),labels[i]);
  const svg=globalThis.EchemVector(s);for(const line of lines)assert.ok(svg.includes('>'+line+'</text>'),line);
 }
});
test('Tafel raw and fitted selections use only existing calculated curves',()=>{
 const p=plot();p.series.push({label:'fit',x:[0,1],y:[1,2]});
 assert.equal(build(p,'tafel',0,makeScene,{tafelMode:'raw'}).series.length,1);
 assert.equal(build(p,'tafel',0,makeScene,{tafelMode:'fit'}).series[0].label,'fit');
 assert.throws(()=>build(plot(),'tafel',0,makeScene,{tafelMode:'fit'}));
 assert.throws(()=>build(p,'tafel',0,makeScene,{tafelMode:'bad'}));
});
test('Aurbach open frame and horizontal grid appear in SVG only when selected',()=>{
 require('../ui/chart.js');require('../ui/vector.js');
 const a=build(plot(),'aurbach',0,makeScene),normal=build(plot(),'long_ce',0,makeScene);
 const svg=globalThis.EchemVector({...a,hideLegend:true}),other=globalThis.EchemVector({...normal,grid:true,hideLegend:true});
 const rect=/<rect[^>]+fill="none" stroke=/;
 assert.equal(a.gridAxis,'y');assert.equal(a.openSpines,true);assert.doesNotMatch(svg,rect);assert.match(other,rect);
 const grid=svg.match(/<path d="([^"]*)" fill="none" stroke="#e4e8e7"/);assert.ok(grid);for(const segment of grid[1].split('M').filter(Boolean)){const match=segment.match(/^([^ ]+) ([^L]+)L([^ ]+) (.+)$/);assert.ok(match);assert.equal(Number(match[2]),Number(match[4]));}
});
test('single-cycle overlay uses measured mV, branch windows, and dip coordinates',()=>{
 const {profileSeries}=require('../ui/publication.js');
 const p={series:[{cycle:1,x:[0,2],y:[0,1]},{cycle:1,x:[0,4],y:[0,-1]},{cycle:2,x:[0,6],y:[0,1]},{cycle:2,x:[0,8],y:[0,-1]}]};const rows=[['Formal',2,500,-40,30,12,-52,1.25,''],['Activation',2,3,-999,-999,null,null,null,'']];const before=structuredClone(p);
 const lines=profileSeries(p,2,rows);assert.deepEqual(lines[2].x,[3,4.5]);assert.deepEqual(lines[2].y,[.03,.03]);assert.deepEqual(lines[3].x,[4,6]);assert.deepEqual(lines[3].y,[-.04,-.04]);assert.deepEqual(lines[4].x,[1.25]);assert.deepEqual(lines[4].y,[-.052]);assert.deepEqual(p,before);
 const s=build(p,'cycle_profiles',0,makeScene,{cycle:2,profileRows:rows});const svg=globalThis.EchemVector(s);assert.ok(svg.includes('stroke-dasharray="5 3"'));assert.ok(svg.includes('fill="#c46646"'));
 assert.equal(profileSeries(p,2,[['正式',2,500,null,null,null,null,null,'']]).length,2);
 assert.equal(profileSeries(p,2,[rows[0],rows[0]]).length,2);assert.throws(()=>profileSeries(p,3,rows));
});
test('full-cell conditions and rate labels use only recorded data and escape SVG',()=>{
 const {fullDetails}=require('../ui/publication.js');const p={xlabel:'Cycle',ylabel:'Capacity',series:[{x:[1,2,3,4],y:[30,20,15,12]}]};const item={applied:{loading:2},data:{tables:[{headers:['Cycle','Current (mA)'],rows:[[1,1],[2,1],[3,2]]},{headers:['First cycle','Last cycle','Current (mA)'],rows:[[1,2,1],[3,4,2],[5,6,null]]}]}};
 const rate=fullDetails(item,'full_rate',p);assert.equal(rate.condition,'Current (mA)\nCathode loading 2 mg/cm²');assert.deepEqual(rate.notes.map(n=>[n.x,n.y,n.text]),[[1.5,30,'1'],[3.5,15,'2']]);
 const cycle=fullDetails(item,'full_cycling',p);assert.equal(cycle.condition,'Current 1, 2 mA\nCathode loading 2 mg/cm²');
 assert.equal(fullDetails({data:{tables:[]}},'full_cycling',p).condition,'');
 const scene=build(p,'full_rate',0,makeScene,{extraNotes:rate.notes,condition:'Loading <2 mg/cm²>'});const svg=globalThis.EchemVector(scene);assert.ok(svg.includes('Loading &lt;2 mg/cm²&gt;'));assert.ok(svg.includes('>1</text>'));assert.ok(svg.includes('>2</text>'));
});


test('oversized typography reserves real space for both vertical axes and respects the symmetric page ratio',()=>{
 const {fitPaper}=require('../ui/publication.js');
 const shape={box:[50,20,660,480],width:700,height:520,textSize:25,rightLimits:[0,110],figureTitle:'Figure'};
 const [l,t,r,b]=fitPaper({...shape}).box;
 assert.ok(l>100&&r<600&&t>40&&b<450);
 const [x0,y0,x1,y1]=fitPaper({...shape,route:'symmetric_cycle'}).box;
 assert.ok(Math.abs((y1-y0)/(x1-x0)-14.96/30)<1e-12);
 assert.throws(()=>fitPaper({...shape,width:140,height:110}),/axes/);
});

test('paper rate labels clear the top border and a wide key leaves room for conditions',()=>{
  require('../ui/chart.js');require('../ui/vector.js');
  const p={series:[{x:[1,2,3],y:[98,97,94],label:'Sample with a long name '+ 'abc'.repeat(10)}]};
  const limits=[0,4,0,100];
  const scene=build(p,'full_rate',0,q=>({...q,limits}),{
    extraNotes:[{x:2,y:98,align:'center',text:'0.75'}],
    condition:'Current (mA)\nCathode loading 1.31 mg/cm²'});
  assert.deepEqual(limits,[0,4,0,100]);
  assert.equal(scene.limits[3],110);
  const layout=globalThis.EchemChart.legendLayout(scene);
  assert.ok(layout.y+layout.height<scene.box[3]-.05*(scene.box[3]-scene.box[1])-30);
  const svg=globalThis.EchemVector(scene);
  assert.match(svg,/>0\.75<\/text>/);
  assert.match(svg,/>Current \(mA\)<\/text>/);
  assert.match(svg,/>Cathode loading 1\.31 mg\/cm²<\/text>/);
});

const test=require('node:test');
const assert=require('node:assert/strict');
const {pick,select,forExport}=require('../ui/representative.js');
function item(numbers,options={}){
 const series=numbers.flatMap(n=>[{cycle:n,x:[0,1],y:[0,1],label:'Charge',color:'#000000'},{cycle:n,x:[0,2],y:[0,-1],label:'Discharge',color:'#000000'}]);
 return {path:'sample.ndax',applied:{from:options.from??1,diameter:12},data:{plots:[{xlabel:'capacity',series},{title:'Other',series:[]}],tables:[{headers:['Cycle','ID','CE (%)'],rows:numbers.map(n=>[n,n,99])},{title:'other',rows:[]}],metrics:[['Decline onset',options.onset??null,'']]}};
}
test('automatic representative picks endpoints, onset nearest with lower tie, rounded targets, offsets and sparse cycles',()=>{
 assert.deepEqual(pick([1,2,3,4],null),[1,2,3,4]);
 assert.deepEqual(pick(Array.from({length:100},(_,i)=>i+1),null),[1,30,50,80,100]);
 assert.deepEqual(pick([1,10,20,30,40,50,60,70,80,90,100],55),[1,10,20,40,50]);
 assert.deepEqual(pick([21,22,23,24,25,26,27,28,29,30,31],null),[21,24,26,28,31]);
 assert.deepEqual(pick([3,1,2],1),[1]);
 for(const input of [[],[1,1],[0,2],[1,1.5]])assert.throws(()=>pick(input,null));
 assert.throws(()=>pick([1,2],NaN));
});
test('manual selection sorts, styles ordinal labels, preserves source and unrelated records',()=>{
 const source=item([1,2,3,11,12,13,21]);const before=structuredClone(source),selected=select(source,'21, 13, 12, 11, 3,2,1');
 assert.deepEqual(source,before);assert.deepEqual(selected.applied.cycles,[1,2,3,11,12,13,21]);
 assert.deepEqual(selected.data.plots[0].series.filter((_,i)=>i%2===0).map(s=>s.label),['1st','2nd','3rd','11th','12th','13th','21st']);
 assert.deepEqual(selected.data.plots[0].series.filter((_,i)=>i%2===0).map(s=>s.color),['#97b4cd','#8b0800','#e51800','#ff3e1c','#ff5b00','#ff9000','#97b4cd']);
 assert.ok(selected.data.plots[0].series.filter((_,i)=>i%2===1).every(s=>s.label===''));assert.deepEqual(selected.data.plots[1],source.data.plots[1]);assert.deepEqual(selected.data.tables,source.data.tables);
 selected.data.plots[0].series[0].x[0]=99;assert.equal(source.data.plots[0].series[0].x[0],0);
});
test('automatic selection honors applied range, CE, and onset; keeps existing options',()=>{
 const source=item([10,11,12,13,14,15,16,17,18,19,20],{from:10,onset:17});source.data.tables[0].rows[1][2]=null;
 const result=select(source,'');assert.deepEqual(result.applied.cycles,pick([10,12,13,14,15,16,17,18,19,20],17));assert.equal(result.applied.diameter,12);assert.equal(result.applied.from,10);
});
test('rejects malformed, unavailable or ambiguous selections and metadata',()=>{
 const source=item([1,2]);
 for(const value of ['1,1','1,','0','1.2','1e2','-1','3'])assert.throws(()=>select(source,value));
 assert.throws(()=>select({},''));const broken=item([1,2]);broken.data.plots[0].series.pop();assert.throws(()=>select(broken,'2'));
 const missingCE=item([1,2]);missingCE.data.tables[0].rows[0][2]=null;assert.throws(()=>select(missingCE,''));assert.deepEqual(select(missingCE,'1').applied.cycles,[1]);
 const missingOnset=item([1,2]);missingOnset.data.metrics=[];assert.throws(()=>select(missingOnset,''));
 const invalid=item([1]);invalid.data.plots[0].series[0].y[0]=null;assert.throws(()=>select(invalid,'1'));
});

test('rapid zero corrects onset before selecting representative cycles',()=>{
 const source=item([1,2,3,4,5,6]);source.data.tables[0].rows.forEach((r,i)=>r[2]=i===1?0:99);
 assert.deepEqual(select(source,'').applied.cycles,[1,2]);
 const early=item([1,2,3,4,5,6]);early.data.tables[0].rows.forEach((r,i)=>r[2]=[99,45,0,99,99,99][i]);early.data.metrics[0][1]=6;
 assert.deepEqual(select(early,'').applied.cycles,[1,2]);
 const late=item([1,2,3,4,5,6]);late.data.tables[0].rows.forEach((r,i)=>r[2]=[99,99,99,99,99,0][i]);late.data.metrics[0][1]=3;
 assert.deepEqual(select(late,'').applied.cycles,[1,2,3]);
});
test('manual Origin picks resolve against the source, including cycles omitted from the preview',async()=>{
 const source=item([1]);source.applied.cycles=[1];source.data.revision='saved';
 const before=structuredClone(source);
 const invoke=async(command,{route,options})=>{
   assert.equal(command,'workspace_analyze');assert.equal(route,'cycle_profiles');
   const cycles=options.cycles.filter(n=>n<=3),omitted=options.cycles.filter(n=>n>3);
   return Buffer.from(JSON.stringify({...item(cycles).data,revision:'saved',params:{cycles,omitted}}));
 };
 const mixed=await forExport(source,'30, 2',invoke,true);
 assert.deepEqual(mixed.data.plots[0].series.map(s=>s.label),['2nd','']);
 assert.deepEqual(mixed.applied.cycles,[2,30]);
 assert.deepEqual(mixed.data.params.omitted,[30]);
 const none=await forExport(source,'30',invoke,false);
 assert.deepEqual(none.data.plots[0].series,[]);
 assert.deepEqual(none.data.params.omitted,[30]);
 await assert.rejects(forExport(source,'1',async()=>Buffer.from('{"revision":"changed"}'),false),/Source changed/);
 assert.deepEqual(source,before);
});

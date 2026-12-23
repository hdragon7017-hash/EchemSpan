'use strict';
// CLI adapter around the actual UI book builder. No Origin instance is used.
const fs = require('fs');
const {spawnSync} = require('child_process');
const path = require('path');
require('../prototype/ui/comparison.js');
require('../prototype/ui/advanced.js');
require('../prototype/ui/publication.js');
require('../prototype/ui/books.js');

const [exe, route, source, output, layout] = process.argv.slice(2);
if (!exe || !route || !source || !output) throw Error('Usage: node native_book_payload.cjs EXE ROUTE SOURCE OUTPUT.json');
const options = route === 'aurbach' && layout==='classic' ? {area:1.13} : route === 'cycle_profiles' ? {cycles:[1,2,3]} :
  route.startsWith('full_') ? {mass:10, formation:0,...(layout==='classic'?{loading:1.31}:{})} : {};
const revision = () => {
  const s=fs.statSync(source,{bigint:true});
  return `${s.size}-${s.mtimeNs}`;
};
function analyze(opts) {
  const before=revision();
  const p=spawnSync(exe,['--analyze',route,source,JSON.stringify(opts)],
    {encoding:'utf8',maxBuffer:1024*1024*1024,windowsHide:true,timeout:180000});
  if(p.error) throw p.error;
  if(p.status!==0) throw Error(`Analyze ${route}: ${p.stderr}`);
  if(before!==revision()) throw Error('Input changed during analysis');
  const data=JSON.parse(p.stdout); data.revision=before; return data;
}
function range(values) {
  if(!values.length) throw Error('Missing finite plot coordinates');
  let lo=Infinity,hi=-Infinity;
  for(const v of values) {lo=Math.min(lo,v);hi=Math.max(hi,v);}
  const pad=(hi-lo||1)*0.05; return [lo-pad,hi+pad];
}
function scene(plot, method, index) {
  const finite=plot.series.filter(s=>s.x.some((x,i)=>Number.isFinite(x)&&Number.isFinite(s.y[i])));
  if(!finite.length) return {...plot,route:method,plotIndex:index,width:1120,height:650,limits:[0,1,0,1]};
  const xs=[],left=[],right=[];
  for(const s of finite) for(let i=0;i<s.x.length;i++) {
    if(Number.isFinite(s.x[i]) && Number.isFinite(s.y[i])) {
      xs.push(s.x[i]); (s.axis===1?right:left).push(s.y[i]);
    }
  }
  if(!left.length) throw Error('Missing left axis');
  return {...plot,route:method,plotIndex:index,width:1120,height:650,
    limits:[...range(xs),...range(left)],...(right.length?{rightLimits:range(right)}:{rightLimits:null})};
}
async function main() {
  const data=analyze(options);
  const item={path:source,embedded:process.argv[7]==='synthetic',data,applied:options,metadata:{test_conditions:'quoted "sample" 测试'}};
  const entries=[{item,name:'样品 A',color:'#27658b'}];
  if(route==='long_ce') entries.push({item,name:'样品 B',color:'#c46646'});
  const invoke=async (command,args)=>{
    if(command!=='workspace_analyze' || args.path!==source || args.route!==route || args.en!==false)
      throw Error('Unexpected UI analysis request');
    return new TextEncoder().encode(JSON.stringify(analyze(args.options)));
  };
  const payload=globalThis.Advanced.originBook(await globalThis.NativeBooks.build({entries,route,en:false,invoke,scene,classicLayout:layout==='classic'}));
  fs.writeFileSync(output,JSON.stringify(payload));
  process.stdout.write(JSON.stringify({route,samples:payload.samples.length,plots:payload.plots.length,
    audit:payload.samples.map(s=>s.audit.map(t=>t.title))})+'\n');
}
main().catch(e=>{console.error(e.stack||String(e));process.exitCode=1;});

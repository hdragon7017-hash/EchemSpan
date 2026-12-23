'use strict';
// Exercise the actual quick-export scene construction without using private inputs.
const fs=require('fs');
const {spawnSync}=require('child_process');
require('../prototype/ui/advanced.js');
require('../prototype/ui/publication.js');
const [exe,route,source,output,indexArg='0']=process.argv.slice(2);
if(!exe||!route||!source||!output)throw Error('EXE ROUTE SOURCE OUTPUT [PLOT_INDEX]');
const index=Number(indexArg);
const options=route==='cycle_profiles'?{cycles:[1,2,3]}:
  route.startsWith('full_')?{mass:10,formation:0}:{};
const p=spawnSync(exe,['--analyze',route,source,JSON.stringify(options)],
  {encoding:'utf8',maxBuffer:1024*1024*1024,windowsHide:true,timeout:180000});
if(p.error)throw p.error;
if(p.status!==0)throw Error(p.stderr);
const data=JSON.parse(p.stdout),plot=data.plots[index];
if(!plot)throw Error('Missing plot '+index);
const series=plot.series,hasRight=series.some(s=>s.axis===1);
function extent(key,axis){
  let lo=Infinity,hi=-Infinity;
  for(const s of series){
    if(axis!==undefined&&(s.axis||0)!==axis)continue;
    for(const v of s[key])if(Number.isFinite(v)){lo=Math.min(lo,v);hi=Math.max(hi,v);}
  }
  if(!Number.isFinite(lo))return [0,1];
  const pad=(hi-lo||Math.abs(hi)||1)*.05;
  return [lo-pad,hi+pad];
}
const y=extent('y',0),x=extent('x'),right=extent('y',1);
if(index===0&&route.startsWith('full_')){y[0]=Math.min(0,y[0]);right[0]=Math.min(0,right[0]);right[1]=Math.max(110,right[1]);}
const outside=series.filter(s=>s.label).length>=3;
const scene={...plot,route,plotIndex:index,adaptiveType:true,width:1120,height:650,
  box:[88,32,1120-(outside?230:hasRight?88:35),588],
  limits:plot.limits||[...x,...y],rightLimits:hasRight?right:null,outside,grid:plot.grid??true};
const configured=globalThis.Advanced.styleScene(scene,{});
if(route==='aurbach')configured.ce=data.metrics[0][1];
if(route.startsWith('full_')){
  const details=globalThis.Publication.fullDetails({data,applied:options},route,data.plots[0],{origin:true});
  configured.fullCell={name:'Sample A',condition:details.condition,markers:index===0?details.notes:[]};
}
const exported=globalThis.Advanced.originScene(configured,{sampleIndex:0,style:{}});
fs.writeFileSync(output,JSON.stringify(exported));

'use strict';
const $=id=>document.getElementById(id), canvas=$('graph');
const invoke=window.__TAURI__.core.invoke;
let data=null,polar=false,left=0,right=1,drag=null,queued=false,busy=false;
const num=v=>v.toLocaleString('en-US'), mv=c=>Math.abs(c.first-c.reverse)/2;
function series(){return polar?[data.cx,data.cy]:[data.x,data.y];}
function draw(){
  if(!data)return;
  const [x,y]=series();
  const n=render(canvas,x,y,left,right,polar);
  $('range').textContent=left.toFixed(3)+' – '+right.toFixed(3)+' h';
  $('draw').textContent='画布 '+num(n)+' 点  /  原始 '+num(x.length)+' 点';
  return n;
}
function schedule(){
  hideTip();
  if(!queued){queued=true;requestAnimationFrame(()=>{queued=false;draw();});}
}
function setView(start,span){
  const end=data.x.at(-1);
  span=Math.min(end,Math.max(span,end*1e-6));
  left=Math.max(0,Math.min(start,end-span)); right=left+span;
  schedule();
}
function zoom(factor,pos=.5){const span=right-left;setView(left+pos*span*(1-factor),span*factor);}
function reset(){setView(0,data.x.at(-1));}
function mode(flag){
  polar=flag;
  $('trace').classList.toggle('on',!flag);$('polar').classList.toggle('on',flag);
  $('save').textContent=flag?'导出极化 CSV':'导出电压 CSV';
  hideTip();reset();
}
function hideTip(){$('hair').hidden=$('tip').hidden=true;}
function frac(e){return Math.min(1,Math.max(0,(e.offsetX-66)/(canvas.clientWidth-86)));}
canvas.addEventListener('wheel',e=>{e.preventDefault();zoom(e.deltaY<0?.75:1/.75,frac(e));},{passive:false});
canvas.ondblclick=reset;
canvas.onpointerdown=e=>{if(!data)return;drag={x:e.clientX,left};canvas.setPointerCapture(e.pointerId);hideTip();};
canvas.onlostpointercapture=()=>{drag=null;};
canvas.onpointerleave=hideTip;
canvas.onpointermove=e=>{
  if(!data)return;
  if(drag){setView(drag.left+(drag.x-e.clientX)*(right-left)/(canvas.clientWidth-86),right-left);return;}
  const [x,y]=series(),v=left+frac(e)*(right-left);
  let i=Math.min(x.length-1,lower(x,v));
  if(i>0 && v-x[i-1]<x[i]-v)i--;
  if(i<0||x[i]<left||x[i]>right)return hideTip();
  const u=66+(x[i]-left)/(right-left)*(canvas.clientWidth-86);
  $('tip').textContent=(polar?'第 '+data.cycles[i].number+' 圈  ·  ':'')+x[i].toFixed(5)+' h  /  '+y[i].toFixed(4)+' mV';
  $('hair').style.left=u+'px';
  $('tip').style.left=Math.max(0,u+(u>canvas.clientWidth-270?-260:10))+'px';
  $('hair').hidden=$('tip').hidden=false;
};
new ResizeObserver(schedule).observe(canvas);
let page=0;
function table(n){
  const pages=Math.max(1,Math.ceil(data.cycles.length/50));
  page=Math.max(0,Math.min(n,pages-1));
  $('page').textContent=(page+1)+' / '+pages;
  $('prev').disabled=page===0;
  $('next').disabled=page===pages-1;
  $('rows').innerHTML=data.cycles.slice(page*50,page*50+50).map(c=>'<tr>'+[c.number,c.stage,c.time.toFixed(4),c.current??'—',c.first.toFixed(4),c.reverse.toFixed(4),mv(c).toFixed(4)].map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('');
  $('rows').closest('.scroll').scrollTop=0;
}
$('prev').onclick=()=>table(page-1);
$('next').onclick=()=>table(page+1);
function display(bytes){
  const offset=Number(new DataView(bytes).getBigUint64(0,true));
  const info=JSON.parse(new TextDecoder().decode(new Uint8Array(bytes,8,offset-8)));
  const {n,cycles}=info;
  data={...info,x:new Float64Array(bytes,offset,n),y:new Float64Array(bytes,offset+8*n,n),
    cx:Float64Array.from(cycles,c=>c.time),cy:Float64Array.from(cycles,mv)};
  $('empty').hidden=true;$('workspace').hidden=false;
  $('name').textContent=info.name;$('name').title=info.name;
  document.querySelector('.tag').textContent=info.name.toLowerCase().endsWith('.cex')?'CEX':'NDAX';
  $('stats').textContent=info.desktop?'工作台已分析数据':'解析与计算  '+info.ms.toFixed(1)+' ms';
  $('hours').innerHTML=data.x.at(-1).toFixed(2)+' <em>h</em>';
  $('points').textContent=num(n);$('count').textContent=num(cycles.length);
  const sorted=data.cy.slice().sort(),i=sorted.length>>1;
  const median=sorted.length%2?sorted[i]:(sorted[i-1]+sorted[i])/2;
  $('median').innerHTML=sorted.length?median.toFixed(3)+' <em>mV</em>':'—';
  $('skip').textContent='跳过 '+info.skipped+' 圈';
  table(0);
  $('polar').disabled=!cycles.length;
  mode(false);return draw();
}
function lock(flag){
  busy=flag;
  for(const id of ['pick','open','sample'])$(id).disabled=flag;
  $('save').disabled=flag||!data;
}
function status(msg,error=false){
  $('status').style.color=error?'#ab4319':'#42666b';
  $('status').textContent=msg;$('status').title=msg;
}
window.openSample=async(source='',probe=false)=>{
  if(busy)return;
  lock(true);status('正在读取 NDAX 并计算极化电压…');
  try{
    const start=performance.now();
    const bytes=await invoke('load',{source});
    const transfer=performance.now()-start;
    const plotted=display(bytes);
    const total=performance.now()-start;
    status('已载入完整数据  ·  极化电压为两段平台电压差绝对值的一半');
    return {plotted,transfer,total,compute:data.ms,points:data.n,cycles:data.cycles.length};
  }catch(e){
    if(probe)throw e;
    if(String(e)==='cancel')status('已取消');else status('读取失败  ·  '+e+(data?'  ·  仍显示上一份数据':''),true);
  }finally{lock(false);}
};
$('open').onclick=$('pick').onclick=()=>openSample();
$('sample').onclick=()=>openSample('sample');
$('save').onclick=async()=>{
  lock(true);
  try{status('已导出  ·  '+await invoke('export_csv',{cycles:polar}));}
  catch(e){if(String(e)==='cancel')status('已取消');else status('导出失败  ·  '+e,true);}
  finally{lock(false);}
};
$('trace').onclick=()=>mode(false);$('polar').onclick=()=>mode(true);
$('plus').onclick=()=>zoom(.5);$('minus').onclick=()=>zoom(2);$('reset').onclick=reset;
async function init(){
  const options=await invoke('ready');
  if(options.file==='--snapshot'){
    $('open').hidden=true;
    $('sample').hidden=true;
    const loadDesktop=window.openSample;
    window.openSample=(source,probe)=>source==='--snapshot'?loadDesktop(source,probe):undefined;
  }else $('sample').hidden=!options.sample;
  if(!options.probe){if(options.file)await openSample(options.file);return;}
  const result={startup:options.ms};
  try{
    await new Promise(r=>setTimeout(r,600));
    Object.assign(result,await openSample(options.file,true));
    const ctx=canvas.getContext('2d');
    result.size=[canvas.width,canvas.height];
    result.image=canvas.toDataURL();
    table(1);result.page2=$('rows').firstElementChild?.firstElementChild.textContent;table(0);
    result.frames=[];
    for(let i=0;i<12;i++){
      right=data.x.at(-1)*(1-i*.02);
      const start=performance.now();
      draw();ctx.getImageData(0,0,1,1);
      result.frames.push(performance.now()-start);
    }
    mode(true);draw();result.polarImage=canvas.toDataURL();
    mode(false);zoom(.002);result.zoom=draw();
    reset();draw();
    await new Promise(r=>setTimeout(r,900));
  }catch(e){result.error=String(e)+' '+e.stack;}
  await invoke('report',{data:JSON.stringify(result)});
}
init().catch(e=>status(String(e),true));

'use strict';
function lower(x,v) {
  let a=0,b=x.length;
  while(a<b){let m=(a+b)>>>1; if(x[m]<v)a=m+1;else b=m;}
  return a;
}
// Retain measured extrema in time order, including step transitions at bin edges.
function envelope(x,y,l,r,width) {
  const begin=Math.max(0,lower(x,l)-1), end=Math.min(x.length,lower(x,r)+2);
  const out=[], scale=width/(r-l);
  if(end-begin<=width*4){for(let i=begin;i<end;i++)out.push(i);return out;}
  for(let i=begin;i<end;){
    const col=Math.floor((x[i]-l)*scale);
    let a=i,b=i,j=i+1;
    while(j<end && Math.floor((x[j]-l)*scale)===col){
      if(y[j]<y[a])a=j;
      if(y[j]>y[b])b=j;
      j++;
    }
    out.push(i);
    if(a>b)[a,b]=[b,a];
    if(a>i && a<j-1)out.push(a);
    if(b>a && b<j-1)out.push(b);
    if(j>i+1)out.push(j-1);
    i=j;
  }
  return out;
}
function ticks(min,max,num) {
  const gap=(max-min)/num,p=10**Math.floor(Math.log10(gap));
  const step=[1,2,2.5,5,10].find(n=>n*p>=gap)*p, arr=[];
  for(let i=Math.ceil(min/step);i<=Math.floor(max/step);i++)arr.push(Number((i*step).toPrecision(9)));
  return arr;
}
function render(canvas,x,y,l,r,polar) {
  const W=canvas.clientWidth,H=canvas.clientHeight,d=devicePixelRatio||1;
  const L=66,R=W-20,T=27,B=H-38,w=R-L;
  if(w<1||B<=T)return 0;
  if(canvas.width!==Math.round(W*d)||canvas.height!==Math.round(H*d)){
    canvas.width=Math.round(W*d);canvas.height=Math.round(H*d);
  }
  const g=canvas.getContext('2d',{alpha:false});
  g.setTransform(d,0,0,d,0,0);
  g.fillStyle='#fff';g.fillRect(0,0,W,H);
  const ids=envelope(x,y,l,r,Math.ceil(w*d));
  let min=Infinity,max=-Infinity;
  for(const i of ids){if(y[i]<min)min=y[i];if(y[i]>max)max=y[i];}
  if(!ids.length){min=0;max=1;}
  const pad=(max-min||1)*.09;
  min-=pad;max+=pad;
  const X=v=>L+(v-l)/(r-l)*w,Y=v=>B-(v-min)/(max-min)*(B-T);
  g.font='12px Segoe UI, Microsoft YaHei';g.fillStyle='#516e80';
  g.fillText(polar?'极化电压 / mV':'电压 / mV',L,14);
  g.textAlign='right';g.fillText('时间 / h',R,H-3);
  g.lineWidth=1;g.beginPath();
  for(const val of ticks(min,max,Math.max(2,(B-T)/35))){
    const py=Y(val);g.fillText(val,L-10,py+4);g.moveTo(L,py);g.lineTo(R,py);
  }
  g.textAlign='center';
  for(const val of ticks(l,r,Math.max(2,w/86))){
    const px=X(val);g.fillText(val,px,B+17);g.moveTo(px,T);g.lineTo(px,B);
  }
  g.strokeStyle='#e2eaf0';g.stroke();
  g.strokeStyle='#aabdc8';g.beginPath();g.moveTo(L,T);g.lineTo(L,B);g.lineTo(R,B);g.stroke();
  g.save();g.beginPath();g.rect(L,T,w,B-T);g.clip();
  const color=polar?'#b36128':'#007c78';
  g.strokeStyle=color;g.fillStyle=color;g.lineWidth=polar?1.4:1.05;
  g.beginPath();
  for(const i of ids)g.lineTo(X(x[i]),Y(y[i]));
  g.stroke();
  if(ids.length<w/6)for(const i of ids){g.beginPath();g.arc(X(x[i]),Y(y[i]),2,0,Math.PI*2);g.fill();}
  g.restore();
  return ids.length;
}
if(typeof module!=='undefined')module.exports={lower,envelope,ticks};

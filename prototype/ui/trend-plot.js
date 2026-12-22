'use strict';
// Shared renderer for the dialog, the full-resolution SVG/PDF and the PNG.
(function(root){
  const colors=['#1766a4','#ba502e','#10755d','#8562ab','#b22e65','#327581','#725437','#456032'];
  function fmt(v,n=5){
    if(v==null||!Number.isFinite(v))return '—';
    return Math.abs(v)>=1e5||(v!==0&&Math.abs(v)<1e-4)?v.toExponential(n-1):String(+v.toPrecision(n));
  }
  function extent(values,log=false){
    let lo=Infinity,hi=-Infinity;
    for(let v of values){
      if(!Number.isFinite(v)||log&&v<=0)continue;
      if(log)v=Math.log10(v);
      lo=Math.min(lo,v);hi=Math.max(hi,v);
    }
    if(!Number.isFinite(lo)||!Number.isFinite(hi-lo))throw Error('Invalid plot range / 绘图范围无效');
    const pad=(hi-lo||Math.max(1,Math.abs(lo)*.25))*.1;
    return [lo-pad,hi+pad];
  }
  function ticks([lo,hi],n=6){
    const span=(hi-lo)/n,scale=10**Math.floor(Math.log10(span));
    const step=[1,1.5,2,2.5,3,4,5,6,8,10].find(x=>x*scale>=span)*scale;
    if(!(step>0&&Number.isFinite(step)))return [lo,hi];
    const first=Math.ceil(lo/step);
    const result=[];
    for(let i=0;i<24;i++){
      const v=(first+i)*step;
      if(v>hi)break;
      if(!result.length||v>result.at(-1))result.push(v);
    }
    return result.length?result:[lo,hi];
  }
  function scene(analysis,en){
    const settings=analysis.settings, numeric=settings.mode==='numeric', log=settings.log_y&&settings.metric==='density';
    const groups=new Map(),raw=new Map(),ys=[],xs=[];
    for(const entry of analysis.included){
      const key=entry.group.trim(),x=numeric?entry.numeric_x:null;
      if(!raw.has(key))raw.set(key,new Map());
      const map=raw.get(key);
      if(!map.has(x))map.set(x,[]);
      map.get(x).push(TrendData.value(entry.record,settings.metric));
    }
    let skipped=0;
    const points=analysis.summaries.map((s,i)=>{
      const x=numeric?s.x:i,values=raw.get(s.group)?.get(s.x)||[];
      let sd=s.sample_sd;
      if(log&&sd!=null&&s.mean-sd<=0){skipped++;sd=null;}
      ys.push(s.mean,...values);
      if(sd!=null)ys.push(s.mean-sd,s.mean+sd);
      xs.push(x);
      if(!groups.has(s.group))groups.set(s.group,{label:s.group,points:[],color:colors[groups.size%colors.length]});
      const group=groups.get(s.group),p={x,values,sd,mean:s.mean,name:s.group,color:numeric?group.color:colors[0]};
      group.points.push(p);
      return p;
    });
    let illConditioned=false;
    for(const fit of analysis.regressions){
      const group=groups.get(fit.group);
      if(!group)continue;
      const lo=group.points[0].x,hi=group.points.at(-1).x;
      if(Math.max(Math.abs(lo),Math.abs(hi))*1e-8>Math.abs(hi-lo))illConditioned=true;
      group.fit=fit;
      ys.push(lo*fit.slope+fit.intercept,hi*fit.slope+fit.intercept);
    }
    const t=TrendData.translate(en),xlabel=numeric?settings.x_label:t('样品 / 处理条件','Sample / treatment');
    const ylabel=TrendData.label(settings.metric,settings.semantic,en);
    const xlim=numeric?extent(xs):[-.5,points.length-.5],ylim=extent(ys,log);
    const width=numeric?1240:Math.max(1120,Math.min(7800,164+points.length*96));
    const height=Math.max(650,numeric?Math.min(3800,160+groups.size*38):0);
    return {trend:true,numeric,log,xlim,ylim,points,groups:[...groups.values()],width,height,skipped,illConditioned,
      xlabel,ylabel,en,heading:t('单样品','Individual'),mean:t('均值 ± 样本标准差','Mean ± sample SD')};
  }
  function paint(ctx,s){
    const {width:w,height:h,xlim,ylim,points,numeric,log,groups}=s;
    const left=123,right=w-(numeric?277:42),top=65,bottom=h-(numeric?92:174);
    const x=v=>left+(v-xlim[0])/(xlim[1]-xlim[0])*(right-left);
    const y=v=>bottom-(v-ylim[0])/(ylim[1]-ylim[0])*(bottom-top);
    const yValue=v=>y(log?Math.log10(v):v);
    const ink='#182536',muted='#465568',grid='#e1e6ed';
    function line(x0,y0,x1,y1,color,size=1){
      ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=size;
      ctx.moveTo(x0,y0);ctx.lineTo(x1,y1);ctx.stroke();
    }
    function dot(px,py,r,color){
      ctx.beginPath();ctx.arc(px,py,r,0,Math.PI*2);ctx.fillStyle=color;ctx.fill();
    }
    function text(value,px,py,align='center',color=ink,size=18,max,angle=0){
      ctx.save();ctx.translate(px,py);if(angle)ctx.rotate(angle);
      ctx.textAlign=align;ctx.textBaseline='middle';ctx.fillStyle=color;
      ctx.font=size+'px "Times New Roman", "Microsoft YaHei", serif';
      if(max)ctx.fillText(String(value),0,0,max);else ctx.fillText(String(value),0,0);
      ctx.restore();
    }
    ctx.fillStyle='#ffffff';ctx.fillRect(0,0,w,h);
    dot(left+5,26,4,'#778799');text(s.heading,left+18,26,'left',muted,17);
    line(left+163,17,left+163,35,colors[0],2);
    dot(left+163,26,5,colors[0]);text(s.mean,left+177,26,'left',muted,17);
    for(const v of ticks(ylim,7)){
      line(left,y(v),right,y(v),grid);
      line(left-7,y(v),left,y(v),ink,1.5);
      text(fmt(log?10**v:v),left-12,y(v),'right',ink,18,73);
    }
    if(numeric){
      const values=Array.from(new Set(points.map(p=>p.x))).sort((a,b)=>a-b);
      const distinct=values.length<=8&&values.every((v,i)=>!i||x(v)-x(values[i-1])>85);
      const marks=distinct?values:ticks(xlim,7);
      const digits=Math.max(5,Math.min(16,Math.ceil(Math.log10(Math.max(1,...xlim.map(Math.abs))/(xlim[1]-xlim[0])))+3));
      for(const v of marks){
        line(x(v),top,x(v),bottom,grid);line(x(v),bottom,x(v),bottom+7,ink,1.5);
        text(fmt(v,digits),x(v),bottom+24,'center',ink,18,(right-left)/Math.max(2,marks.length));
      }
    }else{
      const stride=Math.max(1,Math.ceil(points.length*43/(right-left)));
      points.forEach((p,i)=>{
        if(i%stride)return;
        line(x(i),bottom,x(i),bottom+6,ink,1.5);
        text(p.name,x(i)+4,bottom+19,'right',ink,18,164,-Math.PI/5);
      });
    }
    line(left,top,left,bottom,ink,2);line(left,bottom,right,bottom,ink,2);
    text(s.xlabel,(left+right)/2,h-29,'center',ink,23,right-left);
    text(s.ylabel,29,(top+bottom)/2,'center',ink,23,bottom-top,-Math.PI/2);
    ctx.save();ctx.beginPath();ctx.rect(left,top,right-left,bottom-top);ctx.clip();
    if(numeric)for(const g of groups){
      const p=g.points;
      for(let i=1;i<p.length;i++)line(x(p[i-1].x),yValue(p[i-1].mean),x(p[i].x),yValue(p[i].mean),g.color,2.4);
      if(g.fit){
        // A straight-line fit in data space is curved on a logarithmic axis.
        const steps=log?160:1;
        let prev=null;
        ctx.setLineDash([8,5]);
        for(let i=0;i<=steps;i++){
          const v=p[0].x+(p.at(-1).x-p[0].x)*(i/steps),a=g.fit.slope*v+g.fit.intercept;
          if(!Number.isFinite(a)||log&&a<=0){prev=null;continue;}
          if(prev)line(prev[0],prev[1],x(v),yValue(a),g.color,1.8);
          prev=[x(v),yValue(a)];
        }
        ctx.setLineDash([]);
      }
    }
    for(const p of points){
      const px=x(p.x);
      p.values.forEach((v,i)=>{
        const offset=!numeric&&p.values.length>1?-.08+.16*i/(p.values.length-1):0;
        dot(x(p.x+offset),yValue(v),4,'#8494a8');
      });
      if(p.sd!=null){
        const y0=yValue(p.mean-p.sd),y1=yValue(p.mean+p.sd);
        line(px,y0,px,y1,p.color,2);line(px-7,y0,px+7,y0,p.color,2);line(px-7,y1,px+7,y1,p.color,2);
      }
      dot(px,yValue(p.mean),6.3,'#ffffff');dot(px,yValue(p.mean),5.1,p.color);
    }
    ctx.restore();
    if(numeric){
      const visible=Math.floor((h-118)/38);
      groups.slice(0,visible).forEach((g,i)=>{
        const v=top+10+38*i;
        line(right+23,v,right+53,v,g.color,2);dot(right+38,v,4.6,g.color);
        text(g.label,right+65,v,'left',ink,18,185);
        if(g.fit){
          ctx.setLineDash([5,4]);line(right+23,v+16,right+53,v+16,g.color,1.5);ctx.setLineDash([]);
          text('R² = '+fmt(g.fit.r_squared,4),right+65,v+16,'left',muted,14,190);
        }
      });
      if(groups.length>visible)text('+'+(groups.length-visible),right+55,h-36,'left',muted);
    }
  }
  function render(canvas,s,scale=1){
    canvas.width=Math.round(s.width*scale);canvas.height=Math.round(s.height*scale);
    const ctx=canvas.getContext('2d');
    ctx.setTransform(scale,0,0,scale,0,0);paint(ctx,s);
  }
  root.TrendPlot={scene,paint,render,fmt};
})(typeof window==='undefined'?globalThis:window);

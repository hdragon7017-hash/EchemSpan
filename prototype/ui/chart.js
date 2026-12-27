/* Canvas renderer for scientific scenes. Data remain in their original order. */
(function (root) {
  'use strict';
  function order(x) {
    let up=true,down=true;
    for(let i=0;i<x.length;i++){
      if(!Number.isFinite(x[i]))return 0;
      if(i){if(x[i]<x[i-1])up=false;if(x[i]>x[i-1])down=false;}
    }
    return up?1:down?-1:0;
  }
  function lower(x,v,d) {
    let a=0,b=x.length;
    while(a<b){const m=(a+b)>>>1;if(d*x[m]<v)a=m+1;else b=m;}
    return a;
  }
  function visible(x,d,left,right) {
    const a=d===1?left:-right,b=d===1?right:-left;
    return [Math.max(0,lower(x,a,d)-1),Math.min(x.length,lower(x,b,d)+1)];
  }
  function lineIndices(x,y,d,left,right,pixels) {
    if(!d)return Array.from({length:Math.min(x.length,y.length)},(_,i)=>i);
    const [start,end0]=visible(x,d,left,right),end=Math.min(end0,y.length);
    if(end-start<=pixels*4)return Array.from({length:end-start},(_,i)=>i+start);
    const result=[];
    for(let i=start;i<end;){
      if(!Number.isFinite(y[i])){result.push(i++);continue;}
      const column=Math.floor((x[i]-left)*pixels/(right-left));
      let j=i+1,min=i,max=i;
      while(j<end&&Number.isFinite(y[j])&&Math.floor((x[j]-left)*pixels/(right-left))===column){
        if(y[j]<y[min])min=j;if(y[j]>y[max])max=j;j++;
      }
      for(const k of [...new Set([i,min,max,j-1])].sort((a,b)=>a-b))result.push(k);
      i=j;
    }
    return result;
  }
  function legendLayout(scene, limits=scene.limits, right=scene.rightLimits) {
    const entries=(scene.series||[]).filter(s=>s.label),[L,T,R,B]=scene.box;
    if(!entries.length)return null;
    const font=Math.max(5*96/72,(scene.textSize||12)-1.5*96/72),row=(scene.textSize||12)+4;
    // Keep the experiment conditions visible under a wide, wrapped sample key.
    const noteHeight=Math.max(0,...(scene.notes||[]).filter(n=>n.relative).map(n=>
      n.y*(B-T)+n.text.split('\n').length*Math.max(15,row)+4));
    const floor=B-noteHeight;
    let layout=null;
    for(let cols=1;cols<=entries.length;cols++){
      // Wrap by Unicode code points with a conservative glyph-width allowance.
      // Keep every character, including spaces, so labels can be reconstructed.
      const capacity=Math.floor(((R-L-20)/cols-42)/(font*1.1));
      if(capacity<1)break;
      const columns=Array.from({length:cols},()=>[]),heights=Array(cols).fill(0);let col=0,ok=true;
      for(const s of entries){
        const chars=Array.from(s.label),lines=[];
        for(let i=0;i<chars.length;i+=capacity)lines.push(chars.slice(i,i+capacity).join(''));
        const h=lines.length*row;
        if(heights[col]+h>floor-T-20)col++;
        if(col>=cols||h>floor-T-20){ok=false;break;}
        columns[col].push({series:s,lines,offset:heights[col]});heights[col]+=h;
      }
      if(!ok)continue;
      const widths=columns.map(column=>Math.max(70,...column.flatMap(e=>e.lines.map(line=>Array.from(line).length*font*1.1+42))));
      const width=widths.reduce((a,b)=>a+b,0)+8,height=Math.max(...heights)+8;
      if(width<=R-L-12&&height<=floor-T-12){layout={entries,columns,widths,width,height,font,row};break;}
    }
    if(!layout)throw Error('Legend does not fit; enlarge the figure, reduce font size, or hide the legend / 图例无法完整显示，请增大图片、减小字号或关闭图例');
    const candidates=[[R-layout.width-6,T+6],[L+6,T+6],[R-layout.width-6,floor-layout.height-6],[L+6,floor-layout.height-6]];
    const scores=candidates.map(()=>0),pw=R-L,ph=B-T;
    for(const s of scene.series||[]){
      const n=Math.min(s.x.length,s.y.length),step=Math.max(1,Math.ceil(n/1000)),range=s.axis&&right?right:limits.slice(2,4);
      for(let i=0;i<n;i+=step){const x=L+(s.x[i]-limits[0])*pw/(limits[1]-limits[0]),y=B-(s.y[i]-range[0])*ph/(range[1]-range[0]);
        if(!Number.isFinite(x)||!Number.isFinite(y)||x<L||x>R||y<T||y>B)continue;
        candidates.forEach(([a,b],j)=>{if(x>=a&&x<=a+layout.width&&y>=b&&y<=b+layout.height)scores[j]++;});
      }
    }
    const best=scores.indexOf(Math.min(...scores));[layout.x,layout.y]=candidates[best];return layout;
  }
  function mount(canvas, scene, onReadout = () => {}) {
    // Keep dense overlays on one raster backend across repeated PNG reads.
    const ctx = canvas.getContext('2d', (scene.series?.length||0)>256 ? {willReadFrequently:true} : undefined);
    const initial = scene.limits.slice(), initialRight = scene.rightLimits?.slice();
    let lim = initial.slice(), right = initialRight?.slice(), drag = null, selection = null, destroyed = false;
    const width = scene.width, height = scene.height;
    const [L,T,R,B] = scene.box, pw = R-L, ph = B-T;
    const handlers = [], directions = new Map((scene.series||[]).map(s=>[s,order(s.x)]));
    const on = (name, fn, opts) => { canvas.addEventListener(name, fn, opts); handlers.push([name, fn, opts]); };
    // The paper preview is letterboxed by object-fit:contain. Its axes must
    // retain the same aspect ratio and cursor coordinates as the saved file.
    function contentRect(){
      const r=canvas.getBoundingClientRect();
      if(!scene.paperInches||!r.width||!r.height)return r;
      const ratio=Math.min(r.width/width,r.height/height),w=width*ratio,h=height*ratio;
      return {width:w,height:h,left:r.left+(r.width-w)/2,top:r.top+(r.height-h)/2};
    }
    const xy = (event) => {
      const r = contentRect();
      return [(event.clientX-r.left)*width/r.width, (event.clientY-r.top)*height/r.height];
    };
    const mapX = x => L+(x-lim[0])*pw/(lim[1]-lim[0]);
    const mapY = (y, axis=0) => { const useRight=axis && right, lo=useRight?right[0]:lim[2], hi=useRight?right[1]:lim[3]; return B-(y-lo)*ph/(hi-lo); };
    function ticks(a,b,original,unchanged) {
      if (unchanged && original) return original;
      const step0=(b-a)/5, power=10**Math.floor(Math.log10(step0));
      const step=([1,2,2.5,5,10].find(v=>v*power>=step0)||10)*power, result=[];
      for (let i=Math.ceil(a/step);i<=Math.floor(b/step) && result.length<50;i++) {
        const v=i*step; result.push([v,Number(v.toPrecision(6)).toString()]);
      }
      return result;
    }
    function draw() {
      if (destroyed) return;
      const rect=scene.exportScale?{width,height}:contentRect(), d=scene.exportScale||root.devicePixelRatio||1;
      if (!rect.width || !rect.height) return;
      canvas.width=Math.round(rect.width*d); canvas.height=Math.round(rect.height*d);
      ctx.setTransform(canvas.width/width,0,0,canvas.height/height,0,0);
      ctx.fillStyle='#fff'; ctx.fillRect(0,0,width,height);
      // Keep labels readable when the native analysis panel narrows.
      // Classic snapshots retain the original scene typography.
      const fontSize=scene.textSize||(scene.adaptiveType?Math.max(12,Math.min(19,12*width/rect.width)):12);
      const paper=scene.publication,ink=paper?'#101010':'#273438';
      ctx.font=(paper?'bold ':'')+fontSize+(scene.serif?'px "Times New Roman",serif':'px sans-serif'); ctx.strokeStyle='#202a2d'; ctx.fillStyle='#202a2d'; ctx.lineWidth=1;
      const xt=ticks(lim[0],lim[1],scene.xticks,lim[0]===initial[0]&&lim[1]===initial[1]);
      const yt=ticks(lim[2],lim[3],scene.yticks,lim[2]===initial[2]&&lim[3]===initial[3]);
      ctx.save();ctx.beginPath();ctx.rect(L,T,pw,ph);ctx.clip();
      for(const [a,b,color] of scene.bands||[]) {ctx.fillStyle=color;ctx.fillRect(mapX(a),T,mapX(b)-mapX(a),ph);}
      if(scene.grid){ctx.strokeStyle='#e4e8e7';ctx.lineWidth=.7;ctx.beginPath();if(scene.gridAxis!=='y')for(const [v] of xt){const x=mapX(v);ctx.moveTo(x,T);ctx.lineTo(x,B);}for(const [v] of yt){const y=mapY(v);ctx.moveTo(L,y);ctx.lineTo(R,y);}ctx.stroke();}
      for(const s of scene.series||[]) {
        ctx.strokeStyle=s.color||'#246b68';ctx.fillStyle=s.color||'#246b68';ctx.lineWidth=s.width>0?s.width:1;ctx.setLineDash(s.dash||[]);ctx.beginPath();
        let active=false;
        const ids=scene.vector||s.width===0?null:(s.marker && s.marker!=='none')?Array.from({length:Math.min(s.x.length,s.y.length)},(_,i)=>i):lineIndices(s.x,s.y,directions.get(s),lim[0],lim[1],Math.max(1,Math.round(pw*canvas.width/width)));
        const count=ids?ids.length:Math.min(s.x.length,s.y.length);
        for(let j=0;s.width!==0&&j<count;j++){
          const i=ids?ids[j]:j;
          const x=s.x[i],y=s.y[i];if(!Number.isFinite(x)||!Number.isFinite(y)){active=false;continue;}
          const px=mapX(x),py=mapY(y,s.axis);
          if(active)ctx.lineTo(px,py);else ctx.moveTo(px,py);active=true;
        }
        if(s.width!==0)ctx.stroke();ctx.setLineDash([]);
        if(s.marker && s.marker!=='none') for(let i=0;i<Math.min(s.x.length,s.y.length);i++){
          const x=s.x[i],y=s.y[i];if(!Number.isFinite(x)||!Number.isFinite(y))continue;
          const px=mapX(x),py=mapY(y,s.axis),r=s.radius||3;if(px<L-r||px>R+r||py<T-r||py>B+r)continue;
          ctx.beginPath();if(s.marker==='x'){ctx.moveTo(px-r,py-r);ctx.lineTo(px+r,py+r);ctx.moveTo(px-r,py+r);ctx.lineTo(px+r,py-r);ctx.stroke();}
          else {ctx.arc(px,py,r,0,2*Math.PI);if(s.marker==='hollow')ctx.stroke();else ctx.fill();}
        }
      }
      if(selection?.start != null && selection.end != null){ctx.fillStyle='rgba(36,107,104,0.22)';ctx.fillRect(Math.min(selection.start,selection.end),T,Math.abs(selection.end-selection.start),ph);}
      ctx.restore();ctx.strokeStyle=ink;ctx.fillStyle=ink;ctx.lineWidth=paper?3:1;if(scene.openSpines){ctx.beginPath();ctx.moveTo(L,T);ctx.lineTo(L,B);ctx.lineTo(R,B);ctx.stroke();}else ctx.strokeRect(L,T,pw,ph);
      const cycling=scene.route==='full_cycling'&&scene.plotIndex===0;
      const tick=paper&&!cycling?-8:5;
      const rt=right?ticks(right[0],right[1],scene.rightTicks,right[0]===initialRight[0]&&right[1]===initialRight[1]):[];
      if(paper){
        const minor=(ts,map,vertical,secondary=false)=>{
          ctx.beginPath();
          for(let i=1;i<ts.length;i++){
            const p=map((ts[i-1][0]+ts[i][0])/2);
            if(secondary){ctx.moveTo(R,p);ctx.lineTo(R+4,p);}
            else if(vertical){ctx.moveTo(L,p);ctx.lineTo(L+(cycling?-4:4),p);}
            else{ctx.moveTo(p,B);ctx.lineTo(p,B+(cycling?4:-4));}
          }
          ctx.stroke();
        };
        minor(xt,mapX,false);minor(yt,mapY,true);
        if(cycling&&right)minor(rt,v=>mapY(v,1),true,true);
      }
      ctx.textAlign='center';ctx.textBaseline='top';
      for(const [v,label] of xt){const x=mapX(v);if(x<L-.1||x>R+.1)continue;ctx.beginPath();ctx.moveTo(x,B);ctx.lineTo(x,B+tick);ctx.stroke();ctx.fillText(String(label),x,B+7);}
      ctx.textAlign='right';ctx.textBaseline='middle';
      for(const [v,label] of yt){const y=mapY(v);if(y<T-.1||y>B+.1)continue;ctx.beginPath();ctx.moveTo(L-tick,y);ctx.lineTo(L,y);ctx.stroke();ctx.fillText(String(label),L-8,y,scene.paperInches?Math.max(6,L-2*fontSize-12):scene.adaptiveType?L-36:undefined);}
      if(right){ctx.textAlign='left';for(const [v,label] of rt){const y=mapY(v,1);if(y<T-.1||y>B+.1)continue;ctx.beginPath();ctx.moveTo(R,y);ctx.lineTo(R+tick,y);ctx.stroke();ctx.fillText(String(label),R+8,y,scene.paperInches?Math.max(6,width-R-2*fontSize-12):scene.adaptiveType?48:undefined);}}
      ctx.save();
      if(paper)ctx.font='bold '+(1.4*fontSize)+(scene.serif?'px "Times New Roman",serif':'px sans-serif');
      ctx.textAlign='center';ctx.textBaseline='bottom';ctx.fillText(scene.xlabel||'',(L+R)/2,height-2,paper||scene.paperInches?pw:undefined);
      ctx.save();ctx.translate(scene.paperInches?Math.ceil(fontSize*(paper?1.7:1.25)):paper?39:scene.adaptiveType?23:14,(T+B)/2);ctx.rotate(-Math.PI/2);ctx.fillText(scene.ylabel||'',0,0,paper||scene.paperInches?ph:undefined);ctx.restore();
      if(scene.rightLabel){ctx.save();ctx.translate(scene.paperInches?width-Math.ceil(fontSize*(paper?1.7:1.25)):R+(paper?66:63),(T+B)/2);ctx.rotate(Math.PI/2);ctx.fillText(scene.rightLabel,0,0,paper||scene.paperInches?ph:undefined);ctx.restore();}
      ctx.restore();
      ctx.save();
      ctx.beginPath();ctx.rect(L,T,pw,ph);ctx.clip();
      for(const note of scene.notes||[]){
        const x=note.relative?L+note.x*pw:mapX(note.x);
        const anchor=note.relative?B-note.y*ph:mapY(note.y,note.axis);
        if(x<L||x>R||anchor<T||anchor>B)continue;
        const y=note.relative?anchor:anchor-T<fontSize+9?Math.min(B-2,anchor+fontSize+8):anchor-7;
        ctx.textAlign=note.align;ctx.textBaseline="bottom";ctx.fillStyle="#344858";
        const lines=note.text.split("\n");
        const step=Math.max(15,fontSize+4);
        const maxWidth=note.align==='right'?x-L:note.align==='left'?R-x:2*Math.min(x-L,R-x);
        lines.forEach((line,i)=>ctx.fillText(line,x,y-(lines.length-1-i)*step,maxWidth));
      }
      ctx.restore();
      if(scene.figureTitle){
        ctx.save();ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillStyle='#202a2d';
        ctx.font='bold '+(fontSize+2)+(scene.serif?'px "Times New Roman",serif':'px sans-serif');
        ctx.fillText(scene.figureTitle,(L+R)/2,T/2,pw);ctx.restore();
      }
      if(scene.hideLegend)return;
      if(scene.classicLegend){
        const layout=legendLayout({...scene,textSize:fontSize},lim,right);if(!layout)return;
        const {columns,row,font:legendFont,width:boxWidth,height:boxHeight,x,y,widths}=layout;
        ctx.save();ctx.fillStyle='#fff';ctx.fillRect(x,y,boxWidth,boxHeight);ctx.strokeStyle='#777';ctx.lineWidth=.7;ctx.strokeRect(x,y,boxWidth,boxHeight);
        ctx.font=legendFont+(scene.serif?'px "Times New Roman",serif':'px sans-serif');ctx.textAlign='left';ctx.textBaseline='middle';
        columns.forEach((column,col)=>column.forEach(({series:s,lines,offset})=>{const cx=x+4+widths.slice(0,col).reduce((a,b)=>a+b,0),cy=y+4+offset+row*.5,color=s.color||'#246b68';ctx.strokeStyle=color;ctx.fillStyle=color;ctx.lineWidth=s.width>0?s.width:1;ctx.setLineDash(s.dash||[]);
          if(s.width!==0){ctx.beginPath();ctx.moveTo(cx+3,cy);ctx.lineTo(cx+23,cy);ctx.stroke();}ctx.setLineDash([]);
          if(s.marker&&s.marker!=='none'){const r=Math.min(s.radius||3,4),mx=cx+13;ctx.beginPath();if(s.marker==='x'){ctx.moveTo(mx-r,cy-r);ctx.lineTo(mx+r,cy+r);ctx.moveTo(mx-r,cy+r);ctx.lineTo(mx+r,cy-r);ctx.stroke();}else{ctx.arc(mx,cy,r,0,2*Math.PI);if(s.marker==='hollow')ctx.stroke();else ctx.fill();}}
          ctx.fillStyle='#202a2d';lines.forEach((line,i)=>ctx.fillText(line,cx+29,cy+i*row));
        }));ctx.restore();return;
      }
      let legendY=T+8;
      ctx.textAlign=scene.outside?'left':'right';ctx.textBaseline='top';
      for(const s of scene.series||[]){
        if(!s.label)continue;
        ctx.fillStyle=s.color||'#246b68';
        const at=scene.outside?R+(right?(paper?111:86):18):R-8;
        ctx.fillText(s.label,at,legendY,scene.outside?width-at-8:pw-16);
        legendY+=fontSize+6;
      }
    }
    function zoomAt(factor,px,py){
      if(!Number.isFinite(factor)||factor<=0)return;
      const fx=Math.max(0,Math.min(1,(px-L)/pw)),fy=Math.max(0,Math.min(1,(B-py)/ph));
      function scale(a,b,f){const p=a+(b-a)*f;return [p+(a-p)*factor,p+(b-p)*factor];}
      const x=scale(lim[0],lim[1],fx),y=scale(lim[2],lim[3],fy);
      const newRight=right?scale(right[0],right[1],fy):null;
      if(x[0]===x[1]||y[0]===y[1]||![...x,...y,...(newRight||[])].every(Number.isFinite)||
         (newRight&&newRight[0]===newRight[1])||![x[1]-x[0],y[1]-y[0],...(newRight?[newRight[1]-newRight[0]]:[])].every(Number.isFinite))return;
      lim=[...x,...y];if(right)right=newRight;draw();
    }
    // Keep the full source series. Only replace the ranges and tick labels
    // of axes that have moved since the plot was mounted.
    function snapshot(){
      const view={...scene,limits:lim.slice()};
      if(lim[0]!==initial[0]||lim[1]!==initial[1])view.xticks=ticks(lim[0],lim[1]);
      if(lim[2]!==initial[2]||lim[3]!==initial[3])view.yticks=ticks(lim[2],lim[3]);
      if(right){
        view.rightLimits=right.slice();
        if(right[0]!==initialRight[0]||right[1]!==initialRight[1])view.rightTicks=ticks(right[0],right[1]);
      }
      return view;
    }
    function reset(){lim=initial.slice();right=initialRight?.slice();draw();}
    function finishSelection(reason) {
      if(!selection)return;
      const current=selection;selection=null;draw();
      if(reason==='complete'){
        const toValue=x=>lim[0]+(x-L)/pw*(lim[1]-lim[0]);
        const [low,high]=[toValue(current.start),toValue(current.end)].sort((a,b)=>a-b);
        const s=scene.series?.[0], values=new Set();
        if(s)for(let i=0;i<Math.min(s.x.length,s.y.length);i++)if(Number.isFinite(s.x[i])&&Number.isFinite(s.y[i])&&s.x[i]>=low&&s.x[i]<=high){values.add(s.x[i]);if(values.size===3)break;}
        if(values.size>=3){current.callback(low,high);return;}
        current.callback(null,null,'invalid');return;
      }
      if(reason==='cancel')current.callback(null,null);
    }
    function selectRange(callback){
      if(selection)finishSelection('silent');
      drag=null;
      if(typeof callback==='function'){selection={callback,start:null,end:null};if(canvas.tabIndex<0)canvas.tabIndex=0;canvas.focus?.();}
    }
    on('keydown',e=>{if(selection&&e.key==='Escape'){e.preventDefault?.();finishSelection('cancel');}});
    on('wheel', e=>{e.preventDefault();if(selection)return;const [x,y]=xy(e);zoomAt(e.deltaY<0?.8:1.25,x,y);},{passive:false});
    on('dblclick',()=>{if(!selection)reset();});
    on('pointerdown',e=>{const [x,y]=xy(e);if(x<L||x>R||y<T||y>B)return;if(selection){selection.start=x;selection.end=x;if(e.isTrusted!==false)canvas.setPointerCapture?.(e.pointerId);draw();return;}drag={x,y,lim:lim.slice(),right:right?.slice()};canvas.setPointerCapture?.(e.pointerId);});
    on('pointerup',e=>{if(selection?.start!=null){selection.end=Math.max(L,Math.min(R,xy(e)[0]));finishSelection('complete');}drag=null;});on('pointercancel',()=>{if(selection)finishSelection('cancel');drag=null;});
    on('pointermove',e=>{const [x,y]=xy(e);if(selection){if(selection.start!=null){selection.end=Math.max(L,Math.min(R,x));draw();}return;}if(drag){const dx=(x-drag.x)/pw*(drag.lim[1]-drag.lim[0]),dy=(y-drag.y)/ph*(drag.lim[3]-drag.lim[2]);lim=[drag.lim[0]-dx,drag.lim[1]-dx,drag.lim[2]+dy,drag.lim[3]+dy];if(right){const d=(y-drag.y)/ph*(drag.right[1]-drag.right[0]);right=[drag.right[0]+d,drag.right[1]+d];}draw();return;}
      let best=null,dist=Infinity;for(const s of scene.series||[]){
        const direction=directions.get(s),n=Math.min(s.x.length,s.y.length);
        let left=0,right=n-1;
        if(direction){const target=lim[0]+(x-L)/pw*(lim[1]-lim[0]);right=Math.min(n,lower(s.x,direction*target,direction));left=right-1;}
        while(left>=0||right<n){
          let i;if(!direction){i=left++;if(i>=n)break;}else if(left<0)i=right++;else if(right>=n)i=left--;else if(Math.abs(mapX(s.x[left])-x)<=Math.abs(mapX(s.x[right])-x))i=left--;else i=right++;
          const vx=s.x[i],vy=s.y[i],px=mapX(vx);
          if(direction && (px-x)**2>dist)break;
          if(!Number.isFinite(vx)||!Number.isFinite(vy))continue;
          const py=mapY(vy,s.axis);if(px<L||px>R||py<T||py>B)continue;
          const d=(px-x)**2+(py-y)**2;if(d<dist){dist=d;best=[s.label,vx,vy];}
        }
      }onReadout(best?`${best[0]||''}  ${best[1]} , ${best[2]}`:'');});
    on('pointerleave',()=>{if(!drag)onReadout('');});
    const observer=scene.vector||typeof ResizeObserver==='undefined'?null:new ResizeObserver(draw);
    try{draw();observer?.observe(canvas);}catch(e){
      destroyed=true;observer?.disconnect();
      for(const [n,f,o] of handlers)canvas.removeEventListener(n,f,o);
      throw e;
    }
    return {reset,snapshot,selectRange,zoom(factor){zoomAt(factor,(L+R)/2,(T+B)/2);},destroy(){if(selection){selection=null;draw();}destroyed=true;observer?.disconnect();for(const [n,f,o] of handlers)canvas.removeEventListener(n,f,o);}};
  }
  root.EchemChart={mount,legendLayout};
  if(typeof module!=='undefined')module.exports={...root.EchemChart,order,visible,lineIndices};
})(typeof window==='undefined'?globalThis:window);


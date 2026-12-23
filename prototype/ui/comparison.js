(function(root){
  'use strict';
  const palette=['#246b9e','#c55236','#25876e','#8b5aa4','#b78225','#457e91','#ab526f','#67793a'];
  // The native workspace computes onset; use its result and the classic cutoff rules.
  function range(points,onset,best=false){
    const valid=points.filter(p=>Number.isFinite(p[0])&&Number.isFinite(p[1]));
    if(!valid.length)return {cutoff:null,onset:null,reason:'empty'};
    const last=valid[valid.length-1][0];let rapid=null;
    for(let j=0;j<valid.length&&!rapid;j++)if(valid[j][1]===0){
      for(let k=j-1;k>=Math.max(0,j-3);k--)if(valid[j][0]-valid[k][0]<=3&&valid[k][1]>=50){rapid=[valid[k][0],valid[j][0]];break;}
    }
    if(rapid&&(onset==null||rapid[1]<onset)){
      onset=(valid.find(([n,y])=>n>rapid[0]&&n<=rapid[1]&&y<50)||[rapid[1]])[0];
      if(!best)return {cutoff:rapid[1],onset,reason:'zero'};
    }
    if(best&&onset!=null)return {cutoff:onset,onset,reason:'best'};
    if(onset==null)return {cutoff:last,onset:null,reason:'no-onset'};
    if(rapid&&rapid[1]-onset>=0&&rapid[1]-onset<=3)return {cutoff:rapid[1],onset,reason:'zero'};
    const after=valid.filter(([n])=>n>=onset);
    for(let i=0;i<after.length;i++)if(after[i][1]<=50&&after.slice(i+1,i+5).filter(([n,y])=>n<=after[i][0]+6&&y<=55).length>=2)return {cutoff:after[i][0],onset,reason:'gradual'};
    return {cutoff:last,onset,reason:after.some(([,y])=>y<=50)?'review':'decline'};
  }
  function onsetOf(item){
    const metrics=item?.data?.metrics;
    if(!Array.isArray(metrics)||!Array.isArray(metrics[3]))return undefined;
    const value=metrics[3][1];return value==null||value===0?null:Number.isFinite(value)&&value>0?value:undefined;
  }
  // entries: [{plot,name,color}], with already selected and labelled samples.
  function combine(entries,route,makeScene,index=0,mode='both'){
    if(!entries.length)throw Error('Select at least one sample / 请选择样品');
    const first=entries[0].plot;
    if(!first||!Array.isArray(first.series))throw Error('Select a plot / 请选择曲线图');
    const lines=[];
    entries=entries.map((e,i)=>({...e,originSampleIndex:e.originSampleIndex??i}));
    if(route==='long_ce') entries=entries.map((e,i)=>({...e,_i:i})).sort((a,b)=>{const x=a.onset,y=b.onset;return x==null?(y==null?a._i-b._i:-1):y==null?1:y-x||a._i-b._i;});
    for(const e of entries){
      const p=e.plot;
      if(!p||!Array.isArray(p.series)||p.xlabel!==first.xlabel||p.ylabel!==first.ylabel||(p.rightLabel||'')!==(first.rightLabel||''))throw Error('Incompatible axes or units / 坐标轴或单位不一致');
      let firstVisible=true;
      p.series.forEach((s,i)=>{
        if(route==='tafel'&&(i===3||(mode==='raw'&&i!==0)||(mode==='fit'&&i===0)))return;
        if(!Array.isArray(s.x)||!Array.isArray(s.y)||!s.x.some((x,j)=>Number.isFinite(x)&&Number.isFinite(s.y[j])))return;
        let x=s.x,y=s.y;
        if(route==='long_ce'&&e.cutoff!=null){x=[];y=[];for(let j=0;j<Math.min(s.x.length,s.y.length);j++)if(Number.isFinite(s.x[j])&&s.x[j]>=(e.first??-Infinity)&&s.x[j]<=e.cutoff){x.push(s.x[j]);y.push(s.y[j]);}}
        if(!x.length)throw Error('No data in selected range / 选段内没有可用数据');
        const profile=route==='cycle_profiles'&&index===0;
        const direction=profile?(s.label||p.series[i%2]?.label||(i%2?'Discharge':'Charge')):undefined;
        lines.push({...s,x,y,color:e.color,sampleName:e.name,originSampleIndex:e.originSampleIndex,...(profile?{direction,dash:i%2?[5,3]:[]} : {}),label:profile?(firstVisible?e.name:''):e.name+(p.series.length>1&&!(route==='tafel'&&mode==='raw')?' · '+(s.label||String(i+1)):'')});firstVisible=false;
      });
    }
    if(!lines.length)throw Error('No finite data / 没有有效数据');
    // Do not inherit per-sample bounds, ticks, shading, or precomputed axes.
    const plot={...first,series:lines};
    delete plot.limits;delete plot.rightLimits;delete plot.xticks;delete plot.yticks;delete plot.bands;
    return makeScene(plot,route,index);
  }
  function open({state,route,tab,en,invoke,scene,classicLayout=false}){
    const t=(a,b)=>en?b:a, el=(tag,text,cls)=>{const x=document.createElement(tag);if(text!=null)x.textContent=text;if(cls)x.className=cls;return x;};
    const d=el('dialog',null,'comparison'),head=el('header'),body=el('div',null,'cmp-body'),side=el('div',null,'cmp-side'),view=el('div',null,'cmp-view'),status=el('div','','cmp-status');
    const button=(text,fn)=>{const b=el('button',text);b.type='button';b.onclick=fn;return b;};
    head.append(el('h2',t('多样品叠图','Sample comparison')),button(t('关闭','Close'),()=>d.close()));
    const items=(state?.items||[]).map((item,i)=>({item,plot:item.data?.plots?.[tab],name:item.metadata?.sample_name||(item.path||('Sample '+(i+1))).split(/[\\/]/).pop(),color:palette[i%palette.length]}));
    let chart=null,base=null,style={},current=null,saving=false;
    const mode=el('select');for(const [v,a,b] of [['both','原始与拟合','Raw and fits'],['raw','原始数据','Raw'],['fit','拟合','Fits']]){const o=el('option',t(a,b));o.value=v;mode.append(o);}
    if(route==='tafel'){const l=el('label',t('曲线','Curves'));l.append(mode);side.append(l);mode.onchange=render;}
    const controls=[];
    let bookEntries=[];
    const reasons={zero:t('实测骤降至零','Rapid drop to zero'),best:t('最佳样品下降起点','Best sample onset'),
      'no-onset':t('未确认下降','No decline'),gradual:t('缓降至 50%','Gradual drop to 50%'),
      review:t('低值需复核','Review low values'),decline:t('下降仍在继续','Decline continues'),empty:t('无有效圈','No valid cycles')};
    const rangeMode=el('select'),best=el('select');
    if(route==='long_ce'&&tab===0){
      for(const [v,a,b] of [['full','完整范围','Full range'],['paper','论文建议选段','Suggested paper range']]){const o=el('option',t(a,b));o.value=v;rangeMode.append(o);}
      const l=el('label',t('显示范围','Display range'));l.append(rangeMode);side.append(l);
      best.append(new Option(t('无最佳样品','No best sample'),''));items.forEach((e,i)=>best.append(new Option(e.name,String(i))));
      const bl=el('label',t('最佳样品','Best sample'));bl.append(best);side.append(bl);rangeMode.onchange=best.onchange=render;
    }
    for(const entry of items){
      const row=el('div',null,'cmp-sample'),check=el('input'),name=el('input'),color=el('input');check.type='checkbox';check.checked=!!entry.plot&&!entry.item.error;check.disabled=!entry.plot||!!entry.item.error;name.value=entry.name;name.maxLength=96;name.setAttribute('aria-label',t('图例名称','Legend name'));color.type='color';color.value=entry.color;color.setAttribute('aria-label',t('颜色','Color'));row.append(check,name,color);side.append(row);let cutoff,note;
      let first;
      if(route==='long_ce'&&tab===0){
        first=el('input');first.type='number';first.min='1';first.step='1';first.placeholder=t('起始圈（默认 1）','First cycle (default 1)');first.setAttribute('aria-label',first.placeholder);side.append(first);first.onchange=render;
        cutoff=el('input');cutoff.type='number';cutoff.min='1';cutoff.step='1';cutoff.placeholder=t('末圈（自动）','Last cycle (auto)');cutoff.setAttribute('aria-label',t('显示末圈','Display last cycle'));side.append(cutoff);note=el('small','','cmp-note');side.append(note);cutoff.onchange=render;}
      controls.push({entry,check,name,color,first,cutoff,note});for(const x of [check,name,color])x.onchange=render;
    }
    const canvas=el('canvas');canvas.setAttribute('role','img');canvas.setAttribute('aria-label',t('叠图预览','Comparison preview'));view.append(canvas,status);
    const tools=el('div',null,'cmp-tools'), kind=el('select');
    for(const [v,label] of [['png','PNG'],['svg','SVG'],['vectorpdf',t('矢量 PDF','Vector PDF')],['origin','Origin'],['tiff','TIFF'],['pdf',t('位图 PDF','Bitmap PDF')],['csv','CSV']]){const o=el('option',label);o.value=v;kind.append(o);}
    if(tab===0&&(route.startsWith('symmetric_')||route.startsWith('full_')))kind.add(new Option(t('Origin · 叠图、单图与核验表','Origin · Overlay, plots and audit'),'book'));
    if(route==='long_ce'&&tab===0)kind.add(new Option(t('Origin · 选段、全程与核验表','Origin · Selected, full and audit'),'book'));
    tools.append(button(t('重置缩放','Reset zoom'),()=>chart?.reset()),button(t('编辑绘图','Edit plot'),()=>{if(base)root.Advanced.edit(base,style,t,s=>{style=s;render();});}),kind,button(t('导出','Export'),save));view.prepend(tools);body.append(side,view);d.append(head,body);document.body.append(d);
    function render(){
      chart?.destroy();chart=null;current=base=null;
      try{const selected=controls.filter(c=>c.check.checked).map(c=>{const itemIndex=items.indexOf(c.entry);let onset=onsetOf(c.entry.item),cutoff=null,first=1;
        if(route==='long_ce'&&tab===0){
          const s=c.entry.plot.series[0];let suggested=null;
          if(onset!==undefined){suggested=range(s.x.map((x,i)=>[x,s.y[i]]),onset,best.value===String(itemIndex));onset=suggested.onset;}
          if(rangeMode.value==='paper'){
            if(c.first.value!=='')first=c.first.valueAsNumber;
            if(!Number.isSafeInteger(first)||first<1)throw Error(t('起始圈必须为正整数','First cycle must be a positive integer'));
            if(c.cutoff.value!==''){const n=c.cutoff.valueAsNumber;if(!Number.isSafeInteger(n)||n<1)throw Error(t('末圈必须为正整数','Last cycle must be a positive integer'));cutoff=n;}
            else if(suggested)cutoff=suggested.cutoff;
            else throw Error(t('缺少下降起点信息，请手填末圈','Onset metadata unavailable; enter a last cycle'));
          }
          c.note.textContent=suggested?t('建议末圈 / 起点：','Suggested end / onset: ')+suggested.cutoff+' / '+(suggested.onset??'—')+' · '+(reasons[suggested.reason]||''):t('无起点信息','Onset unavailable');
        }
        return {item:c.entry.item,plot:c.entry.plot,name:c.name.value.trim()||c.entry.name,color:c.color.value,originSampleIndex:itemIndex,originExplicitColor:c.color.value.toLowerCase()!==c.entry.color.toLowerCase(),onset,cutoff,first,best:best.value===String(itemIndex),
          manual:c.cutoff?.value?c.cutoff.valueAsNumber:null,start:c.first?.value?c.first.valueAsNumber:1};});
        bookEntries=selected.map(e=>({...e,cutoff:e.manual,first:e.start}));base=combine(selected,route,scene,tab,mode.value);current=root.Advanced.styleScene(base,style);chart=root.EchemChart.mount(canvas,current,s=>{status.textContent=s||'';});status.textContent='';}
      catch(e){status.textContent=String(e.message||e);const ctx=canvas.getContext('2d');ctx?.clearRect(0,0,canvas.width,canvas.height);}
    }
    async function save(){
      if(!current||saving)return;
      saving=true;body.inert=true;status.textContent=t('正在导出…','Exporting…');
      try{let bytes,result;const k=kind.value,view=chart.snapshot();
        if(k==='book')result=await root.Advanced.publish(invoke,6,await root.NativeBooks.build({entries:bookEntries,route,en,invoke,scene,style,classicLayout}));
        else if(k==='origin')result=await root.Advanced.publish(invoke,3,view,{style,sampleOrder:bookEntries.map(e=>e.name),explicitIndexColors:Object.fromEntries(bookEntries.filter(e=>e.originExplicitColor).map(e=>[e.originSampleIndex,e.color]))});
        else {if(k==='svg')bytes=new TextEncoder().encode(root.EchemVector(view));
          else if(k==='vectorpdf')bytes=await root.exportVectorPdf(view,invoke);
          else if(k==='csv'){
            const cell=v=>typeof v==='number'&&Number.isFinite(v)?String(v):'"'+String(v??'').replace(/^[\s]*[=+@-]/,"'$&").replace(/"/g,'""')+'"';
            const rows=[['Series','Cycle','Direction','Axis',current.xlabel,current.ylabel,current.rightLabel||'']];for(const s of current.series)for(let i=0;i<Math.min(s.x.length,s.y.length);i++)rows.push([s.label||s.sampleName||'',s.cycle??'',s.direction||'',s.axis===1?'right':'left',s.x[i],s.axis===1?'':s.y[i],s.axis===1?s.y[i]:'']);bytes=new TextEncoder().encode('\ufeff'+rows.map(r=>r.map(cell).join(',')).join('\r\n')+'\r\n');
          }else{const off=el('canvas'),c=root.EchemChart.mount(off,{...view,exportScale:3});try{if(k==='png'){const blob=await new Promise(resolve=>off.toBlob(resolve));if(!blob)throw Error('Image too large');bytes=new Uint8Array(await blob.arrayBuffer());}else bytes=await root.publicationFile(k,off.getContext('2d').getImageData(0,0,off.width,off.height).data,off.width,off.height);}finally{c.destroy();}}
          result=await invoke('workspace_save',bytes);
        }status.textContent=result?t('已保存','Saved'):t('已取消','Cancelled');
      }catch(e){status.textContent=String(e.message||e);}finally{saving=false;body.inert=false;}
    }
    d.addEventListener('close',()=>{chart?.destroy();d.remove();},{once:true});d.showModal();render();return {dialog:d,render,get scene(){return chart?.snapshot()??current;}};
  }
  root.Comparison={open,combine,range,onsetOf};if(typeof module!=='undefined')module.exports=root.Comparison;
})(typeof window==='undefined'?globalThis:window);

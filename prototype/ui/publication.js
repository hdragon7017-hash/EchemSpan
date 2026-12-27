(function(root){
  'use strict';
  const layouts={tafel:['Tafel 拟合','Tafel fit'],aurbach:['Aurbach 电压–时间','Aurbach voltage–time'],long_ce:['半电池长循环','Half-cell cycling'],cycle_profiles:['逐圈充放电','Cycle profiles'],symmetric_cycle:['对称电池循环','Symmetric cycling'],symmetric_rate:['对称电池倍率','Symmetric rate'],full_cycling:['全电池循环','Full-cell cycling'],full_rate:['全电池倍率','Full-cell rate']};
  const defaults={width:6,height:4.5};
  function size(value,name){if(!Number.isFinite(value)||value<1||value>30)throw Error(name+' must be between 1 and 30 inches / 图片宽高须为 1–30 英寸');return value;}
  // Replace existing pHYs chunks with an explicit 600 dpi resolution.
  function pngDpi(bytes,dpi=600){
    if(!(bytes instanceof Uint8Array)||!Number.isFinite(dpi)||dpi<=0||dpi>100000)throw Error('Invalid PNG or resolution');
    const signature=[137,80,78,71,13,10,26,10];if(bytes.length<33||signature.some((v,i)=>bytes[i]!==v))throw Error('Invalid PNG');
    const v=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength),parts=[bytes.subarray(0,8)];let at=8,first=true,ended=false;
    const chunk=new Uint8Array(21),cv=new DataView(chunk.buffer);cv.setUint32(0,9);chunk.set([112,72,89,115],4);const ppm=Math.round(dpi/0.0254);cv.setUint32(8,ppm);cv.setUint32(12,ppm);chunk[16]=1;
    let crc=0xffffffff;for(let i=4;i<17;i++){crc^=chunk[i];for(let j=0;j<8;j++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);}cv.setUint32(17,(crc^0xffffffff)>>>0);
    while(at+12<=bytes.length){const n=v.getUint32(at),end=at+12+n;if(end>bytes.length)throw Error('Truncated PNG');const type=String.fromCharCode(...bytes.subarray(at+4,at+8));if(first&&(type!=='IHDR'||n!==13))throw Error('Invalid PNG header');
      if(type!=='pHYs')parts.push(bytes.subarray(at,end));if(first){parts.push(chunk);first=false;}at=end;if(type==='IEND'){ended=true;break;}}
    if(!ended||at!==bytes.length)throw Error('Invalid PNG end');const result=new Uint8Array(parts.reduce((sum,p)=>sum+p.length,0));let offset=0;for(const p of parts){result.set(p,offset);offset+=p.length;}return result;
  }
  function profileSeries(plot,cycle,rows){
    if(!Number.isSafeInteger(cycle)||cycle<1)throw Error('Invalid cycle / 圈号无效');
    const selected=plot.series.filter(s=>s.cycle===cycle);
    if(selected.length!==2)throw Error('Selected cycle has no paired curves / 所选圈缺少配对曲线');
    const matches=(Array.isArray(rows)?rows:[]).filter(r=>Array.isArray(r)&&(r[0]==='Formal'||r[0]==='正式')&&r[1]===cycle);
    const result=selected.map((s,i)=>({...s,label:s.label||(i===0?'Charge':'Discharge')}));
    // Ambiguous or absent rows cannot safely be attributed to this profile.
    if(matches.length!==1)return result;
    const row=matches[0];
    for(const [branch,col,color] of [[0,4,'#27658b'],[1,3,'#c46646']]){
      const s=selected[branch],end=s.x[s.x.length-1],value=row[col];
      if(Number.isFinite(end)&&end>0&&Number.isFinite(value))result.push({x:[.5*end,.75*end],y:[value/1000,value/1000],color,width:1.2,dash:[5,3],label:''});
    }
    if(Number.isFinite(row[6])&&Number.isFinite(row[7]))result.push({x:[row[7]],y:[row[6]/1000],color:'#c46646',width:0,marker:'circle',radius:4,label:''});
    return result;
  }
  function fullDetails(item,route,plot,{origin=false}={}){
    const data=item?.data||{},table=data.tables?.[0],rows=Array.isArray(table?.rows)?table.rows:[],headers=table?.headers||[];
    const currentIndex=headers.indexOf('Current (mA)'),values=[];
    if(currentIndex>=0)for(const row of rows){const n=row?.[currentIndex];if(Number.isFinite(n)&&n>0&&!values.includes(n))values.push(n);}
    const loading=item?.applied?.loading??item?.options?.loading??data.params?.loading;
    const lines=[];if(route==='full_cycling'&&values.length)lines.push('Current '+values.map(v=>Number(v.toPrecision(3))).join(', ')+' mA');
    if(Number.isFinite(loading)&&loading>0)lines.push('Cathode loading '+loading+' mg/cm²');
    const notes=[];
    if(route==='full_rate'){
      const table=data.tables?.[1],h=table?.headers||[],a=h.indexOf('First cycle'),b=h.indexOf('Last cycle'),c=h.indexOf('Current (mA)');
      if(a>=0&&b>=0&&c>=0)for(const row of table.rows||[]){const first=row[a],last=row[b],current=row[c];if(!Number.isFinite(first)||!Number.isFinite(last)||last<first||!Number.isFinite(current)||current<=0)continue;
        // A rate stage can include unfinished cycles beyond the last capacity.
        // Anchor Origin labels over the actual discharges without extending axes.
        let peak=-Infinity,start=Infinity,end=-Infinity;
        for(const s of plot.series||[])if(!s.axis)for(let i=0;i<Math.min(s.x.length,s.y.length);i++){
          const x=s.x[i],y=s.y[i];
          if(!Number.isFinite(x)||x<first||x>last||!Number.isFinite(y))continue;
          peak=Math.max(peak,y);start=Math.min(start,x);end=Math.max(end,x);
        }
        if(Number.isFinite(peak))notes.push({x:origin?(start+end)/2:(first+last)/2,y:peak,text:String(Number(current.toPrecision(3))),align:'center'});
      }
      if(notes.length)lines.unshift('Current (mA)');else if(values.length)lines.unshift('Current '+values.map(v=>Number(v.toPrecision(3))).join(', ')+' mA');
    }
    return {condition:lines.join('\n'),notes};
  }
  function build(plot,route,index,makeScene,options={}){
    if(!Object.hasOwn(layouts,route))throw Error('Unknown layout / 未知布局');
    if(!plot||!Array.isArray(plot.series)||typeof makeScene!=='function')throw Error('No plot available / 当前没有图形');
    const width=size(options.width??defaults.width,'Width'),height=size(options.height??defaults.height,'Height');
    let series=plot.series.map(s=>{
      if(!Array.isArray(s.x)||!Array.isArray(s.y)||s.x.length!==s.y.length)throw Error('Invalid series lengths / 曲线长度不一致');
      return {...s};
    });
    if(route==='cycle_profiles'&&index===0&&options.cycle!=null)series=profileSeries(plot,options.cycle,options.profileRows);
    if(route==='tafel'&&!options.prepared){const mode=options.tafelMode??'both';if(!['both','raw','fit'].includes(mode))throw Error('Invalid curve selection');if(mode==='raw')series=series.slice(0,1);if(mode==='fit')series=series.slice(1);}
    if(!series.some(s=>s.x.some((x,i)=>Number.isFinite(x)&&Number.isFinite(s.y[i]))))throw Error('No finite data / 没有有效数据');
    const clean={...plot,series};
    // Symmetric cycling must open at full duration, irrespective of stored zoom.
    if(route==='symmetric_cycle'||route==='symmetric_rate'){delete clean.limits;delete clean.xticks;}
    if(route==='tafel')delete clean.bands;
    const base=makeScene(clean,route,index);
    const w=Math.round(width*96),h=Math.round(height*96),right=!!base.rightLimits;
    const result={...base,paperInches:[width,height],width:w,height:h,box:[w*.15,h*.08,w*(right?.84:.96),h*.83],adaptiveType:false,serif:true,textSize:12,grid:route==='tafel'||route==='aurbach',outside:false};
    if(!Array.isArray(result.limits)||result.limits.length!==4||!result.limits.every(Number.isFinite)||result.limits[1]<=result.limits[0]||result.limits[3]<=result.limits[2]||!Number.isFinite(result.limits[1]-result.limits[0])||!Number.isFinite(result.limits[3]-result.limits[2]))throw Error('Invalid plot range / 绘图坐标范围无效');
    if(result.rightLimits&&(!result.rightLimits.every(Number.isFinite)||result.rightLimits.length!==2||result.rightLimits[1]<=result.rightLimits[0]||!Number.isFinite(result.rightLimits[1]-result.rightLimits[0])))throw Error('Invalid right axis / 右轴范围无效');
    if(route==='tafel'&&options.prepared){
      result.xlabel='Potential E (V)';result.ylabel='log₁₀[j / (mA cm⁻²)]';
    }
    result.classicLegend=true;
    if(route==='aurbach'){result.gridAxis='y';result.openSpines=true;}
    if(options.extraNotes?.length){
      result.notes=[...(result.notes||[]),...options.extraNotes];
      if(route==='full_rate'&&index===0){
        const [x0,x1,lo,hi]=result.limits;
        const peak=options.extraNotes.reduce((y,n)=>!n.relative&&Number.isFinite(n.y)?Math.max(y,n.y):y,lo);
        // Make space for the values above the rate stages. Explicit plot
        // settings are applied afterwards and take precedence over this range.
        result.limits=[x0,x1,lo,Math.max(hi,peak+.12*(hi-lo))];
      }
    }
    if(typeof options.condition==='string'&&options.condition.trim())result.notes=[...(result.notes||[]),{relative:true,x:route==='full_rate'?.97:.03,y:.05,align:route==='full_rate'?'right':'left',text:options.condition.trim()}];
    if(route==='symmetric_cycle'||route==='symmetric_rate'){const [l,t,r,b]=result.box,pw=r-l,ph=b-t,ratio=14.96/30;const plotWidth=Math.min(pw,ph/ratio),plotHeight=plotWidth*ratio;result.box=[l,t+(ph-plotHeight)/2,l+plotWidth,t+(ph+plotHeight)/2];}
    if(route==='tafel'&&!options.prepared)result.series=series.map((s,i)=>i===0&&options.tafelMode!=='fit'?{...s,width:1.6,marker:'circle',radius:2.5}:s);
    return result;
  }
  function fitPaper(scene){
    const {width:w,height:h,textSize:font}=scene;
    const [l,t,r,b]=scene.box;
    const left=Math.max(l,4.7*font+12),right=Math.min(r,w-(scene.rightLimits?4.7*font+12:font*1.3));
    const top=Math.max(t,scene.figureTitle?font*1.75+6:font);
    const bottom=Math.min(b,h-(scene.publication?3.2:2.6)*font-12);
    if(right-left<Math.max(font*3,32)||bottom-top<Math.max(font*2,24))
      throw Error('增大画幅或减小字号以容纳坐标轴。 / Increase the figure size or reduce the font size to fit the axes.');
    scene.box=[left,top,right,bottom];
    if(scene.route?.startsWith('symmetric_')){
      const ratio=14.96/30,pw=Math.min(right-left,(bottom-top)/ratio),ph=pw*ratio;
      scene.box=[left,(top+bottom-ph)/2,left+pw,(top+bottom+ph)/2];
    }
    return scene;
  }
  function open({state,route,tab,en,invoke,scene}){
    const t=(zh,eng)=>en?eng:zh,el=(tag,text,cls)=>{const x=document.createElement(tag);if(text!=null)x.textContent=text;if(cls)x.className=cls;return x;};
    const button=(text,fn)=>{const b=el('button',text);b.type='button';b.onclick=fn;return b;};
    if(!Object.hasOwn(layouts,route))throw Error('Unknown layout / 未知布局');
    const d=el('dialog',null,'publication-dialog'),head=el('header'),body=el('div',null,'pub-body'),side=el('div',null,'pub-side'),view=el('div',null,'pub-view'),status=el('div','','pub-status');
    head.append(el('h2',t('经典论文图：','Classic figure: ')+t(...layouts[route])),button(t('关闭','Close'),()=>d.close()));
    const sample=el('select'),items=state?.items||[];items.forEach((item,i)=>{if((!item.error||item.data?.params?.preview)&&item.data?.plots?.[tab]?.series.length){const o=el('option',item.metadata?.sample_name||(item.path||('Sample '+(i+1))).split(/[\\/]/).pop());o.value=String(i);sample.append(o);}});
    if(items[state?.active]?.data?.plots?.[tab])sample.value=String(state.active);
    const field=(caption,control)=>{const l=el('label',caption);l.append(control);side.append(l);};field(t('样品','Sample'),sample);
    const mode=el('select');for(const [v,zh,eng] of [['both','原始与拟合','Raw and fits'],['raw','原始数据','Raw'],['fit','拟合与交点','Fits and intersection']]){const o=el('option',t(zh,eng));o.value=v;mode.append(o);}if(route==='tafel')field(t('曲线','Curves'),mode);
    const title=el('input');title.maxLength=128;field(t('图题（可选）','Title (optional)'),title);
    const compare=el('input');compare.type='checkbox';
    const members=el('div');members.hidden=true;
    if(route==='tafel'&&sample.options.length>1){
      field(t('所选样品叠图','Overlay selected samples'),compare);
      for(const o of sample.options){
        const l=el('label',null,'pub-pick'),c=el('input');c.type='checkbox';c.value=o.value;c.checked=true;
        c.onchange=render;l.append(c,document.createTextNode(o.text));members.append(l);
      }
      side.append(members);
      compare.onchange=()=>{sample.disabled=compare.checked;members.hidden=!compare.checked;render();};
    }
    const cycle=el('select');if(route==='cycle_profiles'&&tab===0)field(t('显示循环','Displayed cycle'),cycle);
    const condition=el('textarea');condition.rows=4;condition.maxLength=1000;
    if(route.startsWith('full_')&&tab===0)field(t('实验条件（可编辑）','Conditions (editable)'),condition);
    function syncSample(){
      const item=items[Number(sample.value)],plot=item?.data?.plots?.[tab];
      if(route==='tafel'&&item?.data?.params?.preview)mode.value='raw';
      cycle.replaceChildren();const all=el('option',t('全部选定循环','All selected cycles'));all.value='';cycle.append(all);
      if(route==='cycle_profiles'&&tab===0&&plot)for(const n of [...new Set(plot.series.map(s=>s.cycle).filter(n=>Number.isSafeInteger(n)&&n>0))]){const o=el('option',t('正式圈 ','Formal cycle ')+n);o.value=String(n);cycle.append(o);}
      if(route.startsWith('full_')&&tab===0&&plot)condition.value=fullDetails(item,route,plot).condition;
    }
    const width=el('input'),height=el('input');for(const [input,value] of [[width,6],[height,4.5]]){input.type='number';input.min='1';input.max='30';input.step='0.1';input.value=String(value);}
    field(t('宽度（英寸）','Width (in)'),width);field(t('高度（英寸）','Height (in)'),height);
    function numeric(caption,min,max,value,step){const e=el('input');e.type='number';e.min=min;e.max=max;e.step=step;e.value=value;field(caption,e);e.onchange=render;return e;}
    const dpi=numeric(t('位图分辨率 (dpi)','Raster resolution (dpi)'),72,1200,600,1);
    const font=numeric(t('字号 (pt)','Font (pt)'),5,48,10,.5);
    const stroke=numeric(t('线宽 (pt)','Stroke (pt)'),.2,12,1.6,.1);
    const legend=el('input');legend.type='checkbox';legend.checked=true;
    field(t('显示图例','Show legend'),legend);legend.onchange=render;
    title.onchange=render;
    const canvas=el('canvas');canvas.setAttribute('role','img');canvas.setAttribute('aria-label',t('论文图预览','Figure preview'));
    const tools=el('div',null,'pub-tools'),kind=el('select');for(const [value,label] of [['png','PNG'],['tiff','TIFF'],['svg','SVG'],['pdf','PDF']]){const o=el('option',label);o.value=value;kind.append(o);}
    let chart=null,base=null,current=null,style={},saving=false;
    tools.append(button(t('重置缩放','Reset zoom'),()=>chart?.reset()),button(t('编辑绘图','Edit plot'),()=>{if(base)root.Advanced.edit(base,style,t,s=>{style=s;if(s.font!=null){font.value=String(Math.round(s.font*1.5)/2);delete style.font;}if(s.width!=null){stroke.value=String(Math.round(s.width*7.5)/10);delete style.width;}render();});}),kind,button(t('导出','Export'),()=>save()));
    view.append(tools,canvas,status);body.append(side,view);d.append(head,body);document.body.append(d);
    function render(){
      chart?.destroy();chart=null;base=current=null;
      try{const item=items[Number(sample.value)];if(!sample.value||!item)throw Error(t('当前图页没有可用样品','No sample available for this plot'));
        const details=route.startsWith('full_')&&tab===0?fullDetails(item,route,item.data.plots[tab]):{notes:[]};
        if(![dpi,font,stroke].every(x=>x.value!==''&&x.checkValidity()))throw Error(t('请核对分辨率、线宽和字号。','Check resolution, stroke and font size.'));
        const source=item.data.plots[tab],lw=stroke.valueAsNumber*96/72;
        let input=source;
        if(route==='tafel'){
          const selected=compare.checked?[...members.querySelectorAll('input:checked')].map(c=>items[Number(c.value)]):[item];
          const entries=selected.map(i=>({item:i,name:i.metadata?.sample_name||i.path.split(/[\\/]/).pop().replace(/\.[^.]+$/,'')}));
          input={...source,series:root.TafelFigure.series(entries,mode.value,lw)};
          delete input.limits;delete input.xticks;delete input.yticks;
        }
        base=build(input,route,tab,scene,{prepared:route==='tafel',width:width.valueAsNumber,height:height.valueAsNumber,tafelMode:mode.value,cycle:cycle.value?Number(cycle.value):null,profileRows:item.data.tables?.[1]?.rows,extraNotes:details.notes,condition:route.startsWith('full_')&&tab===0?condition.value:''});current=root.Advanced.styleScene(base,{serif:base.serif,...style});
        current.figureTitle=title.value.trim();current.textSize=font.valueAsNumber*96/72;
        if(!legend.checked)current.hideLegend=true;
        fitPaper(current);
        if(route!=='tafel'&&stroke.valueAsNumber!==1.6)current.series=current.series.map(s=>s.width===0?s:{...s,width:lw});
        chart=root.EchemChart.mount(canvas,current,s=>{status.textContent=s||'';});status.textContent='';
      }catch(e){current=null;status.textContent=String(e.message||e);canvas.getContext('2d')?.clearRect(0,0,canvas.width,canvas.height);}
      return current;
    }
    async function save(){
      if(saving)return false;if(!current){status.textContent=t('请先生成有效图形','Create a valid figure first');return false;}
      saving=true;body.inert=true;status.textContent=t('正在导出…','Exporting…');
      try{let bytes;const k=kind.value,view=chart.snapshot();
        if(k==='svg')bytes=new TextEncoder().encode(root.EchemVector(view));
        else if(k==='pdf')bytes=await root.exportVectorPdf(view,invoke);
        else if(k==='png'||k==='tiff'){
          const resolution=dpi.valueAsNumber;
          if(!dpi.checkValidity()||!Number.isInteger(resolution))throw Error(t('请输入 72 至 1200 的整数分辨率','Enter a resolution of 72 to 1200 dpi'));
          const scale=resolution/96,pw=Math.round(view.width*scale),ph=Math.round(view.height*scale);if(pw*ph>100000000)throw Error(t('图片过大，请减小尺寸','Image too large; reduce dimensions'));
          const off=el('canvas'),c=root.EchemChart.mount(off,{...view,exportScale:scale});try{if(k==='png'){const blob=await new Promise(resolve=>off.toBlob(resolve,'image/png'));if(!blob)throw Error('Image encoding failed');bytes=pngDpi(new Uint8Array(await blob.arrayBuffer()),resolution);}else bytes=await root.publicationFile('tiff',off.getContext('2d').getImageData(0,0,off.width,off.height).data,off.width,off.height,resolution);}finally{c.destroy();}
        }else throw Error('Unsupported format');
        const saved=await invoke('workspace_save',bytes);status.textContent=saved?t('已保存','Saved'):t('已取消','Cancelled');return !!saved;
      }catch(e){status.textContent=String(e.message||e);return false;}finally{saving=false;body.inert=false;}
    }
    sample.onchange=()=>{style={};syncSample();render();};mode.onchange=cycle.onchange=condition.onchange=width.onchange=height.onchange=render;syncSample();
    d.addEventListener('close',()=>{chart?.destroy();d.remove();},{once:true});d.showModal();render();return {dialog:d,render,save,get scene(){return chart?.snapshot()??current;}};
  }
  root.Publication={open,build,fitPaper,layouts,pngDpi,profileSeries,fullDetails};if(typeof module!=='undefined')module.exports=root.Publication;
})(typeof window==='undefined'?globalThis:window);






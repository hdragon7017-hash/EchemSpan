'use strict';
(function(root){
  const name=path=>path.split(/[\\/]/).pop();
  const el=(tag,text,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e;};
  function button(text,click,cls){
    const b=el('button',text,cls);b.type='button';b.onclick=click;return b;
  }
  function modal(title){
    const d=el('dialog',null,'advanced');
    d.append(el('h2',title));document.body.append(d);
    d.addEventListener('close',()=>d.remove(),{once:true});d.showModal();return d;
  }
  function validRange(v){
    return Array.isArray(v)&&v.length===2&&v.every(Number.isFinite)&&v[1]>v[0]&&Number.isFinite(v[1]-v[0])&&v[1]-v[0]>Math.max(Math.abs(v[0]),Math.abs(v[1]),1e-270)*1e-13;
  }
  function styleScene(base,style={}){
    const s={...base,limits:base.limits.slice()};
    if(style==null||typeof style!=='object')throw Error('Invalid plot settings');
    for(const [key,index] of [['x',0],['y',2],['right',4]]){
      if(style[key]==null)continue;
      if(!validRange(style[key]))throw Error('Invalid axis range / 坐标上限必须大于下限');
      if(index===4){if(base.rightLimits)s.rightLimits=style.right;}
      else s.limits.splice(index,2,...style[key]);
    }
    for(const [k,lo,hi] of [['font',10,24],['width',.2,8],['radius',.5,10]]){
      if(style[k]!=null&&(!Number.isFinite(style[k])||style[k]<lo||style[k]>hi))throw Error('Invalid style / 绘图参数超出范围');
    }
    for(const k of ['xlabel','ylabel','rightLabel']){
      if(typeof style[k]==='string'&&style[k].trim()&&base[k])s[k]=style[k].trim().slice(0,96);
    }
    if(style.publication!=null&&typeof style.publication!=='boolean')throw Error('Invalid template');
    s.publication=style.publication===true;
    if(s.publication){
      // The thesis reference uses 35:25 title-to-tick type and a 3 pt frame.
      s.grid=false;
      s.box=[110,38,s.width-(s.outside?(s.rightLimits?315:240):s.rightLimits?110:45),s.height-84];
    }
    s.textSize=style.font??(s.publication?19:undefined);
    if(typeof style.grid==='boolean')s.grid=style.grid;
    s.hideLegend=style.legend===false;
    s.serif=style.serif===true||(s.publication&&style.serif==null);
    s.series=base.series.map((line,i)=>{
      const out={...line};
      if(s.publication){
        if(line.width!==0)out.width=base.route==='cycle_profiles'?2:3;
        if(line.marker&&line.marker!=='none')out.radius=base.route==='long_ce'?3.2:3.8;
        if(base.route==='tafel'&&i===0){out.color='#8B969F';out.radius=2.75;}
        if(base.route==='aurbach'&&i===0)out.color='#B43D30';
        if(base.route==='long_ce'&&i===0)out.color='#285F93';
        if(base.route==='full_cycling')out.color=line.axis===1?'#BB4939':'#214D78';
      }
      if(style.width&&line.width!==0)out.width=style.width;
      if(style.radius)out.radius=style.radius;
      const color=style.colors?.[i];
      if(typeof color==='string'&&/^#[a-f\d]{6}$/i.test(color))out.color=color;
      return out;
    });
    return s;
  }
  function edit(base,style,t,save){
    const d=modal(t('科研绘图设置','Plot settings'));
    const form=el('form');d.append(form);
    const check=(text,key,initial)=>{
      const l=el('label',text),input=el('input');input.name=key;input.type='checkbox';input.checked=style[key]??initial;
      l.prepend(input);return l;
    };
    function field(text,key,value,placeholder,type){
      const l=el('label',text),input=el('input');input.name=key;input.type=type;input.value=value??'';input.placeholder=placeholder??'';
      if(type==='number')input.step='any';else input.maxLength=96;
      l.append(input);return l;
    }
    for(const [key,label,bounds,title] of [['x','xlabel',base.limits.slice(0,2),'X'],['y','ylabel',base.limits.slice(2),'Y'],['right','rightLabel',base.rightLimits,t('右 Y','Right Y')]]){
      if(!bounds)continue;
      const row=el('div',null,'axis-row');
      row.append(field(title+t(' 轴标题',' axis'),label,style[label],base[label],'text'));
      for(let j=0;j<2;j++)row.append(field(j?t('上限','Max'):t('下限','Min'),key+j,style[key]?.[j],t('自动','Auto'),'number'));
      form.append(row);
    }
    const sizes=el('div',null,'style-row');
    for(const [key,label] of [['font',t('字号 (10–24)','Type (10–24)')],['width',t('线宽 (0.2–8)','Line (0.2–8)')],['radius',t('点半径 (0.5–10)','Points (0.5–10)')]])
      sizes.append(field(label,key,style[key],t('默认','Default'),'number'));
    form.append(sizes);
    const preview=styleScene(base,style);
    const flags=el('div',null,'flags');
    flags.append(check(t('论文模板','Publication'),'publication',false));
    flags.append(check(t('网格','Grid'),'grid',preview.grid),check(t('图例','Legend'),'legend',true),check('Times New Roman','serif',preview.serif));form.append(flags);
    const colors=el('div',null,'colors');
    preview.series.slice(0,12).forEach((line,i)=>{
      if(line.label&&/^#[a-f\d]{6}$/i.test(line.color))colors.append(field(line.label,'c'+i,style.colors?.[i]||line.color,'','color'));
    });
    if(colors.children.length)form.append(colors);
    const actions=el('div',null,'actions'),error=el('p','','error');
    const apply=el('button',t('应用','Apply'),'primary');apply.type='submit';
    actions.append(button(t('恢复默认','Defaults'),()=>{save({});d.close();}),button(t('取消','Cancel'),()=>d.close()),apply);
    form.append(error,actions);
    form.elements.publication.onchange=()=>{
      const defaults=styleScene(base,{publication:form.elements.publication.checked});
      form.elements.grid.checked=defaults.grid;
      form.elements.serif.checked=defaults.serif;
      defaults.series.slice(0,12).forEach((s,i)=>{
        const input=form.elements['c'+i];
        if(input&&s.color)input.value=s.color;
      });
    };
    form.onsubmit=e=>{
      e.preventDefault();
      try{
        const result={colors:{},...(style.exportRange?{exportRange:style.exportRange}:{})};
        for(const input of form.elements){
          const k=input.name;if(!k)continue;
          if(input.type==='checkbox')result[k]=input.checked;
          else if(input.type==='color')result.colors[k.slice(1)]=input.value;
          else if(input.value.trim()){
            if(input.type==='number'&&/\d$/.test(k))(result[k.slice(0,-1)]??=[null,null])[+k.slice(-1)]=input.valueAsNumber;
            else result[k]=input.type==='number'?input.valueAsNumber:input.value;
          }
        }
        styleScene(base,result);save(result);d.close();
      }catch(e){error.textContent=String(e);}
    };
  }
  // Data reconstructed from an embedded table has no discarded rows.
  // Preserve the source counters, including a known absence of that information.
  function restoreSkipped(data,original){
    if(original===null)delete data.skipped;
    else if(original!==undefined)data.skipped=original;
    return data;
  }
  function project(route,state){
    if(!state.items.length||state.items.some(i=>(!i.data||i.error)&&!(route==='tafel'&&i.pending&&i.revision)))throw Error('Resolve failed samples first / 请先处理失败样品');
    return {format:'EchemSpan',version:1,route,active:state.active,
      ...(route==='tafel'&&state.trend?{trend:TrendData.persist(state)}:{}),...(state.snapshot?{snapshot:{path:state.snapshot.path,digest:state.snapshot.digest}}:{}),samples:state.items.map(i=>({
      path:i.path,name:name(i.path),revision:i.pending?i.revision:i.data.revision,options:i.applied||i.options||{},styles:i.styles||{},
      ...(i.importSkipped!==undefined?{skipped:i.importSkipped}:{}),...(i.pending?{pending:i.pending}:{}),...(i.metadata?{metadata:i.metadata}:{})
    }))};
  }
  function tafelOrigin(item,sampleIndex=0){
    if(!item?.data||item.error)throw Error('No valid fit / 缺少有效拟合结果');
    const {tables,metrics}=item.data;
    const colors=Array.from({length:4},(_,i)=>item.styles?.[0]?.colors?.[i]||originPalette[(sampleIndex+i)%originPalette.length]);
    return {source:name(item.path),area:item.applied?.area??1.13,colors,
      measured:tables[0].rows,fits:tables[1].rows.map(row=>row.slice(1)),cross:metrics.map(row=>row[1])};
  }
  // Applied only to Origin requests. Plotting and other exports keep their own style.
  const originPalette=['#97B4CD','#EB8182','#FEB48A','#FEB8F9','#80B19B','#A890C4','#D1AD6C','#13489F'];
  function originScene(scene,{sampleIndex=0,sampleOrder=[],style={},explicitColors={},explicitIndexColors={}}={}){
    if(!scene||!Array.isArray(scene.series))throw Error('Invalid Origin plot');
    const sampleMap=new Map(sampleOrder.map((name,i)=>[name,i]));
    const cycles=new Map();
    const lines=scene.series.map((line,i)=>{
      const key=line.sampleName;
      let index=Number.isSafeInteger(line.originSampleIndex)?line.originSampleIndex:(key!=null&&sampleMap.has(key)?sampleMap.get(key):sampleIndex);
      // A profile has paired charge/discharge traces for each cycle.
      // Keep paired branches together and distinguish successive cycles.
      if(key==null&&scene.route==='cycle_profiles'&&scene.plotIndex===0&&line.cycle!=null){
        if(!cycles.has(line.cycle))cycles.set(line.cycle,cycles.size);
        index=cycles.get(line.cycle);
      }else if(key==null&&scene.route==='tafel'&&i>0){
        index=sampleIndex+i;
      }else if(key==null&&scene.route?.startsWith('full_')&&scene.plotIndex===1){
        index=sampleIndex+Math.floor(i/2);
      }
      if(key==null&&scene.route==='cycle_profiles'&&scene.plotIndex===1)index=sampleIndex+i;
      const custom=style.colors?.[i]||explicitIndexColors[index]||explicitColors[key];
      const color=typeof custom==='string'&&/^#[a-f0-9]{6}$/i.test(custom)?custom:originPalette[index%originPalette.length];
      const scatter=line.width===0;
      const result={...line,color,width:scatter?0:(style.width??3)};
      const paired=(scene.route==='cycle_profiles'&&scene.plotIndex===0)||
        (scene.route?.startsWith('full_')&&scene.plotIndex===1);
      if(paired&&i%2&&line.dash==null&&!scatter)result.dash=[5,3];
      if(scatter||(line.marker&&line.marker!=='none'))result.radius=style.radius??7.5;
      return result;
    });
    return {...scene,grid:style.grid??false,originStyled:true,series:lines};
  }
  function originBook(book){
    const order=(book.samples||[]).map(x=>x.name);
    const explicitIndexColors=Object.fromEntries((book.samples||[]).map((x,i)=>[x.originSampleIndex??i,x]).filter(([,x])=>x.originExplicitColor).map(([i,x])=>[i,x.color]));
    return {...book,plots:book.plots.map(plot=>originScene(plot,{sampleOrder:order,
      sampleIndex:plot.originSampleIndex??0,style:plot.originOverrides||{},explicitIndexColors}))};
  }
  async function publish(invoke,tag,obj,originOptions){
    if(tag===3)obj=originScene(obj,originOptions);
    if(tag===6)obj=originBook(obj);
    const bytes=new TextEncoder().encode(' '+JSON.stringify(obj));bytes[0]=tag;
    return invoke('workspace_publish',bytes);
  }
  async function load(invoke,en,sessions,titles,scene,selectedPath){
    const buffer=await invoke('workspace_project',{selectedPath:selectedPath||null});
    if(!buffer.byteLength)return null;
    const doc=JSON.parse(new TextDecoder().decode(buffer)),route=doc.route;
    if(!Object.hasOwn(titles,route))throw Error('Unknown method');
    if(sessions.get(route)?.items.length&&!window.confirm(en?'Replace this method’s current samples? Save any changes first.':'将替换该方法的当前样品。未保存的更改会丢失，是否继续？'))return null;
    const items=[];
    for(const sample of doc.samples){
      const {path,options,styles}=sample;
      // The workspace is replaced only after every extracted sample has been checked.
      const checkInput=data=>{
        if(sample.revision?.startsWith('sha256:')&&data.revision!==sample.revision)
          throw Error(en?'Project input changed. Reopen the project.':'项目中的数据已变化，请重新打开项目。');
      };
      const bad=()=>{throw Error('Invalid project parameters / 项目参数无效');};
      for(const [key,value] of Object.entries(options)){
        if(key==='auto'){if(typeof value!=='boolean')bad();}
        else if(key==='cycles'){if(!Array.isArray(value)||!value.every(x=>Number.isSafeInteger(x)&&x>0))bad();}
        else if(key==='bounds'){if(!Array.isArray(value)||value.length!==4||!value.every(Number.isFinite))bad();}
        else if(['mass','diameter','area','loading'].includes(key)){if(!Number.isFinite(value)||value<=0)bad();}
        else if(['activation','formation','from','to'].includes(key)){if(!Number.isSafeInteger(value)||value<(key==='from'||key==='to'?1:0))bad();}
        else bad();
      }
      const importSkipped=sample.skipped;
      if(importSkipped!=null&&(!Array.isArray(importSkipped)||importSkipped.length!==3||!importSkipped.every(v=>Number.isSafeInteger(v)&&v>=0)))bad();
      let metadata;
      if(sample.metadata!=null){
        if(!sample.metadata||typeof sample.metadata!=='object'||Array.isArray(sample.metadata))bad();
        metadata={};
        for(const key of ['sample_name','experiment_date','test_conditions','reference_electrode','notes']){
          const v=sample.metadata[key]??'';
          if(typeof v!=='string'||v.length>10000)bad();
          metadata[key]=v;
        }
      }
      if(sample.pending){
        const {status,error,hasData}=sample.pending;
        if(route!=='tafel'||typeof error!=='string'||typeof hasData!=='boolean'||
           !(hasData?['待计算','拟合失败']:['导入失败']).includes(status)||!sample.revision)bad();
        const pending={status,error,hasData};
        const next={path,options,applied:options,styles:{...styles},embedded:true,metadata,pending,
          revision:sample.revision,error:error||(en?({'导入失败':'Missing input','拟合失败':'Fit failed','待计算':'Ready to fit'})[status]:status)};
        if(hasData){
          const response=await invoke('workspace_analyze',{path,route:'tafel_preview',options,en});
          next.data=JSON.parse(new TextDecoder().decode(response));
          checkInput(next.data);
          next.data.plots.forEach((p,i)=>styleScene(scene(p,route,i),styles?.[i]));
        }
        if(next.data){next.importSkipped=importSkipped;restoreSkipped(next.data,importSkipped); }
        items.push(next);
        continue;
      }
      const data=JSON.parse(new TextDecoder().decode(await invoke('workspace_analyze',{path,route,options,en})));
      checkInput(data);
      data.plots.forEach((p,i)=>styleScene(scene(p,route,i),styles?.[i]));
      restoreSkipped(data,importSkipped);
      items.push({path,options,applied:options,styles:{...styles},data,embedded:true,metadata,importSkipped});
    }
    if(doc.legacyNotice)window.alert(en?'Restored saved samples and fit states. Check pending rows before analysis. Original metadata and groups are under Projects & batch.':doc.legacyNotice);
    const state={items,active:doc.active,snapshot:doc.snapshot};
    if(route==='tafel'&&(doc.trend||doc.legacyImport))TrendData.restore(state,doc,en);
    if(route==='tafel'&&doc.legacyImport){
      for(const item of items){
        const k=item.trend?.legacyIndex,raw=(k===-1?state.snapshot?.single:state.snapshot?.rows?.[k])?.metadata;
        if(raw&&typeof raw==='object'){
          item.metadata={};
          for(const field of ['sample_name','experiment_date','test_conditions','reference_electrode','notes'])
            item.metadata[field]=typeof raw[field]==='string'?raw[field]:'';
        }
      }
    }
    sessions.set(route,state);
    return route;
  }
  function report(items,t,choose,trend){
    const d=modal(t('批量结果','Batch results'));
    const good=items.filter(i=>i.data&&!i.error);
    d.append(el('p',t('成功 ','Succeeded ')+good.length+' / '+items.length));
    const table=el('table'),header=el('tr');
    for(const text of [t('样品','Sample'),t('状态','Status'),...(good[0]?.data.metrics||[]).map(([k,,u])=>k+(u?' ('+u+')':''))])header.append(el('th',text));
    table.append(header);
    items.forEach((item,i)=>{
      const tr=el('tr'),td=el('td');
      td.append(button(name(item.path),()=>{d.close();choose(i);}));tr.append(td,el('td',item.error||t('成功','OK')));
      for(const [,v] of item.data?.metrics||[])tr.append(el('td',v??'—'));
      table.append(tr);
    });
    const box=el('div',null,'batch-table');box.append(table);
    const actions=el('div',null,'actions');
    actions.append(button(t('关闭','Close'),()=>d.close()));
    if(trend&&good.length)actions.append(button(t('趋势分析与分组','Trends and groups'),()=>{d.close();trend();},'primary'));
    d.append(box,actions);
  }
  function history(snapshot,t){
    const d=modal(t('原始实验记录','Original experiment'));
    d.append(el('p',t('保存于 ','Saved ')+(snapshot.saved||'—')+t(' · 以下为旧项目保存时的数据，不随当前参数变化。',' · Snapshot values do not follow current edits.')));
    const box=el('div',null,'batch-table'),table=el('table');
    const header=el('tr');
    for(const label of [t('样品','Sample'),t('分组','Group'),'X','j₀ (mA/cm²)',t('实验信息','Metadata')])header.append(el('th',label));
    table.append(header);
    const row=(sample,input)=>{
      const tr=el('tr'),cell=el('td');
      const details=el('details');
      details.append(el('summary',sample.name||'—'),el('p',sample.source),el('p',[sample.status,sample.error].filter(Boolean).join(' · ')),el('pre',JSON.stringify(sample.metadata,null,2)));
      cell.append(details);
      tr.append(el('td',input?.label||sample.name),el('td',(input?.group||'—')+(input?.include===false?t('（排除）',' (excluded)'):'')),el('td',input?.numeric_x??'—'),el('td',sample.j0??'—'),cell);
      table.append(tr);
    };
    if(snapshot.single.name)row(snapshot.single);
    snapshot.rows.forEach((sample,i)=>row(sample,snapshot.trend?.inputs?.[i]));
    box.append(table);d.append(box);
    if(snapshot.trend){const more=el('details');more.append(el('summary',t('基准与趋势设置','Baseline and trend settings')),el('pre',JSON.stringify({baseline:snapshot.trend.baseline_key,...snapshot.trend.settings},null,2)));d.append(more);}
    d.append(button(t('关闭','Close'),()=>d.close()));
  }
  root.Advanced={history,restoreSkipped,project,tafelOrigin,publish,load,styleScene,originScene,originBook,edit,report};
})(typeof window==='undefined'?globalThis:window);

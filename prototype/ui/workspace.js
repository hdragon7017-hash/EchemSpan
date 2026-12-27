'use strict';
(() => {
  const titles={
    tafel:['Tafel 拟合','Tafel fitting'],aurbach:['Aurbach CE','Aurbach CE'],
    long_ce:['半电池长循环 CE','Half-cell cycling'], cycle_profiles:['逐圈充放电','Cycle profiles'],
    symmetric_cycle:['对称电池循环','Symmetric cycling'],symmetric_rate:['对称电池倍率','Symmetric rate'],
    full_cycling:['全电池长循环','Full-cell cycling'],full_rate:['全电池倍率','Full-cell rate']
  };
  const sessions=new Map();
  const fileName = path => path.split(/[\\/]/).pop();
  const fmt = v => v==null?'—':typeof v==='number'?String(+v.toPrecision(10)):String(v);
  const el=(tag,text,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e;};
  const btn=(text,click,cls)=>{const b=el('button',text,cls);b.type='button';b.onclick=click;return b;};
  // Use the drawable pairs, not the final instrument cycle or the automatic picks.
  function profileHints(data,en,route){
    const {profileRanges:ranges,omitted=[],cycles=[]}=data?.params||{};
    if(!Array.isArray(ranges))return null;
    const list=ranges.map(([a,b])=>a===b?String(a):a+'–'+b).join(en?', ':'、');
    const range=list?(en?'Available cycles ':'可选正式圈号 ')+list:
      (en?'No complete profiles available':'暂无完整充放电曲线');
    if(!omitted.length)return {range,warning:''};
    const last=ranges.at(-1)?.[1],numbers=omitted.join(en?', ':'、');
    const missing=omitted.length===1&&!data.tables[0].rows.some(row=>row[0]===omitted[0]);
    let warning=missing?
      (en?'Cycle '+numbers+' was not recorded and was skipped.':'第 '+numbers+' 圈不存在，已跳过。'):
      (en?'Skipped cycles outside the range or incomplete: '+numbers+'.':'已跳过范围外或不完整的圈号 '+numbers+'。');
    if(last!=null&&omitted.some(n=>n>last))warning+=en?' Last available cycle: '+last+'.':'当前样品最大可选圈号为 '+last+'。';
    if(!cycles.length){
      if(route==='cycle_profiles')warning+=en?' Overpotential results are retained.':'仍保留过电位结果。';
      else if(route==='full_rate')warning+=en?' Only the rate plot is shown.':'本次仅显示倍率主图。';
      else warning+=en?' Only the cycling plot is shown.':'本次仅显示长循环主图。';
    }
    return {range,warning};
  }
  function extent(series,key,axis){
    let lo=Infinity,hi=-Infinity;
    for(const s of series){
      if(axis!==undefined && (s.axis||0)!==axis)continue;
      for(const v of s[key])if(Number.isFinite(v)){lo=Math.min(lo,v);hi=Math.max(hi,v);}
    }
    if(!Number.isFinite(lo))return [0,1];
    const pad=(hi-lo||Math.abs(hi)||1)*.05;
    return [lo-pad,hi+pad];
  }
  function scene(plot,route,index){
    const series=plot.series,hasRight=series.some(s=>s.axis===1),outside=series.filter(s=>s.label).length>=3;
    const y=extent(series,'y',0), x=extent(series,'x'),right=extent(series,'y',1);
    if(index===0 && route.startsWith('full_')){y[0]=Math.min(0,y[0]);right[0]=Math.min(0,right[0]);right[1]=Math.max(110,right[1]);}
    return {...plot,route,plotIndex:index,adaptiveType:true,width:1120,height:650,box:[88,32,1120-(outside?230:hasRight?88:35),588],
      limits:plot.limits||[...x,...y],rightLimits:hasRight?right:null,outside,grid:plot.grid??true};
  }
  function csvCell(value){
    if(value==null)return '';
    if(typeof value==='number')return String(value);
    let str=String(value);
    if(/^[\s]*[=+@-]/.test(str))str="'"+str;
    return '"'+str.replaceAll('"','""')+'"';
  }
  function csv(data,tab){
    const lines=[],row=cells=>lines.push(cells.map(csvCell).join(','));
    if(tab<data.plots.length){
      const p=data.plots[tab];
      row(['Series','Cycle',p.xlabel,p.ylabel,...(p.rightLabel?[p.rightLabel]:[])]);
      for(const s of p.series)for(let i=0;i<s.x.length;i++){
        row([s.label,s.cycle,s.x[i],s.axis===1?null:s.y[i],...(p.rightLabel?[s.axis===1?s.y[i]:null]:[])]);
      }
    }else{
      const t=data.tables[tab-data.plots.length];row(t.headers);
      for(const line of t.rows)row(line);
    }
    return new TextEncoder().encode('\ufeff'+lines.join('\r\n')+'\r\n');
  }
  function open(root,config,route,invoke,back,finish){
    if(!Object.hasOwn(titles,route))throw new Error('Invalid workspace');
    const en=!!config.en,t=(zh,eng)=>en?eng:zh;
    const state=sessions.get(route)||{items:[],active:0};
    sessions.set(route,state);
    const current=()=>state.items[state.active];
    let chart=null,tab=0,pending=false,alive=true,canvas=null,edited=false,deciding=false;
    const profile=route==='cycle_profiles',half=route==='long_ce'||profile,full=route.startsWith('full_'),tafel=route==='tafel';
    const format=tafel?'CHI TXT / CSV':route==='long_ce'?'NDAX / CEX / CSV / XLSX':route!=='aurbach'?'NDAX / LAND CEX':'Neware NDAX';
    const title=t(...titles[route]);
    root.className='lab';document.documentElement.lang=en?'en':'zh-CN';
    root.innerHTML='<div class="bar"></div><div class="body"><aside><h3></h3><div class="sample-list"></div><form></form><div class="status" role="status"></div></aside><section class="result"></section></div>';
    const $=s=>root.querySelector(s);
    const bar=$('.bar'),result=$('.result'),list=$('.sample-list'),form=$('form'),status=$('.status');
    function icon(button,d){
      const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
      svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
      const path=document.createElementNS(svg.namespaceURI,'path');
      path.setAttribute('d',d);svg.append(path);button.prepend(svg);return button;
    }
    function label(control,text){control.setAttribute('aria-label',text);control.title=text;return control;}
    function notice(text,bad=false){status.textContent=text;status.classList.toggle('bad',bad);}
    function dispose(){alive=false;chart?.destroy();window.receiveDrop=null;document.removeEventListener('keydown',key);}
    function leave(){if(!pending&&!deciding){dispose();back();}}
    if(config.standalone){
      bar.append(el('span','EchemSpan','brand'));
      const select=el('select');
      for(const [k,labels] of Object.entries(titles))select.add(new Option(t(...labels),k));
      select.value=route;
      select.onchange=()=>{if(pending){select.value=route;return;} dispose();open(root,config,select.value,invoke,back,finish);};
      bar.append(label(select,t('分析方法','Analysis method')));
    }else{
      bar.append(icon(btn(t('工作台','Home'),leave,'back'),'M15 5l-7 7 7 7'),el('h1',title));
    }
    bar.append(el('span',null,'fill'),window.appearanceControl(en));
    const saveCSV=btn('CSV',()=>save('csv')),savePNG=btn('PNG',()=>save('png'));
    const download='M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5';
    icon(label(saveCSV,t('导出当前数据为 CSV','Export data as CSV')),download);
    icon(label(savePNG,t('导出当前图像为 PNG','Export chart as PNG')),download);
    const importButton=icon(btn(t('导入数据','Import data'),pick,'primary'),'M5 12h14M12 5v14');
    importButton.title=t('导入数据 (Ctrl+O)','Import data (Ctrl+O)');bar.append(importButton);
    const actions=label(el('select'),t('项目与批量操作','Project and batch actions'));
    actions.className='operations';
    function action(id,zh,eng){actions.add(new Option(t(zh,eng),id));}
    action('','项目与批量','Projects & batch');
    action('open','打开项目 (.esproj / .tafelproj)','Open .esproj / .tafelproj');
    action('save','保存本工作区项目','Save workspace');
    if(state.snapshot){
      action('history','原始实验信息与趋势分组','Original metadata and groups');
      action('snapshot','导出原项目副本','Export original .tafelproj');
    }
    action('batch','批量导入并分析','Import and analyze');
    action('folder','导入文件夹','Import folder');
    action('publication','经典科研版式与导出','Classic figures and export');
    if(!tafel)action('book','Origin · 完整工程与核验表','Origin · All plots and audit sheets');
    action('compare','多样品叠图','Compare samples');
    action('exports','导出记录','Session exports');
    action('privacy','科研数据隐私','Research privacy');
    action('mcp','AI 接入（MCP）','AI access (MCP)');
    action('guide','帮助与说明','User guide');
    action('report','批量结果','Batch results');
    if(tafel){
      action('legacySave','另存为旧版 .tafelproj','Save as legacy .tafelproj');
      action('trend','趋势分析与分组','Trends and groups');
      action('metadata','实验信息','Experiment details');
      action('presets','拟合参数模板','Fit presets');
      action('rawExcel','按电位区间导出原始数据','Export measurements by range');
      action('tafelOrigin','Origin · 实测与拟合双图','Origin · Measured and fit panels');
    }
    if(tafel||half||full)action('apply','应用当前参数到全部','Apply settings to all');
    action('tiff','TIFF · 600 dpi','TIFF · 600 dpi');
    action('vectorpdf','矢量 PDF','Vector PDF');
    action('pdf','无损位图 PDF · 600 dpi','Raster PDF · 600 dpi');
    action('svg','导出当前图为 SVG','Export chart to SVG');
    action('excel','全部导出 Excel','Export all to Excel');
    bar.insertBefore(actions,importButton);
    const saveExcel=btn('Excel',()=>run('one'));
    const originBtn=btn('Origin',()=>run('origin'));
    const styleBtn=btn(t('绘图','Style'),()=>run('style'));
    const hdBtn=btn('3× PNG',()=>run('hd'));
    saveExcel.title=t('导出当前样品的全部数据','All data for this sample');
    originBtn.title=t('当前曲线导出可编辑工程与预览','Editable current graph and preview');
    hdBtn.title=t('按设定坐标范围导出 3360 × 1950 图片','Export configured axes at 3360 × 1950');
    actions.onchange=()=>{const k=actions.value;actions.value='';run(k);};
    function setBusy(active){
      pending=active;actions.disabled=active;
      for(const node of root.querySelectorAll('.bar,.body'))node.inert=active;
      root.setAttribute('aria-busy',String(active));
    }
    async function run(key){
      if(pending||!key)return;
      const item=current();
      const ready=()=>{if(!item?.data)throw Error(t('请先导入有效数据','Import valid data first'));};
      try{
        if(key==='guide'){LabTools.help(en);return;}
        if(key==='exports'){await LabTools.exportsList(invoke,t);return;}
        if(key==='privacy'){window.openPrivacySettings(en,invoke);return;}
        if(key==='mcp'){await McpSettings.open(en,invoke);return;}
        if(key==='folder'){await pick(true);return;}
        if(key==='metadata'&&tafel){
          if(!item)throw Error(t('请先导入样品','Import a sample first'));
          LabTools.metadata(item,state,t,layout.refresh);return;
        }
        if(key==='presets'&&tafel){
          LabTools.presets(item,t,readOptions,options=>{
            const controls=form.elements;
            controls.area.value=options.area;controls.mode.value=options.auto?'auto':'manual';controls.mode.onchange();
            options.bounds?.forEach((v,i)=>{controls['b'+i].value=v;});
            edited=true;notice(uncommitted);
          },item?.styles?.[0]||{},()=>render(),invoke);return;
        }
        if(key==='compare'){
          if(edited)throw Error(uncommitted);
          if(!state.items.some(i=>!i.error&&i.data?.plots?.[tab]))throw Error(t('请先选择有效样品的曲线页','Select a valid plot first'));
          Comparison.open({state:{items:state.items.filter(i=>!i.error&&(!profile||tab!==0||i.data?.plots[0].series.length))},route,tab,en,invoke,scene,classicLayout:layout.classic});return;
        }
        if(key==='trend'&&tafel){
          if(edited)throw Error(uncommitted);
          if(!state.items.length)throw Error(t('请先导入 Tafel 样品','Import Tafel samples first'));
          await Trend.open(state,en,invoke);
          return;
        }
        if(key==='history'){Advanced.history(state.snapshot,t);return;}
        if(key==='snapshot'){
          setBusy(true);
          const {path,digest}=state.snapshot;
          if(await Advanced.publish(invoke,4,{path,digest}))notice(t('已导出原始项目，不包含当前更改','Original project exported without current edits'));
          return;
        }
        if(key==='batch'){await pick();return;}
        if(key==='report'){
          Advanced.report(state.items,t,i=>{state.active=i;selectSample();},tafel?()=>run('trend'):null);return;
        }
        if(key==='open'){
          setBusy(true);notice(t('正在读取并核对项目…','Checking project…'));
          const next=await Advanced.load(invoke,en,sessions,titles,scene);
          if(next){
            setBusy(false);dispose();open(root,config,next,invoke,back,finish);
          }else notice('');
          return;
        }
        if(key==='apply'){
          if(!item)return;
          const opts=readOptions();
          if(!window.confirm(t('用当前表单参数重新计算全部样品？失败样品将标记为待核验。','Recalculate every sample with the current form settings?')))return;
          await batch(state.items.map(i=>i.path),opts);return;
        }
        if(edited&&key!=='style')throw Error(uncommitted);
        if(key!=='save'&&key!=='excel'&&key!=='legacySave')ready();
        if(key==='publication'){
          if(!item.data.plots[tab])throw Error(t('请先选择曲线页','Select a plot first'));
          Publication.open({state,route,tab,en,invoke,scene});return;
        }
        if(key==='rawExcel'){LabTools.rawExcel(item,en,invoke);return;}
        const base=()=>scene(item.data.plots[tab],route,tab);
        const configured=()=>Advanced.styleScene(base(),item.styles?.[tab]);
        if(key==='style'){
          const index=tab;
          Advanced.edit(base(),item.styles?.[index]||{},t,style=>{
            (item.styles??={})[index]=style;render(index);
          });return;
        }
        setBusy(true);
        notice(t('正在准备文件…','Preparing…'));
        await new Promise(resolve=>setTimeout(resolve,10));
        let saved=false,exportNote='';
        if(key==='legacySave'){
          if(!state.items.length)throw Error(t('请先导入样品','Import samples first'));
          if(!window.confirm(t('旧版 v1 使用统一的绘图区间，不能完整恢复当前选中项、原始跳过行计数及新版绘图样式。文件含测量数据和路径。如需完整原生设置，请另存 .esproj。继续导出？','Legacy v1 shares one plot range. Selection, skipped-row counts and native styling may not transfer. Measurements and paths are included. Save .esproj for full native settings. Continue?'))){notice('');return;}
          saved=await Advanced.publish(invoke,7,{active:state.active,trend:state.trend?TrendData.persist(state):null,
            samples:state.items.map(i=>({sourceCheck:i.data?{path:i.path,revision:i.data.revision}:undefined,
              path:i.embedded?fileName(i.path):i.path,name:fileName(i.path),data:i.data,metadata:i.metadata,options:i.applied||i.options,styles:i.styles,pending:i.pending}))});
        }else if(key==='save'){
          const doc=Advanced.project(route,state);
          if(state.snapshot&&!window.confirm(t('是否附带完整旧项目？包含原路径、实验信息及后续移除的样品。取消则仅保存当前工作区。','Include the original project with paths, metadata and removed samples? Cancel to save only the current workspace.')))delete doc.snapshot;
          saved=await Advanced.publish(invoke,1,doc);
        }else if(key==='excel'||key==='one'){
          const selected=key==='one'?[item]:state.items;
          if(!selected.length||selected.some(i=>!i.data||(i.error&&!(key==='one'&&i.data.params?.preview))))throw Error(t('存在失败项，请先核对或移除。','Resolve failed samples before exporting.'));
          const samples=selected.map(i=>({name:fileName(i.path),data:i.data,metadata:i.metadata,
            options:{...(tafel?{area:1.13,auto:true}:profile?{diameter:12,from:1}:{}),...i.applied}}));
          saved=await Advanced.publish(invoke,2,{samples,en,route});
        }else if(key==='tafelOrigin'&&tafel){
          notice(t('正在生成实测与拟合双图…','Exporting measured and fitted Tafel graphs…'));
          saved=await Advanced.publish(invoke,5,Advanced.tafelOrigin(item,state.active));
        }else if(key==='book'){
          notice(t('正在核对全部图页与仪器记录…','Checking graphs and instrument records…'));
          let selected=item;
          if(profile){
            const hint=profileHints(item.data,en,route);
            const choice=window.prompt(t('指定代表圈，例如 1, 10, 100。留空按衰减起点自动选取最多五圈。','Representative cycles, e.g. 1, 10, 100. Leave blank for up to five automatic cycles.')+
              (hint?'\n'+hint.range:''),item.applied?.cycles?.join(', ')||'');
            if(choice===null){notice('');return;}
            selected=await Representative.forExport(item,choice,invoke,en);
            exportNote=profileHints(selected.data,en,route)?.warning||'';
          }
          const book=await NativeBooks.build({entries:[{item:selected,originSampleIndex:state.active}],route,en,invoke,scene,classicLayout:layout.classic});
          saved=await Advanced.publish(invoke,6,book);
        }else if(key==='origin'){
          notice(t('正在导出 Origin 工程和 PNG…','Exporting Origin project and PNG…'));
          const view=configured();
          if(route==='aurbach')view.ce=item.data.metrics[0][1];
          if(route.startsWith('full_')){
            const details=Publication.fullDetails(item,route,item.data.plots[0],{origin:true});
            const condition=tab===0?details.condition:details.condition.split('\n').filter(x=>x!=='Current (mA)').join('\n');
            view.fullCell={name:item.metadata?.sample_name||fileName(item.path),condition,markers:tab===0?details.notes:[]};
          }
          saved=await Advanced.publish(invoke,3,view,{sampleIndex:state.active,style:item.styles?.[tab]||{}});
        }else if(key==='vectorpdf'){
          if(!item.data.plots[tab])throw Error(t('请先选择曲线图','Select a plot first'));
          saved=await invoke('workspace_save',await exportVectorPdf(configured(),invoke));
        }else if(key==='svg'){
          if(!item.data.plots[tab])throw Error(t('请先选择曲线图','Select a plot first'));
          saved=await invoke('workspace_save',new TextEncoder().encode(EchemVector(configured())));
        }else if(['hd','tiff','pdf'].includes(key)){
          if(!item.data.plots[tab])throw Error(t('请先选择曲线图','Select a plot first'));
          const off=el('canvas'),plot=configured();
          const instance=EchemChart.mount(off,{...plot,exportScale:3});
          try{
            const bytes=key==='hd'?new Uint8Array(await (await new Promise(resolve=>off.toBlob(resolve))).arrayBuffer()):
              await publicationFile(key,off.getContext('2d').getImageData(0,0,off.width,off.height).data,off.width,off.height);
            saved=await invoke('workspace_save',bytes);
          }finally{instance.destroy();}
        }
        notice(saved?[t('已保存','Saved'),exportNote].filter(Boolean).join(' · '):'');
        if(saved&&layout.classic&&['origin','tafelOrigin','book'].includes(key))await LabTools.exportsList(invoke,t,true);
      }catch(e){notice(String(e),true);}
      finally{if(alive)setBusy(false);}
    }
    $('aside h3').append(el('span',t('样品','Samples')),btn(t('移除','Remove'),()=>{
      if(pending||!current())return;
      state.items.splice(state.active,1);state.active=Math.max(0,state.active-1);selectSample();
    }));
    function fields(){
      const item=current(), values=item?.options||{}, params=item?.data?.params||{};
      form.replaceChildren();
      function field(key,label,value,placeholder='',parent=form){
        const l=el('label',label),input=el('input');
        input.name=key;input.value=value??'';input.placeholder=placeholder;input.autocomplete='off';
        if(key!=='cycles'){input.type='number';input.step='any';}
        l.append(input);parent.append(l);return input;
      }
      function cycleField(caption,placeholder){
        const input=field('cycles',caption,values.cycles?.join(', '),placeholder);
        const hints=profileHints(item?.data,en,route);
        if(!hints)return;
        const note=el('span',hints.range,'muted profile-hint');
        note.id='profile-hint';
        if(hints.warning)note.append(el('span',hints.warning));
        input.setAttribute('aria-describedby',note.id);
        input.parentElement.append(note);
      }
      const auto=t('自动识别','Auto');
      if(tafel||half||full||route==='aurbach')form.append(el('h3',tafel?t('拟合参数','Fit parameters'):t('分析参数','Analysis parameters')));
      if(tafel){
        field('area',t('电极面积 (cm²)','Area (cm²)'),values.area??1.13);
        const mode=el('select');mode.name='mode';label(mode,t('拟合选区方式','Fit range selection'));
        mode.add(new Option(t('自动选区','Automatic ranges'),'auto'));
        mode.add(new Option(t('手动选区','Manual ranges'),'manual'));
        mode.value=values.auto===false?'manual':'auto';form.append(mode);
        const bounds=values.bounds||params.bounds||[-.06,-.03,.03,.06];
        for(let i=0;i<4;i+=2){
          const pair=el('div',null,'pair');form.append(pair);
          field('b'+i,i?t('阳极下限 V','Anode min V'):t('阴极下限 V','Cathode min V'),bounds[i],'',pair);
          label(field('b'+(i+1),t('上限 V','Max V'),bounds[i+1],'',pair),i?t('阳极上限 V','Anode upper limit V'):t('阴极上限 V','Cathode upper limit V'));
        }
        mode.onchange=()=>form.querySelectorAll('.pair input').forEach(b=>b.disabled=mode.value==='auto');
        mode.onchange();
        if(item?.data?.plots[0]){
          const selects=el('div',null,'range-pair');
          for(const [i,text] of [[0,t('框选阴极','Cathodic')],[2,t('框选阳极','Anodic')]]){
            const pick=btn(text,()=>{
              const was=pick.classList.contains('armed');
              for(const b of selects.children)b.classList.remove('armed');
              if(was){chart?.selectRange(null);notice(edited?uncommitted:'');return;}
              if(!chart||tab!==0)render(0);
              if(!chart)return;
              pick.classList.add('armed');
              notice(t('在曲线上拖动选择区间，Esc 取消。','Drag over the curve. Esc cancels.'));
              chart.selectRange((lo,hi,error)=>{
                pick.classList.remove('armed');
                if(error){notice(t('选区至少需要三个不同电位。','Select three distinct potentials or more.'),true);return;}
                if(lo==null){notice(edited?uncommitted:'');return;}
                mode.value='manual';mode.onchange();
                form.elements['b'+i].value=lo;form.elements['b'+(i+1)].value=hi;
                edited=true;notice(uncommitted);
              });
            });
            selects.append(pick);
          }
          form.append(selects);
        }
      }
      if(route==='aurbach')field('area',t('归一化面积 (cm²，可选)','Area (cm², optional)'),values.area);
      if(half){
        field('activation',t('活化圈数','Activation cycles'),values.activation,params.activation??auto);
        const diam=field('diameter',t('极片直径 (mm)','Diameter (mm)'),values.diameter??12);
        const area=el('span','','muted');form.append(area);
        diam.oninput=()=>{area.textContent=t('电极面积 ','Area ')+(diam.valueAsNumber>0?fmt(Math.PI*(diam.valueAsNumber/20)**2):'—')+' cm²';};diam.oninput();
        if(profile){
          cycleField(t('指定绘图圈号','Plot cycles'),t('如 1, 10, 100；留空绘制区间内所有圈','1, 10, 100 or blank for all'));

          const pair=el('div',null,'pair');form.append(pair);
          field('from',t('起始圈','From'),values.from,1,pair);
          field('to',t('末圈','Through'),values.to,t('全部','All'),pair);
        }
      }
      if(full){
        field('mass',t('活性物质质量 (mg)','Active mass (mg)'),values.mass,params.mass??auto);
        field('loading',t('正极载量 (mg/cm²，可选)','Cathode loading (mg/cm²)'),values.loading);
        field('formation',t('化成圈数','Formation cycles'),values.formation,params.formation??auto);
        cycleField(t('充放电选圈','Profile cycles'),params.cycles?.join(', ')||auto);
      }
      if(form.children.length){
        const submit=el('button',t('应用参数','Apply'),'primary');submit.type='submit';form.append(submit);
        for(const c of form.elements)c.disabled=c.disabled||!item||pending||item.pending?.hasData===false;
      }
      form.append(el('span',format,'format'));
    }
    function readOptions(){
      const opts={},get=k=>form.elements.namedItem(k);
      for(const k of ['mass','area','loading','diameter','activation','formation','from','to']){
        const e=get(k);
        if(!e)continue;
        if(e.value===''&&(!['diameter','area'].includes(k)||route==='aurbach'))continue;
        const v=e.valueAsNumber;
        if(!Number.isFinite(v)||(['mass','area','loading','diameter'].includes(k)?v<=0:(!Number.isSafeInteger(v)||v<(k==='from'||k==='to'?1:0))))throw Error(t('请检查参数的单位和取值范围。','Check units and parameter ranges.'));
        opts[k]=v;
      }
      if(get('cycles')?.value.trim()){
        opts.cycles=get('cycles').value.trim().split(/[,，\s]+/).map(Number);
        if(!opts.cycles.every(n=>Number.isSafeInteger(n)&&n>0))throw Error(t('请用逗号分隔正整数圈号。','Enter positive cycle numbers separated by commas.'));
      }
      if(tafel){
        opts.auto=get('mode').value==='auto';
        if(!opts.auto)opts.bounds=[0,1,2,3].map(i=>get('b'+i).valueAsNumber);
        if(opts.bounds&&!opts.bounds.every(Number.isFinite))throw Error(t('请填写四个电位边界。','Enter all four range limits.'));
      }
      return opts;
    }
    const uncommitted=t('参数有修改，请先应用参数再保存或导出。','Apply the changed parameters before saving or exporting.');
    form.oninput=()=>{edited=true;notice(uncommitted);};
    form.onsubmit=e=>{
      e.preventDefault();if(pending||!current())return;
      try{current().options=readOptions();return batch([current().path]);}catch(err){notice(String(err),true);}
    };
    function choose(index){
      if(pending||deciding||index===state.active||!state.items[index])return;
      if(edited&&!window.confirm(t('切换样品将放弃尚未应用的参数，继续吗？','Discard unapplied parameters and switch samples?')))return;
      const previous=tab;
      state.active=index;selectSample(layout.classic?previous:0);
    }
    function selectSample(preferred=0){
      edited=false;
      list.replaceChildren();
      $('aside h3 span').textContent=t('样品','Samples')+'  ·  '+state.items.length;
      $('aside h3 button').disabled=pending||!current();
      importButton.disabled=pending;
      if(!current())list.append(el('span',t('尚未导入','No samples'),'muted'));
      state.items.forEach((item,i)=>{
        const b=btn(fileName(item.path),()=>{choose(i);list.querySelector('.selected')?.focus();},[i===state.active?'selected':'',item.error?'bad':''].join(' '));
        b.title=item.path;b.setAttribute('aria-pressed',String(i===state.active));
        if(item.error)b.prepend(el('span','! ','warning'));
        list.append(b);
      });
      fields();
      const item=current(),data=item?.data;
      render(data&&preferred<data.plots.length+data.tables.length?preferred:0);
      layout.refresh();
      const params=data?.params;
      const showOmissions=params?.omitted?.length&&!params.profileRanges;
      notice(item?.error||showOmissions&&t('缺少完整曲线：','Missing curves: ')+params.omitted.join(', ')||' ',!!item?.error);
    }
    function render(index=0){
      root.classList.remove('focus-plot-mode');chart?.destroy();chart=null;canvas=null;tab=0;result.replaceChildren();
      const item=current(), data=item?.data;
      saveCSV.disabled=savePNG.disabled=!data||pending;
      if(!data){
        const empty=el('div',null,'empty');
        empty.innerHTML='<svg viewBox="0 0 124 60"><path d="M2 48H122M2 30H122M2 12H122" fill="none" stroke="#d8e8e7" stroke-dasharray="4 4"/><path d="M3 46C19 47 26 38 33 23S50 8 59 30S74 45 82 26 92 8 103 18L121 10" fill="none" stroke="#12867d" stroke-width="2.4"/></svg>';
        empty.append(el('strong',pending?t('正在分析…','Analyzing…'):title),el('div',item?.error||t('拖入文件，或选择本地数据','Drop files here or select local data'),item?.error?'error':'muted'));
        if(!pending)empty.append(btn(t('选择文件','Choose files'),pick,'primary'));
        result.append(empty);return;
      }
      if(data.metrics?.length){
        const metrics=el('div',null,'metrics');
        for(const [name,value,unit] of data.metrics){
          const m=el('div',name,'metric'),v=el('b',fmt(value));v.title=String(value??'');
          v.append(el('small',' '+unit));m.append(v);metrics.append(m);
        }
        if(tafel&&data.skipped){
          const [zero,nonfinite,malformed]=data.skipped;
          const k=el('div',t('跳过记录','Skipped rows'),'metric');
          k.append(el('b',String(zero+nonfinite+malformed)));
          k.title=t('零电流 / 非有限值 / 格式错误','Zero / non-finite / malformed')+' · '+data.skipped.join(' / ');metrics.append(k);
        }
        result.append(metrics);
      }
      const panel=el('div',null,'panel'),tabs=el('div',null,'tabs'),view=el('div',null,'view'),bottom=el('div',null,'bottom');
      const tools=el('div',null,'tools'),exports=el('div',null,'exports');
      exports.append(styleBtn,saveCSV,saveExcel,originBtn,savePNG,hdBtn);tools.append(tabs,exports);
      panel.append(tools,view,bottom);result.append(panel);
      const pages=data.plots.concat(data.tables);
      function activate(i){
        for(const b of form.querySelectorAll('.range-pair button'))b.classList.remove('armed');
        chart?.destroy();chart=null;canvas=null;tab=i;
        root.classList.remove('focus-plot-mode');
        view.replaceChildren();bottom.replaceChildren();view.scrollTop=0;
        [...tabs.children].forEach((b,k)=>{b.classList.toggle('on',i===k);b.setAttribute('aria-pressed',String(i===k));});
        const page=pages[i];savePNG.disabled=i>=data.plots.length;
        styleBtn.hidden=hdBtn.hidden=originBtn.hidden=savePNG.disabled;
        if(i<data.plots.length){
          canvas=el('canvas');canvas.setAttribute('role','img');
          label(canvas,[page.title,page.xlabel,page.ylabel,page.rightLabel].filter(Boolean).join(' · '));
          canvas.removeAttribute('title');view.append(canvas);
          const out=el('output');out.textContent=t('滚轮缩放 · 拖动平移 · 双击重置','Scroll to zoom · Drag to pan · Double-click to reset');
          const hint=out.textContent;
          bottom.append(out,label(btn('−',()=>chart.zoom(1.35)),t('缩小','Zoom out')),label(btn('+',()=>chart.zoom(.75)),t('放大','Zoom in')),btn(t('重置','Reset'),()=>chart.reset()));
          const focusPlot=btn(t('放大图窗','Expand plot'),()=>{
            const expanded=root.classList.toggle('focus-plot-mode');
            focusPlot.textContent=expanded?t('退出放大','Restore plot'):t('放大图窗','Expand plot');
            focusPlot.setAttribute('aria-pressed',String(expanded));
          },'focus-plot');
          bottom.append(focusPlot);
          const draw=p=>{
            chart?.destroy();
            chart=EchemChart.mount(canvas,Advanced.styleScene(scene(p,route,i),item.styles?.[i]),s=>out.textContent=s||hint);
          };
          draw(page);
          if(profile&&i===0){
            const cycles=new Set(page.series.map(s=>s.cycle).filter(Number.isSafeInteger));
            if(cycles.size){
              const focus=el('select',null,'cycle-control');
              focus.add(new Option(t('全部循环','All cycles'),''));
              for(const n of cycles)focus.add(new Option(t('第 ','Cycle ')+n+(en?'':' 圈'),String(n)));
              focus.onchange=()=>{
                draw(focus.value?{...page,series:page.series.filter(s=>s.cycle===+focus.value).map((s,j)=>({...s,label:page.series[j]?.label||s.label}))}:page);
                notice(focus.value?t('当前仅预览选圈。CSV 和论文输出保留全部范围。','Preview only. CSV and paper exports retain all cycles.'):'');
              };
              bottom.prepend(focus);
            }
          }
        }else{
          let pageIndex=0;
          function drawTable(){
            view.replaceChildren();bottom.replaceChildren();view.scrollTop=0;
            const table=el('table'),header=el('tr');table.setAttribute('aria-label',page.title);
            page.headers.forEach(h=>header.append(el('th',h)));table.append(header);
            const n=page.rows.length,offset=pageIndex*100;
            for(const row of page.rows.slice(offset,offset+100)){
              const tr=el('tr');
              for(const value of row){const cell=el('td',fmt(value));cell.title=String(value??'');tr.append(cell);}
              table.append(tr);
            }
            view.append(table);
            const prev=btn('‹',()=>{pageIndex--;drawTable();}),next=btn('›',()=>{pageIndex++;drawTable();});
            prev.disabled=pageIndex===0;next.disabled=offset+100>=n;
            bottom.append(el('output',(n?offset+1:0)+' – '+Math.min(n,offset+100)+' / '+n),prev,next);
          }
          drawTable();
        }
      }
      pages.forEach((p,i)=>tabs.append(btn(p.title,()=>activate(i))));
      if(profile&&!data.plots[0].series.length){
        tabs.children[0].disabled=true;
        tabs.children[0].title=t('没有可绘制的选圈，请调整圈号','No selected profiles available. Adjust the cycle numbers.');
        if(index===0)index=1;
      }
      activate(index);
    }
    async function batch(paths,options,restoreSelection=true,quiet=false){
      if(!alive||pending||!paths.length||document.querySelector('dialog[open]'))return;
      const unique=[...new Set(paths)],old=state.active;
      setBusy(true);
      try{
        let index=0;
        for(const path of unique){
          let item=state.items.find(i=>i.path===path);
          if(!item){
            const preset=tafel&&!options&&!config.probe?LabTools.defaultPreset():null;
            item={path,options:preset?.options||{},styles:preset?.style?{0:preset.style}:config.publication?.[route]?{0:{publication:true}}:{}};
            state.items.push(item);
          }
          if(item.pending?.hasData===false)continue;
          if(options)item.options={...options};
          state.active=state.items.indexOf(item);
          notice((++index)+' / '+unique.length+' · '+fileName(path));
          try{
            const buffer=await invoke('workspace_analyze',{route,path,options:item.options,en});
            item.data=JSON.parse(new TextDecoder().decode(buffer));Advanced.restoreSkipped(item.data,item.importSkipped);item.applied={...item.options};item.error='';
            delete item.pending;delete item.revision;
          }catch(error){
            item.data=null;item.error=String(error);
            if(tafel){
              delete item.pending;delete item.revision;
              try{
                const raw=await invoke('workspace_analyze',{route:'tafel_preview',path,options:item.options,en});
                item.data=JSON.parse(new TextDecoder().decode(raw));Advanced.restoreSkipped(item.data,item.importSkipped);item.applied={...item.options};item.revision=item.data.revision;
                item.pending={status:'拟合失败',error:item.error.slice(0,10000),hasData:true};
              }catch{item.data=null;}
            }
          }
        }
        if(options&&restoreSelection)state.active=old;
      }finally{setBusy(false);if(alive)selectSample();}
      if(alive&&(full||profile)&&options?.cycles&&unique.length>1&&!current()?.error){
        const count=state.items.filter(i=>i.data?.params?.omitted?.length).length;
        if(count)notice(t(count+' 个样品跳过了部分或全部选圈，请在选圈框下查看。',
          'Skipped unavailable cycles for '+count+' sample(s). Check the cycle field for details.'));
      }
      if(unique.length>1&&!config.probe&&!quiet&&!layout.classic)Advanced.report(state.items,t,i=>{state.active=i;selectSample();},tafel?()=>run('trend'):null);
    }
    async function add(paths,options,quiet=false){await batch(paths,options,false,quiet);}
    async function receive(paths){
      if(!alive||pending||deciding||!paths.length||document.querySelector('dialog[open]'))return;
      deciding=true;
      try{
        const {sets,project}=await Intake.prepare(invoke,paths,route,en,titles);
        if(!alive)return;
        if(project){
          const next=await Advanced.load(invoke,en,sessions,titles,scene,project);
          if(next){dispose();open(root,config,next,invoke,back,finish);}
          return;
        }
        for(const set of sets)await add(set.paths,set.options,sets.length>1);
        if(sets.length>1&&!config.probe)await run('report');
      }catch(e){notice(String(e),true);}finally{deciding=false;}
    }
    async function pick(folder=false){
      if(pending)return;
      try{await receive(await invoke(folder===true?'native_folder':'desktop_pick',{en}));}catch(e){notice(String(e),true);}
    }
    async function save(kind){
      if(!current()?.data||pending)return;
      if(edited){notice(uncommitted,true);return;}
      try{
        const bytes=kind==='csv'?csv(current().data,tab):new Uint8Array(await (await new Promise(resolve=>canvas.toBlob(resolve))).arrayBuffer());
        if(await invoke('workspace_save',bytes))notice(t('已保存','Saved'));
      }catch(e){notice(String(e),true);}
    }
    function key(e){if(document.querySelector('dialog[open]')||pending)return;if(e.key==='Escape'&&root.classList.contains('focus-plot-mode')){result.querySelector('.focus-plot')?.click();return;}layout.shortcut(e);if(e.ctrlKey&&e.key.toLowerCase()==='s'){e.preventDefault();run('save');return;}if(e.ctrlKey&&e.key.toLowerCase()==='o'){e.preventDefault();pick();}}
    document.addEventListener('keydown',key);
    window.receiveDrop=paths=>{
      document.body.classList.remove('dragging');
      if(!document.querySelector('dialog[open]'))receive(paths);
    };
    const layout=LabLayout.bind({root,route,state,config,t,run,choose,el,btn,fmt,icon});
    selectSample();
    if(!config.standalone)importButton.focus();
    return {route,add,dispose,run,async probe(){
      const layoutCheck=layout.probe();
      if((profile||full)&&current()?.data?.params?.profileRanges?.length){
        const original=current(),ranges=original.data.params.profileRanges;
        const first=ranges[0][0],last=ranges.at(-1)[1],outside=last+1;
        const copy={...original};
        state.items[state.active]=copy;
        try{
          const input=()=>form.elements.namedItem('cycles');
          if(!form.querySelector('.profile-hint')?.textContent.includes(String(last)))throw Error('Missing cycle range');
          for(const mixed of [true,false]){
            input().value=mixed?[first,outside].join(', '):String(outside);
            await form.onsubmit({preventDefault(){}});
            const p=copy.data?.params;
            if(copy.error||p?.omitted?.join()!==String(outside)||p.cycles.join()!==(mixed?String(first):'')||
               !form.querySelector('.profile-hint>span')?.textContent.includes(String(outside))||
               JSON.stringify(copy.data.metrics)!==JSON.stringify(original.data.metrics)||
               tab!==(profile&&!mixed?1:0)||!chart)throw Error('Profile selection did not retain the analysis');
          }
          layoutCheck.profileSelection=true;
        }finally{state.items[state.active]=original;selectSample();}
      }
      if(tafel&&current()?.data&&!current().pending){
        const item=current(),copy={...item,metadata:{...item.metadata},trend:item.trend&&{...item.trend}};
        const wasClassic=layout.classic;
        const toggle=root.querySelector('.layout-switch');
        if(!wasClassic)toggle.click();
        const query=root.querySelector('.sample-search');
        const prior=state.items[state.active];
        state.items[state.active]=copy;
        try{
          const editor=LabTools.metadata(copy,state,t,layout.refresh);
          query.value='layout-test-013';query.oninput();
          if(root.querySelector('.record-grid tbody tr'))throw Error('Unexpected filter match');
          editor.form.elements.sample_name.value=query.value;
          editor.form.requestSubmit();
          const name=root.querySelector('.record-grid tbody button')?.textContent;
          if(name!==query.value||root.querySelector('.selection-detail strong')?.textContent!==name)
            throw Error('Metadata edit did not update the classic table');
          layoutCheck.metadata=true;
        }finally{
          state.items[state.active]=prior;query.value='';layout.refresh();
          if(!wasClassic)toggle.click();
        }
      }
      const previousFocus=!!chart;
      if(previousFocus){
        const control=result.querySelector('.focus-plot');
        if(!control)throw Error('Missing plot controls');
        const originalChart=chart;
        control.click();if(!root.classList.contains('focus-plot-mode'))throw Error('Missing focus view');
        control.click();if(originalChart!==chart)throw Error('Focus discarded chart');
      }
      const failed=state.items.filter(i=>i.error).length;
      if(failed&&state.items.every(i=>!i.error||i.pending)){
        const pending=state.items.map(i=>i.pending||null);
        for(const item of state.items){
          if(item.pending&&(item.pending.hasData!==!!item.data||item.data?.metrics.length))throw Error('Invalid pending fit');
        }
        await Advanced.publish(invoke,1,Advanced.project(route,state));
        const restored=new Map();await Advanced.load(invoke,en,restored,titles,scene);
        const next=restored.get(route).items;
        const projectMatch=next.length===state.items.length&&next.every((item,i)=>
          JSON.stringify(item.pending)===JSON.stringify(state.items[i].pending)&&
          JSON.stringify(item.data?.tables)===JSON.stringify(state.items[i].data?.tables));
        return {pending,failed,projectMatch,layoutCheck,tableRows:next.map(i=>i.data?.tables[0]?.rows.length??0)};
      }
      if(failed)return {failed,succeeded:state.items.length-failed,error:state.items.find(i=>i.error).error};
      let trendCheck,compareCheck,selectionCheck;
      if(tafel&&current()?.data){
        const range=form.querySelector('.range-pair button');
        if(!range)throw Error('Missing range selector');
        const before=readOptions();
        range.click();
        const rect=canvas.getBoundingClientRect();
        const simulate=(type,x)=>canvas.dispatchEvent(new PointerEvent(type,{pointerId:0,clientX:rect.left+x*rect.width,clientY:rect.top+rect.height*.5}));
        simulate('pointerdown',.76);simulate('pointermove',.12);simulate('pointerup',.12);
        selectionCheck=form.elements.mode.value==='manual'&&+form.elements.b0.value<+form.elements.b1.value&&edited;
        if(!selectionCheck)throw Error('Range selection failed');
        fields();edited=false;notice('');
        if(JSON.stringify(before)!==JSON.stringify(readOptions()))throw Error('Selection modified fit');
      }
      if(state.items.length>1){
        const check=Comparison.open({state,route,tab:0,en,invoke,scene});
        try{
          if(!check.scene||!check.dialog.querySelector('canvas')||!EchemVector(check.scene).includes('<svg'))throw Error('Comparison render failed');
          compareCheck={series:check.scene.series.length,points:check.scene.series.map(s=>s.x.length),width:check.dialog.querySelector('canvas').width};
        }finally{check.dialog.close();}
      }
      if(tafel){
        const test=await Trend.open(state,en,invoke);
        try{
          const {dialog,analysis,plot,last}=test;
          if(!analysis)throw Error(dialog.querySelector('output').textContent);
          const chartImage=dialog.querySelector('canvas');
          const chartData=chartImage.toDataURL();
          const overflow=dialog.scrollWidth>dialog.clientWidth+1 || dialog.scrollHeight>dialog.clientHeight+1;
          const trendSvg=EchemVector(plot);
          const trendPdf=await exportVectorPdf(plot,invoke);
          if(trendPdf.length<1000||!trendSvg.includes('<circle'))throw Error('Trend export failed');
          dialog.querySelector('[data-view="samples"]').click();
          const samples=dialog.querySelectorAll('tbody tr').length;
          dialog.querySelector('[data-view="summary"]').click();
          const summaries=dialog.querySelectorAll('table:first-of-type tbody tr').length;
          if(!samples||summaries!==analysis.summaries.length)throw Error('Trend view mismatch');
          trendCheck={samples,summaries,included:analysis.included.length,excluded:analysis.excluded.length,
            baseline:last.baseline_key,groups:analysis.summaries.map(s=>s.group),
            vectorBytes:trendPdf.length,overflow,image:chartData};
        }finally{test.dialog.close();}
      }
      await Advanced.publish(invoke,1,Advanced.project(route,state));
      const restored=new Map();
      await Advanced.load(invoke,en,restored,titles,scene);
      if(tafel){
        const before=TrendData.persist(state),after=TrendData.persist(restored.get(route));
        if(JSON.stringify(before)!==JSON.stringify(after))throw Error('Trend project mismatch');
      }
      if(state.snapshot){
        const next=restored.get(route).snapshot;
        if(next?.digest!==state.snapshot.digest||JSON.stringify(next.trend)!==JSON.stringify(state.snapshot.trend)||JSON.stringify(next.rows)!==JSON.stringify(state.snapshot.rows))throw Error('Legacy snapshot mismatch');
        await Advanced.publish(invoke,4,{path:next.path,digest:next.digest});
      }
      const projectMatch=restored.get(route).items.every((r,n)=>{
        const original=state.items[n].data;
        if(JSON.stringify(r.styles)!==JSON.stringify(state.items[n].styles||{}))return false;
        return ['metrics','plots','tables','params'].every(key=>JSON.stringify(r.data[key])===JSON.stringify(original[key]));
      });
      if(tafel)await Advanced.publish(invoke,2,{route,en,samples:state.items.map(i=>({name:fileName(i.path),data:i.data,options:i.applied}))});
      const item=current();if(!item?.data)return {error:item?.error||'No sample'};
      let captured;
      const testInvoke=async(command,arg)=>{if(command==='workspace_save'){captured=arg;return true;}return invoke(command,arg);};
      const publication=Publication.open({state,route,tab:0,en,invoke:testInvoke,scene});
      let figureCheck;
      try{
        const p=publication.scene;
        if(!p)throw Error(publication.dialog.querySelector('.pub-status').textContent||'Missing paper layout');
        const svg=EchemVector(p);
        if(!svg.includes('<svg')||!publication.dialog.querySelector('canvas')?.width)throw Error('Missing classic graphic');
        figureCheck={width:p.width,height:p.height,points:p.series.map(s=>s.x.length),limits:p.limits,svg:svg.length};
        figureCheck.image=publication.dialog.querySelector('canvas').toDataURL();
        if(route==='tafel'){
          if(!await publication.save()||!captured||captured[0]!==137)throw Error('Missing publication PNG');
          const view=new DataView(captured.buffer,captured.byteOffset,captured.byteLength);
          figureCheck.png=[view.getUint32(16),view.getUint32(20),view.getUint32(41)];
          if(figureCheck.png.join()!=='3600,2700,23622')throw Error('Publication PNG size or resolution mismatch');
          if(!await invoke('workspace_save',captured))throw Error('Probe PNG was not saved');
          const previewDialog=await LabTools.exportsList(invoke,t,true);
          try{
            const img=previewDialog.querySelector('.preview-pad img');
            if(!img||img.naturalWidth!==3600||img.naturalHeight!==2700)throw Error('Export preview unavailable');
            const buttons=previewDialog.querySelectorAll('.preview-actions button');
            buttons[2].click();
            if(img.style.width!=='3600px')throw Error('Preview scale mismatch');
            buttons[3].click();figureCheck.preview=img.naturalWidth;
          }finally{previewDialog.close();}
          const doc=await exportVectorPdf(p,invoke);
          if(doc.length<1000)throw Error('Missing publication PDF');
          figureCheck.pdf=doc.length;
          const preview=publication.dialog.querySelector('canvas'),rect=preview.getBoundingClientRect();
          preview.dispatchEvent(new WheelEvent('wheel',{deltaY:-1,clientX:rect.left+rect.width/2,clientY:rect.top+rect.height/2}));
          const zoomed=publication.scene;
          publication.dialog.querySelector('.pub-tools select').value='svg';
          if(zoomed.limits[0]===p.limits[0]||zoomed.series!==p.series||!await publication.save())throw Error('Publication zoom did not apply');
          const exported=new TextDecoder().decode(captured);
          if(exported===svg||exported!==EchemVector(zoomed))throw Error('Publication viewport mismatch');
          preview.dispatchEvent(new MouseEvent('dblclick'));
          if(EchemVector(publication.scene)!==svg)throw Error('Publication reset mismatch');
          figureCheck.zoomExport=true;
        }
      }finally{publication.dialog.close();}
      if(['long_ce','cycle_profiles','aurbach'].includes(route)){
        const candidate=route==='cycle_profiles'?Representative.select(item,item.applied?.cycles?.join(', ')||''):item;
        const detail=await NativeBooks.build({entries:[{item:candidate}],route,en,invoke,scene});
        figureCheck.sheets=detail.samples[0].audit.map(t=>[t.title,t.rows.length]);
        figureCheck.graphs=detail.plots.length;
      }
      const dimensions=[canvas.width,canvas.height,canvas.clientWidth,canvas.clientHeight];
      const initial=canvas.toDataURL();chart.zoom(.5);const changed=canvas.toDataURL()!==initial;chart.reset();
      const paperCanvas=el('canvas');
      const paper=Advanced.styleScene(scene(item.data.plots[0],route,0),{publication:true});
      const paperChart=EchemChart.mount(paperCanvas,{...paper,exportScale:3});
      const paperSize=[paperCanvas.width,paperCanvas.height];
      if(tafel){
        const {width,height}=paperCanvas;
        const rgba=paperCanvas.getContext('2d').getImageData(0,0,width,height).data;
        for(const kind of ['tiff','pdf']){
          const encoded=await publicationFile(kind,rgba,width,height);
          if(encoded.length<1024||encoded[0]!== (kind==='pdf'?37:73))throw Error('Print encoding failed');
        }
      }
      paperChart.destroy();
      const svg=EchemVector(paper);
      const xml=new DOMParser().parseFromString(svg,'image/svg+xml');
      if(xml.querySelector('parsererror')||!xml.querySelector('text')||!xml.querySelector('path,circle'))throw Error('Invalid vector plot');
      return {projectMatch,paperSize,layoutCheck,figureCheck,trendCheck,compareCheck,selectionCheck,dimensions:[...dimensions,canvas.width,canvas.height],metrics:item.data.metrics,plots:item.data.plots.map(p=>p.series.length),tables:item.data.tables.map(p=>p.rows.length),
        restored:initial===canvas.toDataURL(),changed,csv:csv(item.data,tab).length,image:initial};
    }};
  }
  function records(en){
    return Array.from(sessions,([route,state])=>state.items.map(i=>[fileName(i.path),i.path,titles[route][+en],
      i.error?(en?'Check input':'待核验'):(en?'Analyzed':'已分析'),route])).flat();
  }
  function select(route,path){
    const state=sessions.get(route);if(!state)return;
    const index=state.items.findIndex(i=>i.path===path);if(index>=0)state.active=index;
  }
  window.NativeLab={open,titles,scene,csv,profileHints,records,select,load:(invoke,en,path)=>Advanced.load(invoke,en,sessions,titles,scene,path)};
})();

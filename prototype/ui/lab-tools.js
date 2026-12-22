'use strict';
(function(root){
  const el=(tag,text,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e;};
  const button=(label,fn)=>{const b=el('button',label);b.type='button';b.onclick=fn;return b;};
  function box(title,t){
    const d=el('dialog',null,'advanced lab-options');
    d.append(el('h2',title));
    d.addEventListener('close',()=>d.remove(),{once:true});
    document.body.append(d);d.showModal();
    const actions=el('div',null,'actions');
    actions.append(button(t('关闭','Close'),()=>d.close()));
    return {d,actions};
  }
  function help(en){
    const t=(a,b)=>en?b:a;
    const {d,actions}=box(t('使用说明','User guide'),t);
    const notes=[
      ['文件与文件夹','Files and folders','Ctrl+O 选择文件。也可以拖入整个文件夹，核对每组数据的分析方法。仅扫描所选目录及其子目录，不跟随目录链接。','Use Ctrl+O, or drop a folder and review each group. Only the selected folders and their subfolders are scanned. Directory links are skipped.'],
      ['Tafel 拟合','Tafel fitting','CHI 文本请使用 Potential/V 和 Current/A。由原始电流计算 log₁₀(|I| × 1000 / S)，面积 S 的单位为 cm²。手动选区每侧至少覆盖三个不同电位，修改后点「应用参数」。原始点可单独导出。','Use CHI Potential/V and Current/A. The ordinate is log₁₀(|I| × 1000 / S), where S is in cm². Use three or more distinct potentials per fit and apply the edited parameters. Raw points can be exported separately.'],
      ['Aurbach 与长循环 CE','Aurbach and cycling CE','Aurbach 读取 NDAX。长循环还支持蓝电 CEX、CSV 和 XLSX 循环汇总表。充电按剥离，放电按沉积。汇总表缺少工步，必须确认活化圈数。无法核验的效率显示为空值。','Aurbach accepts NDAX. Long cycling also supports LAND CEX, CSV and XLSX summaries. Charge means stripping and discharge means plating. Confirm activation cycles for summary files. Unverified efficiencies remain blank.'],
      ['充放电与过电位','Cycle profiles and overpotential','逐圈分析需要原始采样点。以各工步首条容量为零点，按极片面积换算面容量。缺失曲线请查循环记录和过电位表。','Profiles require raw observations. Capacity is measured from the start of each step and normalized by electrode area. Check the cycle and overpotential tables for unavailable curves.'],
      ['对称与全电池','Symmetric and full cells','对称电池先查看全时长电压，再核对极化与阶段统计。全电池请核对活性物质质量（mg）、化成圈数和代表圈，避免以总极片质量代替活性物质量。','Review the entire symmetric voltage trace, then check polarization and stage statistics. Verify active mass in mg, formation cycles and selected cycles for full cells.'],
      ['项目和导出','Projects and exports','Ctrl+S 保存当前方法。项目会包含实验数据。打开 .tafelproj 只读取内嵌数据，待计算样品不会自动纳入拟合。可在「项目与批量」中叠图、导出或查看原始记录。Origin 导出需要本机 Origin。','Ctrl+S saves the current method with embedded measurements. Legacy projects use only stored data. Pending fits stay pending. See Projects & batch for comparisons, outputs and history. Origin exports need a local Origin installation.']
    ];
    for(const [h,H,p,P] of notes){
      const details=el('details');details.append(el('summary',t(h,H)),el('p',t(p,P)));d.append(details);
    }
    d.querySelector('details').open=true;d.append(actions);return d;
  }
  async function exportsList(invoke,t,previewOnly=false){
    const paths=await invoke('native_exports'),images=paths.filter(p=>/\.png$/i.test(p));
    const {d,actions}=box(t('本次会话的导出记录','Session exports'),t);
    if(images.length){
      d.classList.add('export-preview');
      const controls=el('div',null,'preview-actions'),pick=el('select'),pad=el('div',null,'preview-pad');
      pick.setAttribute('aria-label',t('选择预览图','Select preview'));
      images.forEach((path,i)=>pick.add(new Option((i+1)+' · '+path.split(/[\\/]/).pop(),String(i))));
      let seq=0,image=null,scale=null;
      const fit=button(t('适合窗口','Fit'),()=>zoom(null)),natural=button('1:1',()=>zoom(1));
      function zoom(value){
        if(!image)return;
        scale=value==null?null:Math.min(8,Math.max(.04,value));
        image.style.width=scale==null?'':Math.round(image.naturalWidth*scale)+'px';
        image.classList.toggle('actual',scale!==null);
        fit.setAttribute('aria-pressed',String(scale===null));natural.setAttribute('aria-pressed',String(scale===1));
      }
      function change(factor){if(image)zoom((scale??Math.min(pad.clientWidth/image.naturalWidth,pad.clientHeight/image.naturalHeight))*factor);}
      async function load(){
        const ticket=++seq,path=images[+pick.value];pick.title=path;
        pad.replaceChildren(el('span',t('正在读取预览…','Loading preview…')));image=null;
        try{
          const bytes=await invoke('native_preview',{path});
          if(!d.open||ticket!==seq)return;
          const src=await new Promise((resolve,reject)=>{
            const reader=new FileReader();reader.onload=()=>resolve(reader.result);
            reader.onerror=()=>reject(reader.error);reader.readAsDataURL(new Blob([bytes],{type:'image/png'}));
          });
          const img=new Image();img.alt=pick.selectedOptions[0].textContent;img.src=src;await img.decode();
          if(!d.open||ticket!==seq)return;
          image=img;pad.replaceChildren(img);zoom(null);
          img.ondblclick=()=>zoom(scale==null?1:null);
        }catch(e){if(d.open&&ticket===seq)pad.replaceChildren(el('span',t('无法读取这张图片。','Cannot load this preview. ')+String(e)));}
      }
      pick.onchange=load;
      controls.append(pick,button('−',()=>change(.8)),button('+',()=>change(1.25)),natural,fit);
      d.append(controls,pad);
      d.addEventListener('close',()=>{seq++;pad.replaceChildren();image=null;},{once:true});
      await load();
    }
    if(!paths.length)d.append(el('p',t('本次会话尚未保存文件。','No files saved in this session.')));
    if(paths.length){
      const history=el('details');history.open=!images.length&&!previewOnly;
      history.append(el('summary',t('导出路径','Export paths')+' · '+paths.length));
      for(const p of paths)history.append(el('div',p,'file-entry'));
      d.append(history);
    }
    d.append(actions);return d;
  }
  function metadata(item,state,t,updated){
    const {d,actions}=box(t('实验信息','Experiment details'),t);
    const form=el('form'),index=item.trend?.legacyIndex;
    const previous=item.metadata||(index===-1?state.snapshot?.single:state.snapshot?.rows?.[index])?.metadata||{};
    for(const [key,zh,english] of [['sample_name','样品名称','Sample name'],['experiment_date','实验日期','Experiment date'],['reference_electrode','参比电极','Reference electrode'],['test_conditions','测试条件','Test conditions'],['notes','备注','Notes']]){
      const label=el('label',t(zh,english)),input=el(key==='notes'||key==='test_conditions'?'textarea':'input');
      input.name=key;input.maxLength=10000;input.value=previous[key]??'';label.append(input);form.append(label);
    }
    actions.append(el('button',t('保存到当前样品','Apply to sample'),'primary'));form.append(actions);d.append(form);
    form.onsubmit=e=>{e.preventDefault();const old=item.metadata?.sample_name||item.path.split(/[\\/]/).pop();
      item.metadata=Object.fromEntries(new FormData(form));
      if(item.trend&&item.trend.label===old)item.trend.label=item.metadata.sample_name||item.path.split(/[\\/]/).pop();
      d.close();updated?.();
    };
    return {dialog:d,form};
  }
  const defaultKey='echemspan.default-fit.v1';
  function defaultPreset(){
    const label=localStorage.getItem(defaultKey);
    if(!label)return null;
    const rows=JSON.parse(localStorage.getItem('echemspan.fit-presets.v1')||'[]');
    const p=rows.find(row=>row.name===label);
    if(!p)return null;
    const o=p.options;
    if(!o||!Number.isFinite(o.area)||o.area<=0||typeof o.auto!=='boolean'||
      (!o.auto&&(!Array.isArray(o.bounds)||o.bounds.length!==4||!o.bounds.every(Number.isFinite))))
      throw Error('Invalid default preset / 默认模板损坏，请取消默认设置');
    return p;
  }
  function presets(item,t,read,apply,style,redraw,invoke){
    const key='echemspan.fit-presets.v1';
    const values=JSON.parse(localStorage.getItem(key)||'[]');
    const {d,actions}=box(t('Tafel 参数模板','Tafel presets'),t);
    const form=el('form'),name=el('input'),list=el('select'),error=el('p','','error');
    name.placeholder=t('新模板名称','New preset name');name.maxLength=80;
    const sync=()=>{list.replaceChildren(...values.map((p,i)=>new Option((p.name===localStorage.getItem(defaultKey)?'★ ':'')+p.name,i)));list.disabled=!values.length;};
    const save=()=>{localStorage.setItem(key,JSON.stringify(values));sync();};
    sync();
    const add=el('button',t('保存当前参数和绘图设置','Save current parameters and style'),'primary');
    form.append(name,add,list,error);
    const defaults=el('div',null,'actions');
    defaults.append(button(t('设为新样品默认值','Default for new samples'),()=>{
      if(list.selectedIndex>=0){localStorage.setItem(defaultKey,values[list.selectedIndex].name);sync();}
    }),button(t('取消默认','Clear default'),()=>{localStorage.removeItem(defaultKey);sync();}));
    defaults.append(button(t('导入旧版个人模板','Import legacy presets'),async()=>{
      try{
        const doc=await invoke('native_presets');
        if(!doc){error.textContent=t('本机未找到旧版个人模板文件。','No legacy preset file found.');return;}
        const result=LegacyPresets.merge(doc,values,localStorage.getItem(defaultKey));
        localStorage.setItem(key,JSON.stringify(result.values));
        if(result.active)localStorage.setItem(defaultKey,result.active);
        values.splice(0,values.length,...result.values);sync();
        error.textContent=t('新增 '+result.added+' 个模板。重名项保留原设置。','Added '+result.added+' presets. Existing names preserved.');
      }catch(err){error.textContent=String(err);}
    }),button(t('重命名','Rename'),()=>{
      const p=values[list.selectedIndex],label=name.value.trim();
      if(!p||!label||values.some(v=>v!==p&&v.name.toLowerCase()===label.toLowerCase())){error.textContent=t('请在上方输入新名称。','Enter a new, unique name.');return;}
      if(p.name===localStorage.getItem(defaultKey))localStorage.setItem(defaultKey,label);
      p.name=label;save();name.value='';
    }),button(t('更新所选模板','Update selected'),()=>{
      const p=values[list.selectedIndex];if(!p||!item)return;
      try{
        const opts=read();
        if(!window.confirm(t('用当前参数更新所选模板？','Update this preset from current settings?')))return;
        p.options=opts;p.style=style;save();
      }catch(err){error.textContent=String(err);}
    }));
    form.append(defaults);
    form.onsubmit=e=>{
      e.preventDefault();
      try{
        const label=name.value.trim();
        if(!label||values.some(v=>v.name.toLowerCase()===label.toLowerCase()))throw Error(t('请输入尚未使用的名称。','Choose a unique name.'));
        if(values.length>=400)throw Error(t('最多保存 400 个模板。','Up to 400 presets.'));
        values.push({name:label,options:read(),style});save();list.selectedIndex=values.length-1;name.value='';error.textContent='';
      }catch(err){error.textContent=String(err);}
    };
    actions.prepend(button(t('使用所选模板','Use preset'),()=>{
      const p=values[list.selectedIndex];if(!p)return;
      if(!item){error.textContent=t('请先导入样品，或为新样品设置默认值。','Import a sample or set a default for future imports.');return;}
      apply(p.options);if(item){(item.styles??={})[0]=structuredClone(p.style||{});redraw();}d.close();
    }),button(t('移除模板','Remove preset'),()=>{
      if(list.selectedIndex>=0&&window.confirm(t('移除所选模板？','Remove this preset?'))){if(values[list.selectedIndex].name===localStorage.getItem(defaultKey))localStorage.removeItem(defaultKey);values.splice(list.selectedIndex,1);save();}
    }));
    d.append(form,actions);
  }
  function rawExcel(item,en,invoke){
    const t=(a,b)=>en?b:a;
    const {d,actions}=box(t('导出原始数据','Export measurements'),t);
    const form=el('form'),source=item.data.tables[0],plot=item.data.plots[0];
    const range=item.styles?.[0]?.exportRange||item.styles?.[0]?.x;
    for(const [i,title] of [[0,t('下限 (V)','From (V)')],[1,t('上限 (V)','Through (V)')]]){
      const l=el('label',title),f=el('input');f.type='number';f.step='any';f.name='v'+i;
      f.value=range?.[i]??'';f.placeholder=t('不限','No limit');l.append(f);form.append(l);
    }
    const error=el('p','','error'),go=el('button',t('导出 Excel','Export Excel'),'primary');
    actions.append(go);form.append(error,actions);d.append(form);
    form.onsubmit=async e=>{
      e.preventDefault();go.disabled=true;
      try{
        const {v0,v1}=form.elements,lo=v0.value?v0.valueAsNumber:-Infinity,hi=v1.value?v1.valueAsNumber:Infinity;
        if(!(hi>lo))throw Error(t('上限必须大于下限。','Upper limit must exceed lower limit.'));
        const rows=source.rows.filter(r=>r[0]>=lo&&r[0]<=hi);
        if(!rows.length)throw Error(t('所选范围内没有测量点。','No points in this interval.'));
        const series=[{...plot.series[0],x:rows.map(r=>r[0]),y:rows.map(r=>r[2])}];
        const data={tables:[{...source,rows}],plots:[{title:plot.title,xlabel:plot.xlabel,ylabel:plot.ylabel,series}],metrics:[]};
        const sample={name:item.path.split(/[\\/]/).pop(),metadata:item.metadata,options:{area:item.applied?.area??1.13},data};
        if(await Advanced.publish(invoke,2,{route:'tafel',samples:[sample],en})){
          ((item.styles??={})[0]??={}).exportRange=[Number.isFinite(lo)?lo:null,Number.isFinite(hi)?hi:null];d.close();
        }
      }catch(err){error.textContent=String(err);}finally{go.disabled=false;}
    };
  }
  root.LabTools={help,exportsList,metadata,presets,rawExcel,defaultPreset};
})(window);

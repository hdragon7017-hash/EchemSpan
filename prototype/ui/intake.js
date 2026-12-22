'use strict';
(function(root){
  const battery=['long_ce','cycle_profiles','symmetric_cycle','symmetric_rate','full_cycling','full_rate'];
  const choices={tafel:['tafel'],csv:['tafel','long_ce'],summary:['long_ce'],ndax:['aurbach',...battery],cex:battery};
  function suggest(file){
    const {kind,path}=file;
    if(!['cex','ndax'].includes(kind))return choices[kind]?.[0];
    const n=path.split(/[\\/]/).pop(),rate=/倍率|\brate\b|[^a-z]rate(?![a-z])/i.test(path);
    if(/全电池|全電池|full[ _-]?cell|(?:^|[^a-z])lfp(?![a-z])/i.test(path))return rate?'full_rate':'full_cycling';
    if(/对称|對稱|dui.?chen|symmetric/i.test(path))return rate?'symmetric_rate':'symmetric_cycle';
    if(kind==='ndax'&&/aurbach|(?:^|[^a-z])ace(?![a-z])/i.test(n))return 'aurbach';
    if(/充放电|过电位/i.test(n))return 'cycle_profiles';
    if(kind==='cex'||/库[仑伦]效率|循环效率|(?:^|[^a-z])ce(?![a-z])|mace(?![a-z])/i.test(n))return 'long_ce';
    return '';
  }
  function groups(files){
    const set=new Map();
    for(const file of files){
      const method=suggest(file),key=file.kind+'|'+method;
      if(!choices[file.kind])throw Error('Open a project separately / 请单独打开项目文件');
      if(!set.has(key))set.set(key,{kind:file.kind,method,paths:[]});
      set.get(key).paths.push(file.path);
    }
    return [...set.values()];
  }
  const el=(tag,value,cls)=>{const x=document.createElement(tag);if(value!=null)x.textContent=value;if(cls)x.className=cls;return x;};
  function plan(sets,missed,ignored,en,titles,fixed=false){
    const t=(zh,eng)=>en?eng:zh;
    const d=el('dialog',null,'advanced import-plan'),form=el('form');
    d.append(el('h2',t('确认导入方法','Review import methods')),el('p',t('请按测试程序核对建议的方法。汇总表需手动确认活化圈数，无活化请填 0。','Check the suggested method against the test program. Enter activation cycles for summaries, or 0 for none.')),form);
    const controls=sets.map(set=>{
      const row=el('div',null,'import-set'),details=el('details');
      const kind=({summary:t('循环汇总表','Cycle summary'),tafel:'TXT'})[set.kind]||set.kind.toUpperCase();
      details.append(el('summary',kind+' · '+set.paths.length+t(' 份',' files')),el('pre',set.paths.join('\n')));
      const select=el('select');select.setAttribute('aria-label',kind);
      select.add(new Option(t('选择分析方法','Select a method'),''));
      for(const route of (fixed?[set.method]:choices[set.kind]))select.add(new Option(t(...titles[route]),route));
      select.add(new Option(t('跳过本组','Skip this group'),'skip'));select.value=set.method;
      const activation=el('input');activation.type='number';activation.min='0';activation.step='1';activation.max='2147483647';
      activation.placeholder=t('活化圈数','Activation cycles');activation.setAttribute('aria-label',activation.placeholder);
      const toggle=()=>{activation.hidden=!(select.value==='long_ce'&&['summary','csv'].includes(set.kind));activation.required=!activation.hidden;activation.disabled=activation.hidden;};
      select.onchange=toggle;toggle();select.required=true;
      row.append(details,select,activation);form.append(row);return {set,select,activation};
    });
    if(ignored||missed.length){
      const detail=el('details');detail.append(el('summary',t('已忽略或无法读取 ','Skipped or unreadable · ')+(ignored+missed.length)),el('pre',missed.join('\n')));form.append(detail);
    }
    const actions=el('div',null,'actions'),cancel=el('button',t('取消','Cancel')),ok=el('button',t('开始导入','Import'),'primary');
    cancel.type='button';cancel.onclick=()=>d.close();ok.type='submit';actions.append(cancel,ok);form.append(actions);
    return new Promise(resolve=>{
      let result=[];
      form.onsubmit=e=>{
        e.preventDefault();
        result=controls.filter(c=>c.select.value!=='skip').map(({set,select,activation})=>({...set,method:select.value,options:activation.disabled?undefined:{activation:activation.valueAsNumber}}));
        d.close();
      };
      d.onclose=()=>{d.remove();resolve(result);};
      document.body.append(d);d.showModal();
    });
  }
  async function stage(invoke,paths,route,en){
    const result=await invoke('native_intake',{paths,classify:!route});
    if(!result.files.length)throw Error((en?'No supported files were found.':'未找到支持的文件。')+(result.missed.length?' '+result.missed.slice(0,3).join(' · '):''));
    return result;
  }
  async function prepare(invoke,paths,route,en,titles,probe=false){
    const {files,missed,ignored}=await stage(invoke,paths,route,en);
    if(files.length===1&&files[0].kind==='project'&&!missed.length)return {project:files[0].path};
    const sets=groups(files);
    if(route){
      const chosen=sets.filter(s=>choices[s.kind].includes(route));
      const unsupported=sets.filter(s=>!choices[s.kind].includes(route)).flatMap(s=>s.paths);
      if(!chosen.length)throw Error(en?'No files match this method.':'所选文件与当前分析方法不匹配。');
      const matched=chosen.map(s=>({...s,method:route}));
      if(probe)return {sets:matched};
      if(missed.length||unsupported.length||matched.some(s=>route==='long_ce'&&['summary','csv'].includes(s.kind))){
        const selected=await plan(matched,[...missed,...unsupported],ignored,en,titles,true);
        if(selected.some(s=>s.method!==route))throw Error(en?'Choose a different method from Home.':'请从首页选择其他分析方法。');
        return {sets:selected};
      }
      return {sets:matched};
    }
    if(probe)return {sets:sets.map(s=>({...s,options:s.kind==='summary'?{activation:0}:undefined})),missed,ignored};
    if(sets.length===1&&sets[0].kind==='tafel'&&!missed.length&&!ignored)return {sets};
    return {sets:await plan(sets,missed,ignored,en,titles)};
  }
  root.Intake={prepare,groups,suggest};
  if(typeof module!=='undefined')module.exports=root.Intake;
})(typeof window==='undefined'?globalThis:window);

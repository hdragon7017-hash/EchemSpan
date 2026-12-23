'use strict';
(() => {
  const key='echemspan.appearance';
  const system=window.matchMedia('(prefers-color-scheme: dark)');
  const modes=[
    ['light','浅色','Light','M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0'],
    ['dark','深色','Dark','M20.8 14A9 9 0 0 1 10 3.2 9 9 0 1 0 20.8 14Z'],
    ['system','跟随系统','System','M5 4h14q2 0 2 2v9q0 2-2 2H5q-2 0-2-2V6q0-2 2-2M12 17v3M8 20h8']
  ];
  let choice='system';
  function restore(){
    try {
      const value=localStorage.getItem(key);
      choice=modes.some(([id])=>id===value)?value:'system';
    } catch { /* Storage can be disabled. Keep the current session choice. */ }
    apply();
  }
  function sync(button){
    button.setAttribute('aria-pressed',String(button.dataset.appearance===choice));
  }
  function apply(){
    document.documentElement.dataset.theme=choice==='system'?(system.matches?'dark':'light'):choice;
    document.querySelectorAll('.appearance button').forEach(sync);
  }
  restore();
  system.addEventListener('change',apply);
  window.addEventListener('storage',e=>{if(e.key===key||e.key===null)restore();});
  // The privacy preference controls automatic cleanup, not data processing.
  window.openPrivacySettings=(en,invoke)=>{
    const t=(zh,english)=>en?english:zh;
    const el=(tag,cls,text)=>{const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=text;return node;};
    const dialog=el('dialog','privacy-dialog');
    dialog.setAttribute('aria-labelledby','privacy-title');
    const header=el('div','privacy-header');
    const title=el('h2','',t('科研数据隐私','Research privacy'));title.id='privacy-title';
    const close=el('button','privacy-close',t('关闭','Close'));close.type='button';close.onclick=()=>dialog.close();
    header.append(title,close);
    const intro=el('p','privacy-intro',t('保护本机科研数据，清楚了解数据保存与临时文件的处理方式。','Understand how research data and temporary files are handled on this device.'));
    const card=el('div','privacy-card');
    const label=el('label','privacy-toggle');
    const text=el('span','privacy-toggle-text');
    text.append(el('strong','',t('启动时清理临时文件','Clean temporary files on startup')),el('span','',t('默认开启，只清理可以确认归属且未使用的临时目录。','On by default. Only verified, inactive application temporary folders are cleaned.')));
    const checkbox=el('input');checkbox.type='checkbox';checkbox.disabled=true;
    label.append(text,checkbox);card.append(label);
    const controls=el('div','privacy-controls');
    const clear=el('button','privacy-clear',t('清理临时文件','Clear temporary files'));clear.type='button';clear.disabled=true;
    const output=el('p','privacy-status',t('正在读取设置…','Loading settings…'));output.setAttribute('role','status');output.setAttribute('aria-live','polite');
    controls.append(clear,output);card.append(controls);
    const detail=el('div','privacy-details');
    const notes=[
      [t('分析与绘图', 'Analysis and plots'),t('通常在内存中处理，不会自动保存实验数据或输入路径。','Analysis and plotting normally run in memory without automatically saving measurements or input paths.')],
      [t('项目与导出', 'Projects and exports'),t('主动保存的 .esproj 项目包含实验数据。打开项目及导出 PDF、Origin 等操作可能使用临时文件。','A saved .esproj project contains measurements. Opening projects and exporting PDF or Origin files may use temporary files.')],
      [t('清理范围', 'Cleanup scope'),t('清理会跳过正在使用、无法确认归属及旧版未标记的临时目录。原始文件、已保存项目和导出结果不会被清除。','Cleanup skips active, unverifiable and older unmarked temporary folders. Original files, saved projects and exports are preserved.')],
      [t('偏好与其他软件', 'Preferences and other software'),t('外观、语言及手动保存的模板会保留。系统和 Origin 等其他软件可能保留各自的记录，不在此清理范围内。','Appearance, language and manually saved presets are retained. System and other software such as Origin may keep their own traces, outside this cleanup.')]
    ];
    for(const [heading,body] of notes){const section=el('section');section.append(el('h3','',heading),el('p','',body));detail.append(section);}
    dialog.append(header,intro,card,detail);dialog.addEventListener('close',()=>dialog.remove(),{once:true});document.body.append(dialog);dialog.showModal();
    let enabled=true,busy=true;
    function setBusy(value){busy=value;checkbox.disabled=value;clear.disabled=value;}
    function showState(result){
      if(typeof result?.enabled!=='boolean')throw Error('Invalid privacy status');
      enabled=result.enabled;checkbox.checked=enabled;
    }
    function failure(){output.textContent=t('操作未完成，请稍后重试。','The operation could not be completed. Please try again.');output.classList.add('error');}
    function success(message){output.classList.remove('error');output.textContent=message;}
    async function initialize(){
      try{
        const result=await invoke('privacy_status');showState(result);
        const {removed,skipped}=result;
        success(removed||skipped?t(`最近一次清理移除 ${removed} 个临时目录，跳过 ${skipped} 个。`,`Last cleanup removed ${removed} temporary folders and skipped ${skipped}.`):t('设置已就绪。','Settings are ready.'));
        setBusy(false);
      }
      catch{failure();}
    }
    checkbox.onchange=async()=>{
      if(busy)return;
      const requested=checkbox.checked;setBusy(true);
      try{showState(await invoke('privacy_set',{enabled:requested}));success(t('设置已更新。','Setting updated.'));}
      catch{checkbox.checked=enabled;failure();}
      finally{setBusy(false);}
    };
    clear.onclick=async()=>{
      if(busy)return;
      setBusy(true);
      try{
        const result=await invoke('privacy_clear');showState(result);
        const removed=Number(result.removed),skipped=Number(result.skipped);
        if(!Number.isSafeInteger(removed)||removed<0||!Number.isSafeInteger(skipped)||skipped<0)throw Error('Invalid cleanup result');
        success(t(`已清理 ${removed} 个临时目录，跳过 ${skipped} 个。`,`Cleared ${removed} temporary folders; skipped ${skipped}.`));
      }catch{failure();}
      finally{setBusy(false);}
    };
    initialize();return dialog;
  };
  window.appearanceControl=en=>{
    const group=document.createElement('div');
    group.className='appearance';
    group.setAttribute('role','group');
    group.setAttribute('aria-label',en?'Appearance':'外观');
    for(const [id,zh,english,d] of modes){
      const b=document.createElement('button');
      b.type='button';b.dataset.appearance=id;
      b.title=en?english:zh;b.setAttribute('aria-label',b.title);
      const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
      svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
      const path=document.createElementNS(svg.namespaceURI,'path');
      path.setAttribute('d',d);svg.append(path);b.append(svg);
      b.onclick=()=>{
        choice=id;apply();
        try { localStorage.setItem(key,id); } catch { /* Session only. */ }
      };
      sync(b);group.append(b);
    }
    return group;
  };
})();

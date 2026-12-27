'use strict';
((root) => {
  const message=(err,en)=>{
    const key=String(err?.message||err).trim().toLowerCase();
    const manual='https://github.com/hdragon7017-hash/EchemSpan/releases/latest';
    const texts={
      offline:['无法连接更新服务器，请检查网络后重试。','Cannot reach the update server. Check your connection and try again.'],
      check_offline:['无法从 GitHub 查询或复核版本。请检查网络及 Windows 代理设置后重试，或手动下载。','Cannot check the version on GitHub. Check your connection and Windows proxy settings or download manually.'],
      download_offline:['已确认新版，但未能从 GitHub 下载安装包。请稍后重试，或手动下载。','The version was confirmed, but the GitHub download failed. Try again later or download manually.'],
      proxy_auth:['网络代理要求身份验证。请在浏览器中手动下载。','The proxy requires authentication. Download the update in your browser.'],
      rate_limit:['GitHub 暂时限制了请求频率。请稍后重试，或手动下载。','GitHub is limiting requests. Try again later or download manually.'],
      busy:['已有更新操作正在进行，请稍后重试。','Another update operation is in progress. Try again shortly.'],
      storage:['无法读取或保存更新设置，请检查本机权限。','Cannot read or save update settings. Check local permissions.'],
      metadata:['无法读取更新信息，请稍后重试。','Cannot read update information. Try again later.'],
      integrity:['更新包校验失败，当前程序未被替换。','The update package failed verification. The current application was not replaced.'],
      locked:['程序文件正在使用，无法更新。请关闭其他 EchemSpan 窗口后重试。','Application files are in use. Close other EchemSpan windows and try again.'],
      unsupported:['此安装方式暂不支持自动更新。','Automatic updates are unavailable for this installation.'],
      stale:['版本信息已变化，请重新检查更新。','The release information has changed. Check again.'],
      install:['更新未完成，请稍后重试。','The update could not be completed. Try again.'],
      recovery:['无法自动恢复。请先保存项目，关闭程序后从安装目录下的 .echemspan-update-… 文件夹取回 previous.bin，并将其恢复为 EchemSpan.exe。','Automatic recovery failed. Save your projects, close the app and restore previous.bin from the .echemspan-update-… folder in the installation directory as EchemSpan.exe.'],
      disabled:['自动检查已关闭，仍可手动检查。','Automatic checks are off. You can still check manually.']
    };
    const text=(texts[key]||['操作未完成，请稍后重试。','The operation could not be completed. Try again.'])[en?1:0];
    return ['check_offline','download_offline','proxy_auth','rate_limit'].includes(key)?text+' '+manual:text;
  };
  function create(invoke){
    let state=null,started=false,mounted=null,language=false,activeDialog=null;
    const t=(zh,en)=>language?en:zh;
    const el=(tag,cls,text)=>{const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=text;return node;};
    function updateButton(){
      if(!mounted)return;
      mounted.textContent=t('软件更新','Software updates')+(state?.notify?t(' · 有新版本',' · New version'):'');
      mounted.classList.toggle('update-available',!!state?.notify);
      mounted.setAttribute('aria-label',mounted.textContent);
    }
    function showState(result){
      if(typeof result?.current!=='string'||typeof result?.enabled!=='boolean')throw Error('metadata');
      state=result;updateButton();activeDialog?.refreshUpdate?.();
    }
    function mount(button,en){
      mounted=button;language=!!en;button.onclick=()=>open(language);
      updateButton();
    }
    async function start(){
      if(started)return;started=true;
      try{showState(await invoke('update_check',{manual:false}));}catch{/* Background checks are quiet when offline. */}
    }
    function open(en){
      language=!!en;
      if(activeDialog?.open)return activeDialog;
      const d=el('dialog','update-dialog');activeDialog=d;
      const title=el('h2','',t('软件更新','Software updates'));title.id='update-title';
      d.setAttribute('aria-labelledby',title.id);
      const head=el('div','update-head'), close=el('button','update-close',t('关闭','Close'));
      close.type='button';head.append(title,close);
      const current=el('p','update-current');
      const toggle=el('label','update-toggle'),toggleText=el('span','');
      toggleText.append(el('strong','',t('自动检查更新','Check automatically')),el('small','',t('启动后每 24 小时最多向 GitHub 检查一次，不发送实验数据。关闭后仍可手动检查。','Check GitHub on launch at most once every 24 hours. No experimental data is sent. You can always check manually.')));
      const enabled=el('input');enabled.type='checkbox';enabled.disabled=true;
      toggle.append(toggleText,enabled);
      const result=el('section','update-result');
      const release=el('h3','update-version');
      const size=el('p','update-size');
      const notesLabel=el('strong','',t('更新说明','Release notes'));
      const notes=el('pre','update-notes');
      result.append(release,size,notesLabel,notes);result.hidden=true;
      const status=el('p','update-status',t('正在读取设置…','Loading settings…'));
      status.setAttribute('role','status');status.setAttribute('aria-live','polite');
      const actions=el('div','update-actions');
      function button(cls,text){const b=el('button',cls,text);b.type='button';actions.append(b);return b;}
      const check=button('update-check',t('检查更新','Check for updates'));
      const later=button('update-later',t('稍后提醒','Later'));
      const skip=button('update-skip',t('跳过此版本','Skip this version'));
      const install=button('update-install',t('下载并重启','Download and restart'));
      later.hidden=true;skip.hidden=true;install.hidden=true;
      d.append(head,current,toggle,result,status,actions);document.body.append(d);d.showModal();
      let busy=true,installing=false,previousEnabled=true,shownVersion=null;
      function setBusy(value){
        busy=value;enabled.disabled=value;check.disabled=value;
        later.disabled=value;skip.disabled=value;install.disabled=value;close.disabled=installing;
      }
      setBusy(true);
      function render(){
        previousEnabled=state.enabled;enabled.checked=state.enabled;
        current.textContent=t('当前版本 ','Current version ')+'v'+state.current;
        if(state.lastCheck)current.textContent+=t('　上次检查时间 ',' · Last check ')+new Date(state.lastCheck*1000).toLocaleString(language?'en':'zh-CN');
        const r=state.release;
        shownVersion=r?.version;
        skip.textContent=r&&state.skipped===shownVersion?t('恢复提醒','Resume reminders'):t('跳过此版本','Skip this version');
        result.hidden=!r;later.hidden=!r;skip.hidden=!r;install.hidden=!r;
        if(r){
          release.textContent=t('发现新版本 ','New version ')+'v'+r.version;
          size.textContent=Number.isFinite(r.size)&&r.size>0?t('下载大小约 ','Download size about ')+(r.size/1048576).toFixed(1)+' MiB':'';
          notes.textContent=typeof r.notes==='string'&&r.notes.trim()?r.notes:t('此版本没有更新说明。','No release notes provided.');
        }else{release.textContent='';size.textContent='';notes.textContent='';}
      }
      d.refreshUpdate=()=>{if(!installing&&d.open)render();};
      function announce(text,bad=false){status.textContent=text;status.classList.toggle('error',bad);}
      function fail(error){announce(message(error,language),true);}
      close.onclick=()=>{if(!installing)d.close();};
      d.addEventListener('cancel',event=>{if(installing)event.preventDefault();});
      d.addEventListener('close',()=>{if(activeDialog===d)activeDialog=null;d.remove();},{once:true});
      enabled.onchange=async()=>{
        if(busy)return;const requested=enabled.checked;setBusy(true);
        try{showState(await invoke('update_preference',{action:requested?'enable':'disable'}));render();announce(t('设置已保存。','Setting saved.'));}
        catch(e){enabled.checked=previousEnabled;fail(e);}finally{setBusy(false);}
      };
      check.onclick=async()=>{
        if(busy)return;setBusy(true);announce(t('正在检查更新…','Checking for updates…'));
        try{showState(await invoke('update_check',{manual:true}));render();announce(state.release?t('可以更新。','An update is available.'):t('当前已是最新版本。','You are up to date.'));}
        catch(e){fail(e);}finally{setBusy(false);}
      };
      async function dismiss(action){
        if(busy||!state?.release)return;setBusy(true);
        try{showState(await invoke('update_preference',{action}));d.close();}
        catch(e){fail(e);setBusy(false);}
      }
      later.onclick=()=>dismiss('later');skip.onclick=()=>dismiss(state.skipped===shownVersion?'reset':'skip');
      install.onclick=async()=>{
        if(busy||!state?.release)return;
        const version=shownVersion;
        if(!root.confirm(t('确认更新至 v'+version+' 并重启 EchemSpan？请先保存所有打开的项目。已连接的 AI 客户端需在更新后重新连接。','Update to v'+version+' and restart EchemSpan? Save all projects first. Reconnect any AI clients after the update.')))return;
        installing=true;setBusy(true);announce(t('正在下载和验证更新，请勿关闭程序…','Downloading and verifying the update. Please keep the application open…'));
        try{await invoke('update_install',{version});}
        catch(e){installing=false;setBusy(false);fail(e);}
      };
      d.updateReady=(async()=>{try{showState(await invoke('update_status'));render();announce(t('设置已就绪。','Settings are ready.'));setBusy(false);}catch(e){setBusy(false);enabled.disabled=true;later.disabled=true;skip.disabled=true;install.disabled=true;fail(e);}})();
      return d;
    }
    return {mount,start,open};
  }
  const api={create,message};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.EchemUpdates=api;
})(typeof window==='undefined'?globalThis:window);

'use strict';
(function(root){
  const fields=[
    ['area','电极面积','Electrode area','cm²'],
    ['diameter','电极直径','Electrode diameter','mm'],
    ['mass','活性物质质量','Active mass','mg'],
    ['loading','正极面载','Cathode loading','mg/cm²'],
    ['activation','半电池活化圈数','Half-cell activation',''],
    ['formation','全电池化成圈数','Full-cell formation','']
  ];
  function snippet(command,format){
    return format==='toml'
      ? '[mcp_servers.echemspan]\ncommand = '+JSON.stringify(command)+'\nargs = ["--mcp"]\nstartup_timeout_sec = 30\ntool_timeout_sec = 600'
      : JSON.stringify({mcpServers:{echemspan:{command,args:['--mcp']}}},null,2);
  }
  function presets(controls){
    const result={};
    for(const [key,zh,en,unit] of fields){
      const control=controls[key];
      if(control.validity?.badInput)throw Error(zh+' / '+en);
      if(!control.value.trim())continue;
      const n=Number(control.value);
      if(!Number.isFinite(n)||(unit?n<=0:!Number.isSafeInteger(n)||n<0))throw Error(zh+' / '+en);
      result[key]=n;
    }
    return result;
  }
  async function open(en,invoke){
    const {config,command}=await invoke('mcp_get_settings');
    const t=(a,b)=>en?b:a;
    const el=(tag,text,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e;};
    const dialog=el('dialog',null,'advanced lab-options mcp-settings');
    const status=el('p',null,'mcp-status');status.setAttribute('role','status');
    const alert=(msg,bad=false)=>{status.textContent=msg;status.classList.toggle('bad',bad);};
    const button=(name,fn,cls)=>{
      const b=el('button',name,cls);b.type='button';
      b.onclick=async()=>{b.disabled=true;try{await fn();}catch(err){alert(String(err?.message||err),true);}finally{b.disabled=false;}};
      return b;
    };
    const row=(...nodes)=>{const r=el('div',null,'mcp-row');r.append(...nodes);return r;};
    const title=el('h2',t('AI 接入（MCP）','AI access (MCP)'));title.id='mcp-title';
    dialog.setAttribute('aria-labelledby',title.id);
    const enabled=el('input');enabled.type='checkbox';enabled.checked=config.enabled;
    const toggle=el('label');toggle.append(enabled,t('允许本机 Agent 调用','Allow local agents'));
    dialog.append(row(title,toggle),el('p',t('分析在本机进行。Agent 会收到文件名、参数、结果摘要和导出路径，使用云端模型时这些信息可能离开本机。',
      'Analysis runs locally. Agents receive filenames, parameters, summaries and output paths. Cloud models may send these details off device.')));
    const mode=el('select');mode.setAttribute('aria-label',t('访问模式','Access mode'));
    mode.add(new Option(t('按请求路径访问','Use requested paths'),'direct'));
    mode.add(new Option(t('仅允许指定目录','Only allow selected folders'),'restricted'));
    mode.value=config.direct_paths===true?'direct':'restricted';
    const directInfo=el('p',t('仅在信任客户端时启用。服务只能看到 Agent 提交的本机文件或文件夹路径，无法验证聊天原文。文件夹会递归读取，工程默认保存到各源文件目录下的 EchemSpan导出。',
      'Enable only for trusted clients. The service sees local file or folder paths submitted by the agent and cannot verify the original chat. Folders are read recursively. Projects are saved in EchemSpan导出 under each source folder.'));
    const folderSettings=el('div');
    mode.onchange=()=>{directInfo.hidden=mode.value!=='direct';folderSettings.hidden=mode.value==='direct';};
    dialog.append(row(el('strong',t('访问模式','Access mode')),mode),directInfo,folderSettings);
    mode.onchange();
    const list=el('div'),dest=el('span');
    const refresh=()=>{
      list.replaceChildren();
      for(const path of config.roots)list.append(row(el('span',path),button(t('移除','Remove'),()=>{config.roots=config.roots.filter(p=>p!==path);refresh();})));
      if(!config.roots.length)list.append(el('p',t('尚未授权目录','No permitted folders')));
      dest.textContent=config.output||t('尚未选择','Not selected');
    };
    const pick=async output=>{
      const path=await invoke('mcp_pick_folder');if(!path)return;
      if(output)config.output=path;else if(!config.roots.includes(path))config.roots.push(path);
      refresh();
    };
    folderSettings.append(row(el('strong',t('可读取的数据目录','Allowed input folders')),button(t('添加目录','Add folder'),()=>pick(false))),list,
      row(el('strong',t('Origin 导出目录','Origin output folder')),button(t('选择目录','Choose folder'),()=>pick(true))),row(dest));
    refresh();
    const panel=el('details'),grid=el('div',null,'mcp-presets'),controls={};
    panel.append(el('summary',t('常用实验参数（可选）','Experiment defaults (optional)')),
      el('p',t('参数优先顺序为本次明确指定值、文件记录、预设。仍缺失时由 Agent 询问。','Explicit request values take priority, followed by file records and defaults. The agent asks for any remaining required values.')),grid);
    for(const [key,zh,eng,unit] of fields){
      const label=el('label',t(zh,eng)+(unit?' ('+unit+')':'')),field=el('input');
      field.type='number';field.value=config.presets[key]??'';field.step=unit?'any':'1';field.min='0';
      controls[key]=field;label.append(field);grid.append(label);
    }
    const format=el('select');format.setAttribute('aria-label',t('配置格式','Configuration format'));
    format.add(new Option('JSON · MCP','json'));format.add(new Option('TOML · Codex','toml'));
    const configText=el('textarea');configText.readOnly=true;configText.spellcheck=false;
    configText.setAttribute('aria-label',t('Agent 配置','Agent configuration'));
    format.onchange=()=>{configText.value=snippet(command,format.value);};format.onchange();
    const copy=button(t('复制配置','Copy config'),async()=>{
      try{await navigator.clipboard.writeText(configText.value);}
      catch{
        configText.focus();configText.select();
        if(!document.execCommand('copy'))throw Error(t('已选中配置，请按 Ctrl+C 复制','Selected. Press Ctrl+C to copy.'));
      }
      alert(t('已复制。请将配置添加到 Agent，并保存本窗口的设置。','Copied. Add it to your agent and save the settings here.'));
    });
    const save=button(t('保存设置','Save settings'),async()=>{
      if(enabled.checked&&mode.value!=='direct'&&(!config.roots.length||!config.output))throw Error(t('启用前请选择数据目录和导出目录。','Choose input and output folders first.'));
      const data={...config,enabled:enabled.checked,direct_paths:mode.value==='direct',presets:presets(controls)};
      await invoke('mcp_set_settings',{config:data});
      alert(data.enabled?t('已保存并启用。新请求立即生效。','Saved and enabled for new requests.'):t('已保存，MCP 已关闭。','Saved. MCP is disabled.'));
    },'primary');
    dialog.append(panel,row(el('strong',t('Agent 配置','Agent configuration')),format,copy),configText,status,
      row(button(t('关闭','Close'),()=>dialog.close()),save));
    dialog.addEventListener('close',()=>dialog.remove(),{once:true});
    document.body.append(dialog);dialog.showModal();return dialog;
  }
  root.McpSettings={open,snippet,presets};
  if(typeof module!=='undefined')module.exports=root.McpSettings;
})(globalThis);

'use strict';
(() => {
  const invoke = window.__TAURI__.core.invoke;
  const root = document.getElementById('root');
  let sent = false, nativeHome = false;
  function localize(config,en){
    const t=(zh,english)=>en?english:zh;
    config.en=en;
    config.title=t('工作台','Workbench');
    const captions={
      tafel:t('交换电流密度与拟合区间','Exchange current density'),
      aurbach:t('平均库仑效率与工步核验','Average CE and step audit'),
      long_ce:t('库仑效率与过电位','Efficiency and overpotential'),
      cycle_profiles:t('电压与面容量','Voltage vs. areal capacity'),
      symmetric_cycle:t('时间–电压与极化','Voltage and polarization'),
      symmetric_rate:t('不同电流下的电压响应','Voltage by current step'),
      full_cycling:t('放电比容量与库仑效率','Capacity and efficiency'),
      full_rate:t('不同倍率下的放电比容量','Specific capacity by rate')
    };
    config.methods=Object.entries(NativeLab.titles).map(([key,title])=>[key,t(...title),captions[key],'CHI TXT / CSV']);
    config.systems={
      half:[t('半电池','Half-cell'),['tafel','aurbach','long_ce','cycle_profiles']],
      symmetric:[t('对称电池','Symmetric cell'),['symmetric_cycle','symmetric_rate']],
      full:[t('全电池','Full cell'),['full_cycling','full_rate']],
      common:[t('通用方法','General methods'),['tafel']]
    };
  }
  async function finish(result) {
    if (sent) return;
    sent = true;
    try { await invoke('desktop_finish', {result}); }
    catch (error) { sent = false; root.textContent = String(error); }
  }
  function unpack(bytes) {
    const size = new DataView(bytes).getUint32(0, true);
    const scene = JSON.parse(new TextDecoder().decode(new Uint8Array(bytes, 8, size)));
    let pos = Math.ceil(size / 8) * 8 + 8;
    for (const s of scene.series || []) {
      s.x = new Float64Array(bytes, pos, s.n); pos += 8 * s.n;
      s.y = new Float64Array(bytes, pos, s.n); pos += 8 * s.n;
    }
    if (pos !== bytes.byteLength) throw new Error('Invalid EchemSpan scene length');
    return scene;
  }
  function viewer(scene) {
    const t = (z,e) => scene.en ? e : z;
    document.body.className = 'viewer';
    root.innerHTML = '<div class="bar"><b>EchemSpan</b><strong></strong><button id="minus">−</button><button id="plus">+</button><button id="reset"></button><button id="original"></button></div><div class="pad"><canvas></canvas><img hidden alt=""></div><div class="strip"><span></span><output></output><span></span></div>';
    const $ = s => root.querySelector(s);
    const canvas = $('canvas'), image = $('img');
    $('strong').textContent = scene.title;
    $('#minus').before(window.appearanceControl(scene.en));
    $('#reset').textContent = t('重置视图','Reset view');
    $('#plus').title = t('放大','Zoom in');
    $('#minus').title = t('缩小','Zoom out');
    const points = scene.series.reduce((sum,s) => sum+s.n,0);
    $('.strip span').textContent = points.toLocaleString() + t(' 个数据点',' points');
    const hint = $('.strip span:last-child');
    hint.textContent = t('滚轮缩放 · 拖动平移 · 双击重置','Scroll to zoom · Drag to pan · Double-click to reset');
    const chart = EchemChart.mount(canvas,scene,text=>{$('output').textContent=text;});
    $('#plus').onclick = () => chart.zoom(.7);
    $('#minus').onclick = () => chart.zoom(1/.7);
    $('#reset').onclick = () => chart.reset();
    const original = $('#original');
    original.textContent = t('查看原图','Original');
    image.src = scene.reference;
    original.onclick = () => {
      image.hidden = !image.hidden;
      canvas.style.visibility = image.hidden ? 'visible' : 'hidden';
      original.textContent = image.hidden ? t('查看原图','Original') : t('交互图','Interactive');
      for (const b of root.querySelectorAll('#minus,#plus,#reset')) b.disabled = !image.hidden;
      hint.style.visibility = canvas.style.visibility;
      $('output').textContent = '';
    };
    return {canvas,chart,points,image};
  }
  async function start() {
    document.addEventListener('keydown', event => {
      if (event.key==='F5' || (event.ctrlKey && event.key.toLowerCase()==='r')) event.preventDefault();
    });
    const config = unpack(await invoke('desktop_data'));
    nativeHome=!!config.native;
    const updates=nativeHome&&!config.standalone?window.EchemUpdates.create(invoke):null;
    if(nativeHome)localize(config,localStorage.getItem('echemspan.language')==='en');
    document.documentElement.lang = config.en ? 'en' : 'zh-CN';
    if(config.standalone){
      const probe=await invoke("desktop_ready",{title:"EchemSpan"});
      config.probe=probe;
      const legacy=config.paths.length===1&&/\.(tafelproj|esproj)$/i.test(config.paths[0]);
      if(legacy)config.route=await NativeLab.load(invoke,config.en,config.paths[0]);
      const lab=NativeLab.open(root,config,config.route,invoke,null,finish);
      if(!legacy){
        const summary=probe&&config.route==='long_ce'&&config.paths.every(p=>/\.(csv|xlsx)$/i.test(p));
        await lab.add(config.paths,summary?{activation:0}:undefined);
      }
      if(probe)await finish(await lab.probe());
      return;
    }
    let plot,probeLab,probeImport;
    if (config.series) plot = viewer(config);
    else {
      let picking=false,lab=null,section='home';
      async function receive(paths){
        document.body.classList.remove('dragging');
        if(!paths.length||document.querySelector('dialog[open]')||lab||config.importing)return;
        if(!nativeHome)return finish({action:'drop',paths});
        config.importing=true;root.inert=true;
        try{
          const {sets,project,missed,ignored}=await Intake.prepare(invoke,paths,null,config.en,NativeLab.titles,config.intakeProbe);
          if(project){
            const method=await NativeLab.load(invoke,config.en,project);
            if(method)enter(method);
            return {project:method};
          }
          if(!sets?.length)return;
          const count=sets.reduce((sum,set)=>sum+set.paths.length,0);
          if(sets.some(set=>!set.method))throw Error('Select an analysis method / 请选择分析方法');
          const report=[];
          for(const set of sets){
            if(!lab||lab.route!==set.method){
              lab?.dispose();enter(set.method);
            }
            await lab.add(set.paths,set.options,sets.length>1);
            report.push({route:set.method,count:set.paths.length});
          }
          const records=NativeLab.records(config.en);
          if(sets.length>1&&!config.intakeProbe){
            lab.dispose();lab=null;window.receiveDrop=receive;browse('files');
            root.querySelector('.section-title p').textContent=(config.en?'Processed inputs · ':'已处理文件 · ')+count+
              (config.en?'    Select a row to review.':'    点击记录进入对应工作区。');
          }
          return {report,records,missed,ignored};
        }catch(e){
          if(config.intakeProbe)throw e;
          window.alert(String(e));
        }finally{config.importing=false;root.inert=false;}
      }
      probeImport=receive;
      function chooseMethod(){
        const t=(zh,en)=>config.en?en:zh;
        const dialog=document.createElement('dialog');
        dialog.className='advanced';
        const title=document.createElement('h2');
        title.textContent=t('科研绘图模板','Publication templates');
        dialog.append(title);
        const info=document.createElement('p');
        info.textContent=t('为该方法新导入的样品启用论文样式。已有图可在科研绘图设置中切换。','Apply to new samples. Change existing plots in Plot settings.');
        dialog.append(info);
        const list=document.createElement('div');list.className='template-list';
        function option(label,fn){
          const b=document.createElement('button');b.textContent=label;
          b.onclick=()=>{dialog.close();dialog.remove();fn();};list.append(b);
        }
        for(const [route,name] of config.methods){
          option(name,()=>{(config.publication??={})[route]=true;enter(route);});
        }
        option(t('管理 Tafel 个人模板','Tafel personal presets'),()=>{enter('tafel');lab.run('presets');});
        option(t('新样品恢复默认样式','Reset new sample styles'),()=>{config.publication={};});
        option(t('取消','Cancel'),()=>{});
        dialog.append(list);dialog.onclose=()=>dialog.remove();document.body.append(dialog);dialog.showModal();
      }
      probeLab=()=>lab;
      function enter(route) {
        lab=NativeLab.open(root,config,route,invoke,()=>{
          lab=null;
          window.receiveDrop=receive;
          browse(section);
          root.querySelector('.method-card[data-action="'+route+'"]')?.focus();
        },finish);
      }
      async function send(action) {
        if(config.importing)return;
        if(nativeHome && action==='language'){
          localize(config,!config.en);if(!config.probe)localStorage.setItem('echemspan.language',config.en?'en':'zh');browse(section);return;
        }
        if(nativeHome && action==='privacy'){window.openPrivacySettings(config.en,invoke);return;}
        if(nativeHome && action==='help'){LabTools.help(config.en);return;}
        if(nativeHome && action==='templates'){chooseMethod();return;}
        if(nativeHome && action==='demo'){
          if(picking)return;
          picking=true;
          try{const path=await invoke('native_demo');enter('tafel');await lab.add([path],{area:1.13,auto:false,bounds:[-.06,-.03,.03,.06]});}
          catch(e){window.alert(String(e));}finally{picking=false;}
          return;
        }
        if(Object.hasOwn(NativeLab.titles,action)){enter(action);return;}
        if(action==='native-project'){
          if(picking)return;
          picking=true;
          try{
            const method=await NativeLab.load(invoke,config.en);
            if(method)enter(method);
          }catch(e){window.alert(String(e));}
          finally{picking=false;}
          return;
        }
        if(action==='native-batch'){enter('tafel');lab.run('batch');return;}
        if (action==='import'||action==='folder') {
          if(picking)return;
          picking=true;
          try {
            const paths=await invoke(action==='folder'?'native_folder':'desktop_pick',{en:config.en});
            if(paths.length)await receive(paths);
          } catch(e) { window.alert(String(e)); }
          finally {picking=false;}
          return;
        }
        if (action==='home' || action==='files' || config.systems?.[action]){
          browse(action);return;
        }
        finish({action});
      }
      function browse(action) {
        section=action;
        const additional=NativeLab.records(config.en);
        const display={...config,records:[...config.records,...additional],count:config.count+additional.length};
        window.mountHome(root,display,send);
        if(updates){
          const button=document.createElement('button');
          button.type='button';button.className='side-item';button.dataset.action='updates';
          root.querySelector('.side-bottom').prepend(button);
          updates.mount(button,config.en);
        }
        document.documentElement.lang=config.en?'en':'zh-CN';
        if(action==='home')return;
        const nav=root.querySelectorAll('nav button');
        for(const button of nav){
          const selected=button.dataset.action===action;
          button.classList.toggle('active',selected);
          if(selected)button.setAttribute('aria-current','page');
          else button.removeAttribute('aria-current');
        }
        const text=(z,e)=>config.en?e:z;
        const heading=root.querySelector('.section-title h2');
        const link=root.querySelector('.section-heading button');
        const more=link.cloneNode(false);
        link.replaceWith(more);
        more.onclick=()=>nativeHome&&action!=='files'?browse('home'):finish({action});
        if(action==='files'){
          heading.textContent=text('本次会话的数据文件','Session files');
          heading.nextElementSibling.textContent=text('按文件名、方法或状态查找','Search by name, method or status');
          more.textContent=nativeHome?text('导出记录','Exports'):text('管理文件与导出记录','Manage files and exports');
          if(nativeHome)more.onclick=()=>LabTools.exportsList(invoke,text).catch(e=>window.alert(String(e)));
          const grid=root.querySelector('.method-grid');
          grid.className='records';
          grid.replaceChildren();
          const input=document.createElement('input');
          input.type='search';input.placeholder=text('搜索文件','Search files');input.setAttribute('aria-label',input.placeholder);grid.append(input);
          const list=document.createElement('div');
          grid.append(list);
          input.oninput=()=>{
            list.replaceChildren();
            for(const record of display.records){
              if(!record.join(' ').toLowerCase().includes(input.value.toLowerCase()))continue;
              const row=document.createElement('div');row.title=record[1];
              if(record[4]&&Object.hasOwn(NativeLab.titles,record[4])){
                row.tabIndex=0;row.setAttribute('role','button');
                row.onclick=()=>{NativeLab.select(record[4],record[1]);enter(record[4]);};
                row.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();row.click();}};
              }
              for(const field of [record[0],record[2],record[3]]){
                const cell=document.createElement('span');cell.textContent=field;row.append(cell);
              }
              list.append(row);
            }
            if(!list.children.length)list.textContent=text('暂无匹配文件','No matching files');
          };
          input.oninput();
        } else {
          const [name,routes]=config.systems[action];
          heading.textContent=name;
          heading.nextElementSibling.textContent=text("选择分析方法","Choose a method");
          more.textContent=text('查看全部方法','View all methods');
          for(const card of root.querySelectorAll('.method-card'))card.hidden=!routes.includes(card.dataset.action);
        }
      }
      browse('home');
      window.receiveDrop=receive;
      document.addEventListener('keydown', e => {
        if (!lab && e.ctrlKey && e.key.toLowerCase()==='o') { e.preventDefault();send('import'); }
      });
    }
    const probe = await invoke('desktop_ready',{title:'EchemSpan  ·  '+config.title});
    if (!probe) {
      if(updates&&!config.series)updates.start();
      if(nativeHome&&config.paths?.length)await probeImport(config.paths);
      return;
    }
    config.probe=true;
    if(config.intakeProbe){
      const report=await probeImport(config.paths);
      if(!report)throw Error('No test input');
      await finish(report);return;
    }
    if (plot) {
      const {canvas,chart,points,image} = plot;
      await image.decode();
      const initial = canvas.toDataURL();
      chart.zoom(.5);
      const changed = initial !== canvas.toDataURL();
      chart.reset();
      await finish({points,changed,restored:initial===canvas.toDataURL(),image:initial,
        series:config.series.map(s=>[s.n,s.axis,s.x[0],s.y[0],s.x[s.n-1],s.y[s.n-1]])});
    } else {
      const buttons = Array.from(root.querySelectorAll('button'));
      const body = root.getBoundingClientRect();
      const sections={};
      for(const key of ['half','symmetric','full','common','files','home']){
        root.querySelector('nav [data-action="'+key+'"]').click();
        sections[key]=root.querySelectorAll('.method-card:not([hidden])').length;
      }
      const routes=[];
      for(const key of config.methods.map(m=>m[0])){
        root.querySelector('.method-card[data-action="'+key+'"]').click();
        if(!root.querySelector('.lab .result'))throw Error(key);
        if(nativeHome&&config.classicLayout===true&&(!root.classList.contains('classic-layout')||
          !root.querySelector('.lab-inspector form')||root.querySelector('.record-dock').clientHeight<40))
          throw Error('Classic layout not activated for '+key);
        routes.push(key);
        root.querySelector('.bar button').click();
      }
      if(nativeHome){
        const originalTheme=document.documentElement.dataset.theme;
        for(const theme of ['light','dark'])for(const english of [false,true]){
          document.documentElement.dataset.theme=theme;
          const updatePanel=updates.open(english);
          await updatePanel.updateReady;
          if(!updatePanel.open||updatePanel.scrollWidth>updatePanel.clientWidth+1||
            updatePanel.querySelector('input').disabled)throw Error('Update settings unavailable');
          updatePanel.close();
        }
        if(originalTheme==null)delete document.documentElement.dataset.theme;
        else document.documentElement.dataset.theme=originalTheme;
        // Self-test settings use the temporary probe profile. Never call GitHub.
        const paused=await invoke('update_preference',{action:'disable'});
        const resumed=await invoke('update_preference',{action:'enable'});
        if(paused.enabled||!resumed.enabled||resumed.lastCheck!==null)throw Error('Update preferences failed');
        root.querySelector('[data-action="language"]').click();
        root.querySelector('[data-action="language"]').click();
        for(const english of [false,true]){
          const mcp=await McpSettings.open(english,invoke);
          const snippet=JSON.parse(mcp.querySelector('textarea').value);
          if(!mcp.open||mcp.scrollWidth>mcp.clientWidth+1||snippet.mcpServers.echemspan.args[0]!=='--mcp')
            throw Error('MCP settings unavailable');
          mcp.close();
        }
        const privacyState=await invoke('privacy_status');
        root.querySelector('[data-action="privacy"]').click();
        const privacy=document.querySelector('dialog.privacy-dialog');
        if(!privacy?.open||typeof privacyState.enabled!=='boolean'||privacy.scrollWidth>privacy.clientWidth+1)
          throw Error('Privacy settings unavailable');
        privacy.close();
        const disabled=await invoke('privacy_set',{enabled:false});
        const cleared=await invoke('privacy_clear');
        const restored=await invoke('privacy_set',{enabled:true});
        if(!privacyState.enabled||disabled.enabled||cleared.enabled||cleared.removed!==0||
          cleared.skipped!==0||!restored.enabled)throw Error('Privacy cleanup test failed');
        root.querySelector('[data-action="help"]').click();
        const help=document.querySelector('dialog.lab-options[open]');
        if(!help||help.querySelectorAll('details').length!==6)throw Error('Missing guide');
        help.close();
        root.querySelector('[data-action="templates"]').click();
        const choices=document.querySelectorAll('.template-list button');
        if(choices.length!==11)throw Error('Missing template choices');
        choices[0].click();
        const demo=await invoke('native_demo');
        const testLab=probeLab();
        await testLab.add([demo],{area:1.13,auto:false,bounds:[-.06,-.03,.03,.06]});
        const stats=await testLab.probe();
        if(!stats.projectMatch||Math.abs(stats.metrics[2][1]-.7293781070910785)>1e-10)throw Error('Demo mismatch');
        testLab.dispose();
      }
      await finish({sections,routes,classicLayout:config.classicLayout===true,labels:buttons.map(b=>b.textContent),width:body.width,height:body.height,
        overflow:document.documentElement.scrollWidth>innerWidth+1});
    }
  }
  start().catch(error => finish({error:String(error)}));
})();

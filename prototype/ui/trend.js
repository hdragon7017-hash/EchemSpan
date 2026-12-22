'use strict';
(function(root){
  const el=(tag,value,cls)=>{
    const e=document.createElement(tag);
    if(value!=null)e.textContent=value;
    if(cls)e.className=cls;
    return e;
  };
  function button(label,action,cls){
    const b=el('button',label,cls);b.type='button';b.onclick=action;return b;
  }
  function select(choices,value){
    const s=el('select');
    for(const [k,label] of choices)s.add(new Option(label,k));
    s.value=value;return s;
  }
  function input(type,value,title){
    const e=el('input');e.type=type;
    if(type==='number')e.step='any';
    if(type==='checkbox')e.checked=!!value;else e.value=value??'';
    if(type==='text')e.maxLength=4096;
    if(title){e.setAttribute('aria-label',title);e.title=title;}
    return e;
  }
  function field(label,control,check=false){
    const row=el('label',null,check?'tr-check':'tr-field');
    const caption=el('span',label);
    if(check)row.append(control,caption);else row.append(caption,control);
    return row;
  }
  function table(headers){
    const table=el('table'),head=table.createTHead().insertRow();
    headers.forEach(h=>{const th=el('th',h);th.scope='col';head.append(th);});
    const body=table.createTBody();
    return {table,row(values){
      const r=body.insertRow();
      for(const value of values){
        const c=r.insertCell();
        if(value instanceof Node)c.append(value);
        else {c.textContent=value==null?'—':typeof value==='number'?TrendPlot.fmt(value,8):value;
          if(typeof value==='number')c.title=String(value);}
      }
      return r;
    }};
  }
  async function open(state,en,invoke){
    TrendData.initialize(state,en);
    const t=TrendData.translate(en),options=state.trend.settings;
    const d=el('dialog',null,'trend-dialog');
    d.setAttribute('aria-labelledby','trend-title');
    const title=el('h2',t('Tafel 趋势分析','Tafel trends'));title.id='trend-title';
    const head=el('header'),body=el('div',null,'tr-body'),controls=el('aside'),panel=el('section');
    const report=el('output',null,'tr-status'),caption=el('div',null,'tr-note');
    report.setAttribute('aria-live','polite');
    const content=el('div',null,'tr-content'),actions=el('footer'),tabs=el('nav',null,'tr-tabs');
    let last=null,analysis=null,plot=null,page=0,view='plot',busy=false;
    const choices=[['plot',t('趋势图','Chart')],['samples',t('样品与分组','Samples and groups')],['summary',t('统计结果','Summary')]];
    tabs.setAttribute('aria-label',t('趋势视图','Trend view'));
    for(const [key,label] of choices){
      const b=button(label,()=>{view=key;render();});
      b.dataset.view=key;tabs.append(b);
    }
    const close=button(t('完成','Done'),()=>d.close(),'tr-done');
    head.append(title,tabs,close);
    const semantic=select([['exchange',t('交换电流密度 j₀','Exchange current j₀')],['corrosion',t('腐蚀电流密度 jcorr','Corrosion current jcorr')]],options.semantic);
    const metric=select(TrendData.metrics.map(k=>[k,TrendData.label(k,options.semantic,en)]),options.metric);
    const mode=select([['categorical',t('分类 · 按分组','Categorical')],['numeric',t('数值 · 按分组和 X','Numeric')]],options.mode);
    const xlabel=input('text',options.x_label);
    const threshold=input('number',options.r_squared_threshold);threshold.min=0;threshold.max=1;
    const filter=input('checkbox',options.exclude_low_r_squared),log=input('checkbox',options.log_y);
    const regression=input('checkbox',options.descriptive_regression);
    const baseline=select([['',t('不比较','None')]],'');
    const xfield=field(t('横轴名称','X-axis label'),xlabel);
    const rfield=field(t('最低 R²','Minimum R²'),threshold);
    const fitfield=field(t('描述性线性回归','Descriptive linear fit'),regression,true);
    const logfield=field(t('对数 Y 轴','Logarithmic Y'),log,true);
    const update=button(t('更新分析','Update analysis'),()=>calculate(),'tr-primary');
    const edit=button(t('编辑样品与分组','Edit samples and groups'),()=>{view='samples';render();});
    controls.append(field(t('分析语义','Interpretation'),semantic),field(t('指标','Metric'),metric),
      field(t('横轴','X axis'),mode),xfield,fitfield,logfield,
      field(t('筛除低 R² 样品','Filter low R²'),filter,true),rfield,
      field(t('基准组','Reference'),baseline));
    const saveKind=select([['excel','Excel · .xlsx'],['png','PNG · 3×'],['svg','SVG'],['pdf',t('矢量 PDF','Vector PDF')]],'excel');
    saveKind.setAttribute('aria-label',t('导出格式','Export format'));
    const save=button(t('导出','Export'),publish,'tr-primary');
    actions.append(update,report,saveKind,save);
    panel.append(content,caption);body.append(controls,panel);d.append(head,body,actions);
    document.body.append(d);
    d.addEventListener('cancel',e=>{if(busy)e.preventDefault();});
    d.addEventListener('close',()=>d.remove(),{once:true});
    d.showModal();
    function status(message,bad=false){report.textContent=message;report.classList.toggle('error',bad);}
    function sync(){
      const numeric=mode.value==='numeric';
      xfield.hidden=fitfield.hidden=!numeric;
      rfield.hidden=!filter.checked;
      logfield.hidden=metric.value!=='density';
      for(const opt of metric.options)opt.text=TrendData.label(opt.value,semantic.value,en);
      update.disabled=busy;
      update.classList.toggle('tr-primary',!analysis);
      save.classList.toggle('tr-primary',!!analysis);
      save.disabled=saveKind.disabled=busy||!analysis;
      for(const c of [...tabs.children,close])c.disabled=busy;
      for(const c of content.querySelectorAll('input,button'))c.disabled=busy;
      edit.disabled=busy;
      for(const c of [metric,semantic,mode,xlabel,filter,regression,threshold,log])c.disabled=busy;
      baseline.disabled=busy||!analysis;
    }
    function invalidate(){
      Object.assign(options,{metric:metric.value,mode:mode.value,semantic:semantic.value,x_label:xlabel.value,
        log_y:log.checked,descriptive_regression:regression.checked,exclude_low_r_squared:filter.checked});
      if(threshold.validity.valid&&Number.isFinite(threshold.valueAsNumber))options.r_squared_threshold=threshold.valueAsNumber;
      if(analysis){
        if(view!=='samples')content.replaceChildren(el('p',t('设置已更改。更新分析后可查看新结果。','Settings changed. Update to see new results.'),'tr-empty'));
        else for(const c of content.querySelectorAll('.tr-reason'))c.textContent='—';
        caption.replaceChildren();
      }
      analysis=plot=last=null;
      status(t('已修改，等待更新','Changes pending'));
      sync();
    }
    for(const c of [semantic,metric,filter,log,regression,threshold,xlabel])c.addEventListener('input',invalidate);
    mode.onchange=()=>{invalidate();if(view==='samples')render();};
    baseline.onchange=()=>{state.trend.baseline_key=baseline.value||null;calculate();};
    function sampleTable(){
      const numeric=mode.value==='numeric',size=50,n=state.items.length;
      const start=page*size,end=Math.min(n,start+size);
      const reasons=new Map(analysis?.excluded.map(([entry,why])=>[entry.record.record_id,why])||[]);
      const records=new Map(TrendData.request(state,en).inputs.map(i=>[i.record.record_id,i.record]));
      const grid=table([t('纳入','Use'),t('来源','Source'),t('显示名','Label'),t('分组','Group'),...(numeric?['X']:[]),
        'j (mA cm⁻²)','R² − / +',t('状态','Status')]);
      grid.table.className='tr-samples';
      for(let i=start;i<end;i++){
        const row=state.items[i].trend,r=records.get(row.id);
        const col=(type,v,k,title)=>{
          const e=input(type,v,title+' · '+r.sample_name);e.name=k;
          e.oninput=()=>{
            row[k]=type==='checkbox'?e.checked:type==='number'?(Number.isFinite(e.valueAsNumber)?e.valueAsNumber:null):e.value;
            invalidate();
          };
          return e;
        };
        const source=el('span',r.sample_name,'tr-source');source.title=r.source_path;
        const branch=r.cathodic_r_squared==null||r.anodic_r_squared==null?'—':
          TrendPlot.fmt(r.cathodic_r_squared,4)+' / '+TrendPlot.fmt(r.anodic_r_squared,4);
        const why=r.reason||reasons.get(r.record_id);
        const reason=el('span',why||(analysis?t('已纳入','Included'):'—'),'tr-reason');
        if(why)reason.classList.add('error');
        const include=col('checkbox',row.include,'include',t('纳入','Include'));
        grid.row([include,source,col('text',row.label,'label',t('显示名','Label')),col('text',row.group,'group',t('分组','Group')),
          ...(numeric?[col('number',row.numeric_x,'numeric_x','X')]:[]),r.density_ma_cm2,branch,reason]);
      }
      const bar=el('div',null,'tr-pager');
      const prev=button(t('上一页','Previous'),()=>{page--;render();}),next=button(t('下一页','Next'),()=>{page++;render();});
      prev.disabled=start===0;next.disabled=end===n;
      bar.append(el('span',(start+1)+' – '+end+' / '+n),prev,next);
      content.append(grid.table);
      caption.append(el('span',numeric?t('相同组名和 X 的样品合并为重复测量。','Replicates share the same group and X.'):
        t('组名相同的样品合并为重复测量。','Samples with identical groups are replicates.')));
      if(n>size)caption.append(bar);
    }
    function summaryTable(){
      const numeric=analysis.settings.mode==='numeric',compare=!!last.baseline_key;
      const corrosion=analysis.settings.semantic==='corrosion';
      const grid=table([t('分组','Group'),...(numeric?['X']:[]),'n',t('均值','Mean'),t('样本 SD','Sample SD'),
        t('平均 j','Mean j'),'CV (%)',...(compare?['j/jref',t('相对变化 (%)','Change (%)'),...(corrosion?['IE (%)','IP (dB)']:[])]:[])]);
      for(const s of analysis.summaries){
        const c=analysis.comparisons[s.key];
        grid.row([s.group,...(numeric?[s.x]:[]),s.count,s.mean,s.sample_sd,s.density_mean,s.density_cv_percent,
          ...(compare?[c.ratio,c.relative_change_percent,...(corrosion?[c.ie_percent,c.ip_db]:[])]:[])]);
      }
      content.append(el('h3',plot.ylabel),grid.table);
      if(analysis.regressions.length){
        const fits=table([t('分组','Group'),t('斜率','Slope'),t('截距','Intercept'),'R²',t('组均值数','Group points')]);
        for(const r of analysis.regressions)fits.row([r.group,r.slope,r.intercept,r.r_squared,r.count]);
        content.append(el('h3',t('描述性线性回归','Descriptive linear fits')),fits.table);
      }
      if(analysis.excluded.length){
        const excluded=table([t('样品','Sample'),t('排除原因','Omission reason')]);
        for(const [i,reason] of analysis.excluded)excluded.row([i.label,reason]);
        content.append(el('h3',t('未纳入','Excluded')),excluded.table);
      }
      caption.append(el('span',t('比较均以电流密度计算，未传播基准或样品的不确定度。','Comparisons use current density without uncertainty propagation.')));
    }
    function render(){
      if(!d.open)return;
      content.replaceChildren();caption.replaceChildren();
      content.className='tr-content tr-'+view;
      for(const b of tabs.children)b.setAttribute('aria-pressed',String(b.dataset.view===view));
      if(view==='samples'){sampleTable();return;}
      if(!analysis){
        content.append(el('p',t('更新分析后查看结果。','Update to see results.'),'tr-empty'));return;
      }
      if(view==='summary'){summaryTable();return;}
      const c=el('canvas');c.setAttribute('role','img');
      c.setAttribute('aria-label',plot.ylabel+' · '+analysis.summaries.length+t(' 个分组点，详情见统计结果',' group points, see Summary for data'));
      TrendPlot.render(c,plot,Math.min(1.75,Math.max(1,root.devicePixelRatio||1),Math.sqrt(12000000/(plot.width*plot.height))));
      const wrap=el('div',null,'tr-chart');
      wrap.append(c);content.append(wrap);
      const note=el('div',t('误差线为样本标准差。单次测量不显示误差线。','Error bars show sample SD. Single observations have no error bar.'));
      const references=new Set(analysis.included.map(r=>String(r.record?.reference_electrode??'').trim()));
      if(analysis.included.length>1&&(references.has('')||references.size>1))
        note.append(t(' 参比电极未填写或不一致，请确认电位是否可比。未自动换算。',' Missing or different reference electrodes. Verify comparability. No potential conversion was applied.'));
      if(plot.skipped)note.append(' '+plot.skipped+t(' 组均值减 SD 不为正，已略去其对数误差线。',' log-scale error bars omitted because mean − SD ≤ 0.'));
      if(plot.illConditioned)note.append(' '+t('X 偏移远大于跨度，请检查回归的数值稳定性。','X offset is large compared with its range. Check numerical stability.'));
      if(options.descriptive_regression&&plot.numeric&&!analysis.regressions.length)
        note.append(' '+t('同组至少需要 3 个不同的 X 才能绘制回归线。','Fits require three distinct X values per group.'));
      caption.append(note,edit);
    }
    async function calculate(){
      if(busy)return;
      busy=true;sync();
      try{
        if(filter.checked&&(!threshold.validity.valid||!Number.isFinite(threshold.valueAsNumber)))
          throw Error(t('R² 阈值必须在 0 到 1 之间。','The R² threshold must be between 0 and 1.'));
        const query=TrendData.request(state,en);
        status(t('正在汇总拟合结果…','Summarizing fits…'));
        // Resolve the reference against the new grouping. Never silently switch
        // to the previous row number after sorting or removing samples.
        const before=query.baseline_key;
        query.baseline_key=null;
        let result=await invoke('workspace_trend',{request:query});
        if(before&&result.summaries.some(s=>s.key===before)){
          query.baseline_key=before;
          result=await invoke('workspace_trend',{request:query});
        }
        state.trend.baseline_key=query.baseline_key;
        baseline.replaceChildren(new Option(t('不比较','None'),''));
        for(const s of result.summaries)baseline.add(new Option(s.group+(s.x!=null?' · '+s.x:''),s.key));
        baseline.value=query.baseline_key||'';
        plot=TrendPlot.scene(result,en);last=query;analysis=result;
        const stale=before&&!query.baseline_key;
        status(t('纳入 ','Included ')+result.included.length+' / '+query.inputs.length+
          '  ·  '+result.summaries.length+t(' 个分组点',' group points')+
          (stale?t('  ·  原基准已失效，请重新选择','  ·  Select a new reference'):''));
        view='plot';render();
      }catch(error){
        last=analysis=plot=null;view='samples';render();status(String(error),true);
      }finally{busy=false;sync();}
    }
    async function publish(){
      if(busy||!analysis||!plot||!last)return;
      busy=true;sync();
      status(t('正在导出…','Exporting…'));
      try{
        let saved;
        if(saveKind.value==='excel')saved=await Advanced.publish(invoke,2,{route:'tafel_trend',trend:last});
        else {
          let bytes;
          if(saveKind.value==='svg')bytes=new TextEncoder().encode(EchemVector(plot));
          else if(saveKind.value==='pdf')bytes=await exportVectorPdf(plot,invoke);
          else {
            const canvas=el('canvas');TrendPlot.render(canvas,plot,3);
            const blob=await new Promise(resolve=>canvas.toBlob(resolve));
            if(!blob)throw Error(t('图像过大，请导出 SVG。','Image is too large. Export SVG instead.'));
            bytes=new Uint8Array(await blob.arrayBuffer());
          }
          saved=await invoke('workspace_save',bytes);
        }
        status(saved?t('已保存','Saved'):t('已取消','Cancelled'));
      }catch(error){status(String(error),true);}
      finally{busy=false;sync();}
    }
    await calculate();
    return {dialog:d,calculate,get analysis(){return analysis;},get plot(){return plot;},get last(){return last;}};
  }
  root.Trend={open};
})(typeof window==='undefined'?globalThis:window);

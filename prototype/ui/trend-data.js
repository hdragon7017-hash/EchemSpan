'use strict';
// Persist edits with the sample, independently of transient workspace indices.
// Numeric results are always read from the last successful Rust fit.
(function (root) {
  const metrics=['density','log_density','potential','beta_anodic','beta_cathodic'];
  const name=path=>String(path||'').split(/[\\/]/).pop();
  const finite=x=>Number.isFinite(x)?x:null;
  const text=v=>typeof v==='string'?v:'';
  const translate=en=>(zh,english)=>en?english:zh;
  function defaults(en){
    return {metric:'density',semantic:'exchange',mode:'categorical',x_label:en?'Condition':'条件',
      exclude_low_r_squared:false,r_squared_threshold:.95,log_y:false,descriptive_regression:false};
  }
  function settings(value,en){
    const result=defaults(en);
    if(value==null)return result;
    if(typeof value!=='object'||Array.isArray(value))throw Error('Invalid trend settings / 趋势设置无效');
    for(const k of Object.keys(result))if(Object.hasOwn(value,k)){
      if(typeof result[k]!==typeof value[k])throw Error('Invalid trend field / 趋势字段无效');
      result[k]=value[k];
    }
    if(!metrics.includes(result.metric)||!['exchange','corrosion'].includes(result.semantic)||
       !['categorical','numeric'].includes(result.mode)||!Number.isFinite(result.r_squared_threshold)||
       result.r_squared_threshold<0||result.r_squared_threshold>1||result.x_label.length>4096)
      throw Error('Invalid trend settings / 趋势设置无效');
    return result;
  }
  function provenance(state,item){
    const i=item.trend?.legacyIndex;
    return i===-1?state.snapshot?.single:Number.isInteger(i)?state.snapshot?.rows?.[i]:null;
  }
  function fitRecord(item,state,en){
    const t=translate(en),data=item.data;
    const [cat=[],ano=[]]=data?.tables?.[1]?.rows||[];
    const [potential,log,density]=[0,1,2].map(i=>finite(data?.metrics?.[i]?.[1]));
    const original=provenance(state,item),meta=item.metadata||original?.metadata||{};
    const cathodic=finite(cat[1]),anodic=finite(ano[1]);
    const status=item.error?t('失败','Failed'):data?t('成功','Success'):t('未分析','Not analyzed');
    const reason=item.error?String(item.error):!data?t('没有可用拟合结果','No fit result is available'):
      !(density>0)||log===null||potential===null?t('拟合结果含非有限或非正电流密度','Fit result contains non-finite or nonpositive current density'):
      !(cathodic<0&&anodic>0)?t('Tafel 斜率无效','Invalid Tafel slope'):'';
    const range=branch=>[branch[5],branch[6]].every(Number.isFinite)?[branch[5],branch[6]]:null;
    const sample=text(meta.sample_name)||text(original?.name)||name(item.path);
    return {record_id:item.trend.id,sample_name:sample,
      source_path:text(original?.source)||(item.embedded?name(item.path):item.path),
      status,reason,area_cm2:finite(item.applied?.area??1.13),
      cathodic_range_v:range(cat),anodic_range_v:range(ano),
      density_ma_cm2:density,log_density:log,potential_v:potential,
      cathodic_slope:cathodic,anodic_slope:anodic,
      cathodic_r_squared:finite(cat[3]),anodic_r_squared:finite(ano[3]),
      experiment_date:text(meta.experiment_date),test_conditions:text(meta.test_conditions),
      reference_electrode:text(meta.reference_electrode),notes:text(meta.notes)};
  }
  function initialize(state,en){
    state.trend??={version:1,settings:defaults(en),baseline_key:null};
    const used=new Set(state.items.map(i=>i.trend?.id).filter(Boolean));
    let serial=0;
    for(const item of state.items){
      if(item.trend)continue;
      let id;
      do{id='S'+String(++serial).padStart(3,'0');}while(used.has(id));
      used.add(id);
      item.trend={id};
      const record=fitRecord(item,state,en);
      Object.assign(item.trend,{include:!record.reason,label:record.sample_name,
        group:id+' '+record.sample_name,numeric_x:null});
    }
    return state;
  }
  function restore(state,doc,en){
    const legacy=doc.legacyImport===true;
    const stored=legacy?state.snapshot?.trend:doc.trend;
    initialize(state,en);
    const rows=state.snapshot?.rows||[];
    const first=legacy?state.items.length-rows.length:0;
    if(legacy&&(first<0||first>1))throw Error('Legacy batch alignment failed');
    if(stored!=null){
      if(stored.version!==1||!Array.isArray(stored.inputs)||stored.inputs.length!==state.items.length-first||
         (stored.baseline_key!=null&&typeof stored.baseline_key!=='string'))
        throw Error('Invalid trend project / 趋势项目无效');
      state.trend={version:1,settings:settings(stored.settings,en),baseline_key:stored.baseline_key||null};
    }
    // Python's make_trend_records disambiguates duplicate paths with #2, #3,
    // etc. Match by those IDs even when the saved input order differs.
    const ids=new Set(),legacyRows=new Map(),legacyIDs=[];
    if(legacy&&stored){
      rows.forEach((sample,i)=>{
        const base=sample.source||('row-'+(i+1));
        let id=base,n=2;
        while(ids.has(id))id=base+'#'+n++;
        ids.add(id);legacyIDs.push(id);
      });
      stored.inputs.forEach((r,order)=>{
        if(!r||!ids.has(r.record_id)||legacyRows.has(r.record_id))
          throw Error('Legacy sample ID mismatch / 原项目趋势样品标识不匹配');
        legacyRows.set(r.record_id,{...r,order});
      });
    }
    state.items.forEach((item,i)=>{
      const row=legacy?legacyRows.get(legacyIDs[i-first]):stored?.inputs?.[i];
      if(legacy){
        item.trend.legacyIndex=i-first;
        const sample=provenance(state,item);
        if(sample?.name)item.trend.label=sample.name;
        // A single fit can be saved alongside a batch. It is not a replicate.
        if(i<first&&rows.length)item.trend.include=false;
      }
      if(!row&&stored&&i>=first)throw Error('Missing trend row / 趋势记录缺失');
      if(!row)return;
      if(!legacy){
        if(!/^S[0-9]{3,9}$/.test(row.id)||ids.has(row.id))throw Error('Invalid trend record ID');
        ids.add(row.id);
        item.trend.id=row.id;
        if(row.sampleName!=null&&row.sampleName!==name(item.path))
          throw Error('Trend sample mismatch / 趋势样品不匹配');
        if(row.legacyIndex!=null&&state.snapshot){
          if(!Number.isInteger(row.legacyIndex)||row.legacyIndex< -1||row.legacyIndex>=rows.length)
            throw Error('Invalid legacy reference');
          item.trend.legacyIndex=row.legacyIndex;
        }
      }
      if(typeof row.label!=='string'||typeof row.group!=='string'||typeof row.include!=='boolean'||
         (row.numeric_x!=null&&!Number.isFinite(row.numeric_x))||row.label.length>4096||row.group.length>4096)
        throw Error('Invalid trend row / 趋势数据无效');
      if(Number.isSafeInteger(row.order)&&row.order>=0)item.trend.order=row.order;
      Object.assign(item.trend,{label:row.label,group:row.group,include:row.include,numeric_x:row.numeric_x??null});
    });
    return state;
  }
  function persist(state){
    if(!state.trend)return undefined;
    initialize(state,false);
    return {...state.trend,settings:{...state.trend.settings},inputs:state.items.map(i=>({...i.trend,sampleName:name(i.path)}))};
  }
  function request(state,en){
    initialize(state,en);
    return {en,settings:settings(state.trend.settings,en),baseline_key:state.trend.baseline_key,
      inputs:state.items.slice().sort((a,b)=>(a.trend.order??Infinity)-(b.trend.order??Infinity)).map(item=>{
        const {include,label,group,numeric_x}=item.trend;
        return {record:fitRecord(item,state,en),include,label,group:group||' ',numeric_x};
      })};
  }
  function value(r,key){
    switch(key){
      case 'density':return r.density_ma_cm2;
      case 'log_density':return r.log_density;
      case 'potential':return r.potential_v;
      case 'beta_anodic':return 1000/Math.abs(r.anodic_slope);
      case 'beta_cathodic':return 1000/Math.abs(r.cathodic_slope);
    }
  }
  function label(key,semantic,en){
    const t=translate(en),j=semantic==='corrosion'?'jcorr':'j₀';
    return {density:j+' (mA cm⁻²)',log_density:'log₁₀['+j+' / (mA cm⁻²)]',
      potential:t('平衡 / 腐蚀电位 (V)','Equilibrium / corrosion potential (V)'),
      beta_anodic:t('阳极 βₐ (mV dec⁻¹)','Anodic βₐ (mV dec⁻¹)'),
      beta_cathodic:t('阴极 βc (mV dec⁻¹)','Cathodic βc (mV dec⁻¹)')}[key];
  }
  root.TrendData={metrics,defaults,initialize,restore,persist,request,value,label,translate};
})(typeof window==='undefined'?globalThis:window);

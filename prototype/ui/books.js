(function(root){
  'use strict';
  const table=(title,headers,rows,units)=>({title,headers,rows,units});
  const lastName=p=>p.split(/[\\/]/).pop();
  const valid=s=>s.x.some((x,i)=>Number.isFinite(x)&&Number.isFinite(s.y[i]));
  const flag=v=>v?'yes':'no';
  function auditAurbach(d,a,source,opts){
    const [ce,qt,qc,qs,n]=d.metrics.map(m=>m[1]),line=d.plots[0].series[0];
    const results=[
      ['CE_avg',ce,'%',null,'100 * (n * Q_C + Q_S) / (n * Q_C + Q_T)'],
      ['n',n,'complete cycles',null,'Completed pairs '+a.stripStep+' / '+a.qcStep],
      ['Q_T',qt,'mAh',a.qtStep,'Measured reservoir deposition'],
      ['Q_C',qc,'mAh',a.qcStep,'Programmed current × duration / 3600'],
      ['Q_S',qs,'mAh',a.qsStep,'Measured final strip to '+a.cutoff+' V'],
      ['Q_C deposition step current',a.current,'mA, programmed'],['Q_C deposition step duration',a.duration,'s, programmed'],
      ['Q_S cutoff voltage',a.cutoff,'V, programmed'],['Initial rest removed',a.offset,'s'],
      ['Initial rest step duration',a.removed?a.steps[0][3]:0,'s'],
      ['Initial rest records removed',a.removed,'records'],['Later rest records retained',a.later,'records'],
      ['Trace duration',line.x.at(-1),'h'],['Reservoir target',a.target,'mAh'],['Reservoir programmed current',a.reservoirCurrent,'mA'],
      ...(opts.area?[['Normalization area',opts.area,'cm²']]:[]),['Input file',null,source],['Origin template',null,'AurbachCE.otpu']
    ].map(r=>[...r,...Array(5-r.length).fill(null)]);
    return [table('Curve',['Time','Voltage','Elapsed after initial rest'],line.x.map((v,i)=>[v,line.y[i],a.elapsed[i]]),['h','V','s']),
      table('Results',['Parameter','Value','Unit / source','BTS program step','Calculation basis'],results),
      table('Steps',['Recorded step','Program step','BTS status','Step duration','Median current','Measured capacity','Final voltage','Records','Aurbach role'],a.steps,['','','','s','mA','mAh','V','',''])];
  }
  function auditHalf(s,a,route,depth){
    const {name,source,data,options,cutoff,onset,color,best,reason,first}=s;
    const status=new Map(data.tables[0].rows.map(row=>[row[0],row[7]]));
    const formal=a.records.filter(r=>r[0]!=null),act=data.params.activation;
    const byCycle=new Map(formal.map(r=>[r[0],r]));
    const area=a.area;
    const j=area&&Number.isFinite(a.programCurrent)?a.programCurrent/area:null;
    const q=area&&Number.isFinite(a.programCapacity)?a.programCapacity/area:null;
    if(route==='long_ce'){
      const inside=n=>n!=null&&n>=first&&n<=cutoff;
      const cycles=a.records.map(([n,id,dep,strip,dp,sp,qd,qs,ce,current,issue])=>
        [name,source,n,id,dep,strip,dp,sp,qd,qs,ce,issue||status.get(n)||(ce==null?'Incomplete':''),n==null?'not assigned to formal sequence':'formal',flag(inside(n))]);
      const line=data.plots[0].series[0],ys=line.y.filter((v,i)=>Number.isFinite(v)&&inside(line.x[i]));
      return [table('Cycles',['Sample','Source','Formal cycle','Instrument cycle','Deposition record step','Stripping record step','Deposition program step','Stripping program step','Deposited capacity','Stripped capacity','Coulombic efficiency','Issue','Phase','Within comparison cutoff'],cycles,['','','','','','','','','mAh','mAh','%','','','']),
        table('PlotRanges',['Sample','Source','Comparison cutoff','Cutoff reason','Suggested onset','Activation count','Activation reason','Current density','Capacity density','Best sample','Formal records','Full valid points','Comparison valid points','Comparison below 0%','Comparison above 110%','Last formal cycle','Layer order (1 = front)','Sample color','Comparison start'],
          [[name,source,cutoff,reason,onset,act,options.activation==null?'Protocol':'Manual',j,q,flag(best),formal.length,line.x.length,ys.length,ys.filter(v=>v<0).length,ys.filter(v=>v>110).length,formal.at(-1)?.[0],depth,color,first]],['','','cycle','','cycle','cycles','','mA/cm²','mAh/cm²','','','','','','','cycle','','','cycle'])];
    }
    const rows=[],selected=[],ids=[],series=data.plots[0].series;
    for(let i=0;i<series.length;i+=2){
      const n=series[i].cycle,r=byCycle.get(n);
      if(!r||series[i+1]?.cycle!==n)throw Error('Unpaired profile / 缺少配对分支');
      selected.push(n);ids.push(r[1]);
      for(const index of [i+1,i]){
        const p=series[index],raw=a.raw[index],dep=index!==i;
        if(raw?.length!==p.x.length)throw Error('Profile audit length mismatch / 原始容量与曲线长度不一致');
        for(let k=0;k<raw.length;k++)rows.push([n,r[1],dep?'Plating':'Stripping',r[dep?2:3],k+1,raw[k],p.x[k],p.y[k],r[8],status.get(n)||'']);
      }
    }
    const over=data.tables[1].rows.map(([phase,...row])=>[['活化','Activation'].includes(phase)?'Activation':'Formal',...row]);
    const audit=[table('BranchData',['Formal cycle','Instrument cycle','Branch','Instrument step','Point','Capacity','Areal capacity','Voltage','CE','Issue'],rows,['cycle','cycle','','','','mAh','mAh/cm²','V','%','']),
      table('Metadata',['Parameter','Value','Unit'],[['Sample',name,''],['Source file',source,''],['Electrode diameter',options.diameter??12,'mm'],['Electrode area',area,'cm²'],['Activation cycles',act,'cycles'],['Decline onset',onset,'cycle'],['Display endpoint',selected.at(-1),'cycle'],['Current density',j,'mA/cm²'],['Capacity density',q,'mAh/cm²'],['Selected formal cycles',selected.join(', '),'cycles'],['Selected instrument cycles',ids.join(', '),'cycles']]),
      table('Overpotentials',['Phase','Cycle','Instrument cycle','Plating plateau','Stripping plateau','Nucleation overpotential','Nucleation dip','Dip areal capacity','Status'],over,['','','','mV','mV','mV','mV','mAh/cm²','']),
      table('OverpotentialMethod',['Extraction method'],[
        ['Plateau: median signed voltage at 50–75% of each branch capacity.'],
        ['Nucleation: plating plateau minus a resolved dip in the first 35% of plating capacity.'],
        ['Minimum prominence and plateau-to-dip difference: 0.5 mV.'],
        ['Unresolved values are blank. Activation and the browsed range are included.'],
        ['Yan et al., Nature Energy (2016), doi:10.1038/nenergy.2016.10']])];
    if(data.params.omitted?.length)audit[1].rows.push(['Skipped formal cycles',data.params.omitted.join(', '),'cycles']);
    return rows.length?audit:audit.slice(1);
  }
  function auditCell(sample,raw,route){
    const {name,source,data,options}=sample;
    if(route.startsWith('symmetric_')){
      const clock=/\.cex$/i.test(source)?'LAND CEX elapsed clock':'Accumulated NDAX step timers';
      return [table('Audit',['Parameter',name],[['Source',source],['Removed prefix (h)',raw.removed],['Pre-plating removed',flag(raw.preplating)],['Missing rows omitted',raw.omitted],['Overlapping clock boundaries',raw.corrections],['Time basis',clock],['Skipped pairs',data.metrics[2][1]],['Polarization method','Half of absolute difference of the two central-50%-time voltage medians'],['Alert rule','First 3 consecutive cycles ≤25% or ≥200% of first 5 valid consecutive cycles per stage. Reference ≥1 mV. Screening only.']]),
        ...data.tables.map((t,i)=>({...t,title:['Polarization','Stages','Alerts'][i]}))];
    }
    const {mass,formation,cycles,omitted}=data.params;
    const picked=new Set(cycles),skipped=new Set(omitted);
    const accepted=raw.records.filter(r=>picked.has(r[0])||skipped.has(r[0]));
    // A requested cycle outside the recording has no instrument row. Keep the
    // request in CycleAudit without fabricating a measurement in Audit.
    if(skipped.size){
      const recorded=new Set(accepted.map(r=>r[0]));
      for(const n of skipped)if(!recorded.has(n))accepted.push([n,null,null,null,null,null,null,null]);
      accepted.sort((a,b)=>a[0]-b[0]);
    }
    return [table('Audit',['Source','Sample','Instrument cycle','Formation','Charge (mAh)','Discharge (mAh)','CE (%)','Active mass (mg)','Cathode loading (mg/cm²)'],
      raw.records.map(([n,id,c,d,ce])=>[source,name,id,flag(n==null),c,d,ce,mass,options.loading??null])),
      table('CycleAudit',['Source','Mass (mg)','Formation cycles','Formal cycle','Instrument cycle','Current (mA)','Charge step','Discharge step','Skipped cycle'],
        (accepted.length?accepted:raw.records).map(([n,id,c,d,ce,ma,cs,ds])=>[source,mass,formation,n,id,ma,cs,ds,skipped.has(n)?n:null]))];
  }
  async function build({entries,route,en,invoke,scene,style={},classicLayout=false}){
    if(typeof classicLayout!=='boolean')throw Error('Invalid classic layout');
    if(!entries.length)throw Error('Select samples / 请选择样品');
    const samples=[],plots=[],ce=route==='long_ce';
    const detailed=route!=='tafel';
    const prepared=entries.map((e,originSampleIndex)=>{
      const {item}=e;
      if(!item?.data||item.error)throw Error('Check sample / 请核对样品');
      const p=item.data.plots[0],s=p.series[0],best=!!e.best;
      const onset=root.Comparison.onsetOf(item);
      const range=ce?root.Comparison.range(s.x.map((x,i)=>[x,s.y[i]]),onset,best):
        route==='cycle_profiles'?root.Comparison.range(item.data.tables[0].rows.map(r=>[r[0],r[6]]),onset):{};
      const first=e.first??1,cutoff=e.cutoff??range.cutoff;
      if(ce&&(!Number.isSafeInteger(first)||!Number.isSafeInteger(cutoff)||first<1||first>cutoff||cutoff>(item.data.tables[0].rows.at(-1)?.[0]??s.x.at(-1))))throw Error('Invalid CE range / 选段超出正式圈范围');
      const customColor=e.originExplicitColor?e.color:item.styles?.[0]?.colors?.[0];
      return {...e,originSampleIndex:e.originSampleIndex??originSampleIndex,originExplicitColor:!!customColor,plot:p,name:e.name||item.metadata?.sample_name||lastName(item.path),color:customColor||e.color||s?.color||'#285f93',
        first,cutoff,best,reason:e.cutoff!=null?'manual':range.reason,onset:ce||route==='cycle_profiles'?range.onset:onset};
    });
    const order=prepared.slice().sort((a,b)=>(b.onset??Infinity)-(a.onset??Infinity));
    for(const [sampleIndex,entry] of prepared.entries()){
      const {item,name,color,first,cutoff,onset,best,reason}=entry;
      const {data}=item,source=item.embedded?lastName(item.path):item.path,options=item.applied||{};
      const sample={name,source,data,options,metadata:item.metadata||{},color,originSampleIndex:entry.originSampleIndex,originExplicitColor:!!entry.originExplicitColor,first,cutoff,onset,best,reason,condition:item.metadata?.test_conditions||'',audit:[]};
      let auditData;
      if(detailed){
        const bytes=await invoke('workspace_analyze',{path:item.path,route,en,options:{...options,_audit:true}});
        const check=JSON.parse(new TextDecoder().decode(bytes));
        if(check.revision!==data.revision||!check.audit||JSON.stringify(check.metrics.map(m=>m[1]))!==JSON.stringify(data.metrics.map(m=>m[1])))throw Error('Source changed. Reimport before export / 数据源已变化，请重新导入');
        auditData=check.audit;
        if(route==='aurbach')sample.audit=auditAurbach(data,check.audit,source,options);
        else if(ce||route==='cycle_profiles')sample.audit=auditHalf(sample,check.audit,route,prepared.length-order.indexOf(entry));
        else sample.audit=auditCell(sample,check.audit,route);
      }
      samples.push(sample);
      if(!ce)for(const [i,plot] of data.plots.entries()){
        const configured=root.Advanced.styleScene(scene(plot,route,i),{publication:true,...item.styles?.[i]});
        configured.originSampleIndex=entry.originSampleIndex;configured.originOverrides=item.styles?.[i]||{};
        configured.series=configured.series.filter(valid);
        if(!configured.series.length)continue;
        if(route==='aurbach'){
          configured.ce=data.metrics[0][1];
          const {area}=options,{current,target}=auditData,qc=data.metrics[2][1];
          if(Number.isFinite(area)&&area>0&&[current,target,qc].every(Number.isFinite)){
            const values=[current/area,target/area,qc/area];
            if(values.every(Number.isFinite))configured.aurbachAnnotations=values;
          }
        }
        if(route.startsWith('full_')&&configured.publication){
          const details=root.Publication.fullDetails(item,route,data.plots[0],{origin:true});
          const condition=i===0?details.condition:details.condition.split('\n').filter(x=>x!=='Current (mA)').join('\n');
          configured.fullCell={name,condition,markers:i===0?details.notes:[]};
          if(classicLayout&&i===0){
            const capacity=configured.series.find(s=>s.axis!==1);
            if(capacity)capacity.label=name;
            if(route==='full_cycling'){
              // Reserve the lower part of the cycling template for conditions.
              // Preserve explicit axis choices and all measured extrema.
              const custom=item.styles?.[0];
              if(!custom?.y){
                const [, ,lo,hi]=configured.limits;
                configured.limits.splice(2,2,Math.min(0,lo),Math.max(1,hi*1.08));
              }
              if(configured.rightLimits&&!custom?.right){
                const [lo,hi]=configured.rightLimits;
                configured.rightLimits=[Math.min(0,lo),Math.max(110,hi)];
              }
            }
          }
          if(classicLayout&&i===0&&details.notes.length&&!item.styles?.[0]?.y){
            const [,,lo,hi]=configured.limits;
            configured.limits[3]=hi+.17*(hi-lo);
          }
        }
        plots.push(configured);
      }
    }
    if(entries.length>1&&(route.startsWith('symmetric_')||route.startsWith('full_'))){
      const index=route.startsWith('symmetric_')?1:0;
      for(let i=index;i>=0;i--){
        const inputs=prepared.filter(e=>e.item.data.plots[i]).map(e=>({...e,plot:e.item.data.plots[i]}));
        if(!inputs.length)continue;
        const base=root.Comparison.combine(inputs,route,scene,i);
        if(route.startsWith('symmetric_'))base.limits[0]=0;
        const overlay=root.Advanced.styleScene(base,{publication:true,colors:base.series.map(s=>s.color),...i===0?style:{}});
        overlay.originOverrides=i===0?style:{};plots.unshift(overlay);
      }
    }
    if(ce){
      for(const full of [false,true]){
        const inputs=full?prepared.map(e=>({...e,cutoff:null,first:null})):prepared;
        const base=root.Comparison.combine(inputs,route,scene);
        const styles=entries.length===1?{...entries[0].item.styles?.[0],...style}:{...style};
        if(full)delete styles.x;
        const configured=root.Advanced.styleScene(base,{publication:true,colors:base.series.map(s=>s.color),...styles});
        if(full){
          const y=base.limits.slice(2);configured.limits.splice(2,2,Math.min(y[0],configured.limits[2]),Math.max(y[1],configured.limits[3]));
        }
        configured.originOverrides=styles;
        plots.push({...configured,title:full?'Full range':'Comparison'});
      }
    }
    if(!plots.length)throw Error('No finite curves / 没有有效曲线');
    return {route,en,samples,plots,classicLayout};
  }
  root.NativeBooks={build,auditHalf,auditAurbach};
  if(typeof module!=='undefined')module.exports=root.NativeBooks;
})(typeof window==='undefined'?globalThis:window);

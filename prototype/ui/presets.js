(function(root){
  'use strict';
  function merge(doc,existing,active){
    const invalid=()=>{throw Error('Invalid legacy template file / 旧模板文件格式无效，未更改本地模板');};
    if(doc?.format!=='tafel-analyzer-parameter-templates'||doc.version!==1||!Array.isArray(doc.templates)||doc.templates.length>200)invalid();
    const names=new Set(),lookup=new Map(existing.map(p=>[p.name.toLowerCase(),p])),next=existing.slice();
    const number=n=>{
      if(typeof n!=='number'&&!(typeof n==='string'&&/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(n.trim())))invalid();
      const v=Number(n);if(!Number.isFinite(v))invalid();return v;
    };
    function pair(x){if(!Array.isArray(x)||x.length!==2)invalid();const v=x.map(number);if(v[0]>=v[1])invalid();return v;}
    let startup=null;
    for(const row of doc.templates){
      if(typeof row?.name!=='string')invalid();
      const name=row.name.trim(),key=name.toLowerCase(),area=number(row.area_cm2);
      if(!name||name.length>80||/[<>:"/\\|?*\u0000-\u001f]/.test(name)||names.has(key)||area<=0)invalid();
      names.add(key);
      const preset={name,options:{area,auto:false,bounds:[...pair(row.cathodic_range_v),...pair(row.anodic_range_v)]},style:{exportRange:pair(row.export_range_v)}};
      if(!lookup.has(key)){next.push(preset);lookup.set(key,preset);}
      if(doc.startup_default!=null&&typeof doc.startup_default==='string'&&key===doc.startup_default.trim().toLowerCase()){
        if(lookup.get(key)===preset)startup=name;
      }
    }
    if(doc.startup_default!=null&&(typeof doc.startup_default!=='string'||!names.has(doc.startup_default.trim().toLowerCase())))invalid();
    if(next.length>400)throw Error('Too many templates / 模板总数超过 400');
    return {values:next,active:active||startup,added:next.length-existing.length};
  }
  root.LegacyPresets={merge};
  if(typeof module!=='undefined')module.exports=root.LegacyPresets;
})(typeof window==='undefined'?globalThis:window);

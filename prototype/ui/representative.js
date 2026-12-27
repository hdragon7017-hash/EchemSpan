(function(root){
  'use strict';
  const colors=['#97b4cd','#8b0800','#e51800','#ff3e1c','#ff5b00','#ff9000'];
  const valid=n=>Number.isSafeInteger(n)&&n>0;
  const error=message=>{throw new Error(message);};
  function roundEven(n){const floor=Math.floor(n),fraction=n-floor;return fraction<.5?floor:fraction>.5?floor+1:floor+(floor%2);}
  function pick(numbers,onset){
    if(!Array.isArray(numbers)||!numbers.length)error('No available cycles / 没有可用循环');
    if(numbers.some(n=>!valid(n))||new Set(numbers).size!==numbers.length)error('Cycle numbers must be distinct positive integers / 循环号须为互不重复的正整数');
    if(onset!=null&&!valid(onset))error('Invalid decline onset / 下降起点无效');
    const all=[...numbers].sort((a,b)=>a-b),first=all[0];
    const endpoint=onset==null?all[all.length-1]:all.reduce((best,n)=>Math.abs(n-onset)<Math.abs(best-onset)?n:best,all[0]);
    const candidates=all.filter(n=>n<=endpoint);if(candidates.length<=5)return candidates;
    // Legacy algorithm normalizes the start of a browsed range to cycle 1.
    const end=endpoint-first+1,gap=(end-1)/4;
    const quanta=[[400,100],[150,50],[30,10],[30,5],[1,1]].filter(([limit])=>end>=limit).map(([,q])=>q);
    let targets=[];
    for(const q of quanta){
      targets=[1,2,3].map(i=>roundEven((1+gap*i)/q)*q);
      const anchors=[1,...targets,end];
      if(anchors.slice(1).every((x,i)=>x-anchors[i]>=.5*gap&&x-anchors[i]<=1.5*gap))break;
    }
    const selected=new Set([first,endpoint]);
    for(const target of targets){const actual=target+first-1;let best=null;for(const n of candidates){if(selected.has(n))continue;if(best===null||Math.abs(n-actual)<Math.abs(best-actual))best=n;}selected.add(best);}
    return [...selected].sort((a,b)=>a-b);
  }
  // suggest_points uses the first measured rapid zero when it precedes the
  // sustained-decline estimate. Search all valid formal CE points, not only
  // cycles with currently loaded profile branches.
  function rapidOnset(points,onset){
    let preceding=null,zero=null;
    for(let j=0;j<points.length&&zero===null;j++)if(points[j][1]===0){
      for(let k=j-1;k>=Math.max(0,j-3);k--)if(points[j][0]-points[k][0]<=3&&points[k][1]>=50){preceding=points[k][0];zero=points[j][0];break;}
    }
    if(zero!==null&&(onset===null||zero<onset))return (points.find(([n,y])=>n>preceding&&n<=zero&&y<50)||[zero])[0];
    return onset;
  }
  function ordinal(n){const mod=n%100,suffix=mod>=10&&mod<=20?'th':({1:'st',2:'nd',3:'rd'}[n%10]||'th');return n+suffix;}
  function parse(selection){
    if(typeof selection!=='string')error('Enter cycle numbers separated by commas / 请输入逗号分隔的循环号');
    if(!selection.trim())return null;
    const parts=selection.split(/[,，]/).map(x=>x.trim());
    if(parts.some(x=>!/^\d+$/.test(x)))error('Cycle numbers must be distinct positive integers / 循环号须为互不重复的正整数');
    const nums=parts.map(Number);if(nums.some(n=>!valid(n))||new Set(nums).size!==nums.length)error('Cycle numbers must be distinct positive integers / 循环号须为互不重复的正整数');
    return nums.sort((a,b)=>a-b);
  }
  function select(item,selection){
    const plot=item?.data?.plots?.[0];if(!Array.isArray(plot?.series)||!plot.series.length)error('No available profile data / 没有可用的充放电曲线');
    const groups=new Map();
    for(const s of plot.series){if(!valid(s?.cycle))error('Profile cycle number is invalid / 曲线循环号无效');if(!groups.has(s.cycle))groups.set(s.cycle,[]);groups.get(s.cycle).push(s);}
    const paired=n=>{const group=groups.get(n);return group?.length===2&&group.every(s=>Array.isArray(s.x)&&Array.isArray(s.y)&&s.x.length>=2&&s.x.length===s.y.length&&s.x.every(Number.isFinite)&&s.y.every(Number.isFinite));};
    let chosen=parse(selection);
    if(chosen===null){
      const table=item.data.tables?.[0],headers=table?.headers,rows=table?.rows;
      if(!Array.isArray(headers)||!Array.isArray(rows))error('CE records unavailable; select cycles manually / 缺少效率记录，请手动选圈');
      const cycleIndex=headers.indexOf('Cycle'),ceIndex=headers.indexOf('CE (%)');
      if(cycleIndex<0||ceIndex<0)error('CE records unavailable; select cycles manually / 缺少效率记录，请手动选圈');
      const available=[];for(const row of rows){if(Array.isArray(row)&&valid(row[cycleIndex])&&Number.isFinite(row[ceIndex])&&paired(row[cycleIndex]))available.push(row[cycleIndex]);}
      if(new Set(available).size!==available.length)error('Duplicate cycle records / 循环记录重复');
      const first=item.applied?.from??1;if(!valid(first))error('Invalid first cycle / 起始圈号无效');
      if(!available.includes(first))error('Start cycle is incomplete; select cycles manually / 起始圈不完整，请手动选圈');
      const metric=(item.data.metrics||[]).find(row=>Array.isArray(row)&&(row[0]==='Decline onset'||row[0]==='下降起点'));
      if(!metric)error('Decline onset is unavailable; select cycles manually / 缺少下降起点信息，请手动选圈');
      if(metric[1]!==null&&!valid(metric[1]))error('Invalid decline onset / 下降起点无效');
      const points=rows.filter(row=>Array.isArray(row)&&valid(row[cycleIndex])&&Number.isFinite(row[ceIndex])).map(row=>[row[cycleIndex],row[ceIndex]]);
      chosen=pick(available.filter(n=>n>=first),rapidOnset(points,metric[1]));
    }
    const missing=chosen.filter(n=>!paired(n));if(missing.length)error('Selected cycles lack complete paired profiles: '+missing.join(', ')+' / 所选圈缺少完整配对曲线');
    const series=[];chosen.forEach((n,i)=>groups.get(n).forEach((s,j)=>series.push({...s,x:s.x.slice(),y:s.y.slice(),color:colors[i%colors.length],label:j===0?ordinal(n):''})));
    const plots=item.data.plots.slice();plots[0]={...plot,series};
    return {...item,applied:{...item.applied,cycles:chosen.slice()},data:{...item.data,plots}};
  }
  // Export may request a cycle that was not part of the current preview.
  // Resolve it against the same source and range, without changing the workspace.
  async function forExport(item,selection,invoke,en){
    const requested=parse(selection);
    if(!requested&&!item.applied?.cycles)return select(item,'');
    const options={...item.applied};
    if(requested)options.cycles=requested;
    else delete options.cycles;
    const bytes=await invoke('workspace_analyze',{path:item.path,route:'cycle_profiles',options,en});
    const data=JSON.parse(new TextDecoder().decode(bytes));
    if(data.revision!==item.data.revision)error('Source changed. Reimport before export / 数据源已变化，请重新导入');
    const source={...item,applied:options,data};
    if(!requested)return select(source,'');
    if(!data.params.cycles.length)return source;
    const styled=select(source,data.params.cycles.join(','));
    return {...styled,applied:options};
  }
  root.Representative={pick,select,forExport};if(typeof module!=='undefined')module.exports=root.Representative;
})(typeof window==='undefined'?globalThis:window);


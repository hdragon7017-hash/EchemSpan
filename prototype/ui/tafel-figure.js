(function(root){
  'use strict';
  const palette=['#1f77b4','#ff7f0e','#2ca02c','#d62728','#9467bd','#8c564b','#e377c2','#7f7f7f'];
  const number=Number.isFinite;
  const fail=()=>{throw Error('Invalid Tafel result / Tafel 数据或拟合结果无效');};
  function measurements(data){
    const raw=data?.plots?.[0]?.series?.[0];
    if(!raw||!Array.isArray(raw.x)||!Array.isArray(raw.y)||!raw.x.length||raw.x.length!==raw.y.length||
       !raw.x.every(number)||!raw.y.every(number))fail();
    return {x:raw.x.slice(),y:raw.y.slice()};
  }
  function fit(data){
    const rows=data?.tables?.[1]?.rows, metrics=data?.metrics;
    if(!Array.isArray(rows)||rows.length!==2||!Array.isArray(metrics)||metrics.length<2)fail();
    const eq=metrics[0]?.[1], y=metrics[1]?.[1];
    if(!number(eq)||!number(y))fail();
    const branches=rows.map(row=>{
      if(!Array.isArray(row)||row.length<7||![row[1],row[2],row[5],row[6]].every(number)||row[5]>=row[6])fail();
      const [slope,intercept,lo,hi]=[row[1],row[2],Math.min(row[5],eq),Math.max(row[6],eq)];
      const atEq=slope*eq+intercept;
      if(!number(atEq)||Math.abs(atEq-y)>1e-9*Math.max(1,Math.abs(atEq),Math.abs(y)))fail();
      const step=(hi-lo)/119;
      if(!number(step)||step<=0)fail();
      const x=Array.from({length:120},(_,i)=>i===119?hi:lo+step*i);
      const ys=x.map(v=>slope*v+intercept);
      if(!x.every(number)||!ys.every(number))fail();
      return {x,y:ys};
    });
    return {eq,y,branches};
  }
  function series(entries,mode,lineWidth=1.6){
    if(!Array.isArray(entries)||!entries.length||!['both','raw','fit'].includes(mode)||
       !number(lineWidth)||lineWidth<.2||lineWidth>16)fail();
    const out=[],single=entries.length===1;
    for(const [i,entry] of entries.entries()){
      const data=entry?.item?.data;
      const raw=measurements(data);
      const label=typeof entry.name==='string'&&entry.name.trim()?entry.name.trim():'Sample';
      if(entry.color!=null&&(typeof entry.color!=='string'||!/^#[\da-f]{6}$/i.test(entry.color)))fail();
      const color=entry.color||palette[i%palette.length];
      const pending=!!entry.item.pending||data?.params?.preview===true;
      if(single&&pending&&mode!=='raw')throw Error('Current Tafel fit required / 当前样品尚无有效拟合');
      // Read only the applied fit: never infer coefficients from plotted lines.
      const fitted=mode!=='raw'&&!pending?fit(data):null;
      if(mode!=='fit')out.push({...raw,color,width:lineWidth,marker:'circle',
        radius:Math.max(single?2.5:2.2,lineWidth*(single?2.1:1.9))/2,
        label:single?`${label} data`:label});
      if(fitted){
        const fitColor=single?'#ff7f0e':color;
        for(let branch=0;branch<2;branch++)out.push({...fitted.branches[branch],color:fitColor,
          width:lineWidth,marker:'none',label:`${label} ${branch?'anodic':'cathodic'} fit`});
        out.push({x:[fitted.eq],y:[fitted.y],color:fitColor,width:0,marker:'x',
          radius:Math.sqrt(48)/2,label:`${label} E_eq`});
      }
    }
    if(!out.length)throw Error('No current Tafel fits / 没有有效拟合');
    return out;
  }
  root.TafelFigure={series};
  if(typeof module!=='undefined')module.exports=root.TafelFigure;
})(typeof window==='undefined'?globalThis:window);

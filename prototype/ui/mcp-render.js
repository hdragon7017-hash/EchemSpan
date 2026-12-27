(function(root){
  'use strict';
  function extent(series,key,axis){
    let lo=Infinity,hi=-Infinity;
    for(const s of series){
      if(axis!==undefined&&(s.axis||0)!==axis)continue;
      for(const v of s[key])if(Number.isFinite(v)){lo=Math.min(lo,v);hi=Math.max(hi,v);}
    }
    if(!Number.isFinite(lo))return [0,1];
    const pad=(hi-lo||Math.abs(hi)||1)*.05;
    return [lo-pad,hi+pad];
  }
  // Match workspace.js scene construction, including explicit plot limits.
  function scene(plot,route,index){
    const series=plot.series,hasRight=series.some(s=>s.axis===1),outside=series.filter(s=>s.label).length>=3;
    const y=extent(series,'y',0),x=extent(series,'x'),right=extent(series,'y',1);
    if(index===0&&route.startsWith('full_')){y[0]=Math.min(0,y[0]);right[0]=Math.min(0,right[0]);right[1]=Math.max(110,right[1]);}
    return {...plot,route,plotIndex:index,adaptiveType:true,width:1120,height:650,box:[88,32,1120-(outside?230:hasRight?88:35),588],
      limits:plot.limits||[...x,...y],rightLimits:hasRight?right:null,outside,grid:plot.grid??true};
  }
  async function build(input){
    const {route,items}=input;
    const entries=items.map(({path,name,options,data},originSampleIndex)=>({name,item:{path,applied:options,data},originSampleIndex}));
    if(route==='tafel')return root.Advanced.tafelOrigin(entries[0].item);
    // NativeBooks requests audit per item; Rust already analyzed both versions and
    // verified their source revision and metric values before exposing them here.
    let next=0;
    const invoke=async (command,args)=>{
      const item=items[next++];
      if(command!=='workspace_analyze'||!item||args.path!==item.path||args.route!==route||args.en!==false||args.options._audit!==true)throw Error('Unexpected audit request');
      return new TextEncoder().encode(JSON.stringify(item.audit));
    };
    const book=await root.NativeBooks.build({entries,route,en:false,invoke,scene,classicLayout:false});
    if(next!==items.length)throw Error('Missing audit request');
    return root.Advanced.originBook(book);
  }
  if(typeof module!=='undefined')module.exports={scene,build};
  if(typeof window!=='undefined'&&window.__TAURI__){
    const invoke=window.__TAURI__.core.invoke;
    (async()=>{
      try{const input=JSON.parse(new TextDecoder().decode(await invoke('mcp_render_input')));await invoke('mcp_render_finish',{payload:await build(input),error:null});}
      catch(error){await invoke('mcp_render_finish',{payload:null,error:String(error?.message||error)});}
    })();
  }
})(globalThis);

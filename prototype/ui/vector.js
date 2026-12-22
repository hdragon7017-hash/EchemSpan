'use strict';
// Record the chart renderer's drawing commands as editable SVG elements.
// Keep the same plot layout, transforms, clipping, axis formatting and series order.
(function(root){
  const escape=value=>String(value).replace(/[\x00-\x08\x0B\x0C\x0E-\x1F]/g,'')
    .replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
  function vector(scene){
    const out=['<svg xmlns="http://www.w3.org/2000/svg" width="'+scene.width+'" height="'+scene.height+'" viewBox="0 0 '+scene.width+' '+scene.height+'">'];
    const stack=[];
    let path=[],circle=null,serial=0;
    const measure=typeof document==='undefined'?null:document.createElement('canvas').getContext('2d');
    function coord(n){
      if(!Number.isFinite(n))throw Error('Invalid SVG coordinate / 矢量图坐标超出范围');
      return String(+n.toFixed(5));
    }
    function paint(style){
      if(circle)out.push('<circle '+circle+' '+style+'/>');
      else if(path.length)out.push('<path d="'+path.join('')+'" '+style+'/>');
    }
    const ctx={
      fillStyle:'#000',strokeStyle:'#000',lineWidth:1,dash:[],font:'12px sans-serif',
      textAlign:'left',textBaseline:'top',transform:'',clipId:null,
      setTransform(){this.transform='';},
      translate(x,y){this.transform+='translate('+coord(x)+' '+coord(y)+') ';},
      rotate(angle){this.transform+='rotate('+coord(angle*180/Math.PI)+') ';},
      save(){stack.push({...this});},
      restore(){
        const state=stack.pop();
        if(this.clipId!==state.clipId)out.push('</g>');
        Object.assign(this,state);
      },
      setLineDash(values){this.dash=values;},
      beginPath(){path=[];circle=null;},
      moveTo(x,y){path.push('M'+coord(x)+' '+coord(y));},
      lineTo(x,y){path.push('L'+coord(x)+' '+coord(y));},
      arc(x,y,r){circle='cx="'+coord(x)+'" cy="'+coord(y)+'" r="'+coord(r)+'"';},
      rect(x,y,w,h){this.rectangle='<rect x="'+coord(x)+'" y="'+coord(y)+'" width="'+coord(w)+'" height="'+coord(h)+'"';},
      clip(){
        this.clipId='plot'+(++serial);
        out.push('<defs><clipPath id="'+this.clipId+'">'+this.rectangle+'/></clipPath></defs><g clip-path="url(#'+this.clipId+')">');
      },
      fillRect(x,y,w,h){this.rect(x,y,w,h);out.push(this.rectangle+' fill="'+escape(this.fillStyle)+'"/>');},
      strokeRect(x,y,w,h){this.rect(x,y,w,h);out.push(this.rectangle+' fill="none" stroke="'+escape(this.strokeStyle)+'" stroke-width="'+coord(this.lineWidth)+'"/>');},
      stroke(){
        const dash=this.dash.length?' stroke-dasharray="'+this.dash.map(coord).join(' ')+'"':'';
        paint('fill="none" stroke="'+escape(this.strokeStyle)+'" stroke-width="'+coord(this.lineWidth)+'"'+dash);
      },
      fill(){paint('fill="'+escape(this.fillStyle)+'"');},
      fillText(text,x,y,maxWidth){
        const anchor=({right:'end',center:'middle'})[this.textAlign]||'start';
        const baseline=({top:'text-before-edge',middle:'central',bottom:'text-after-edge'})[this.textBaseline]||'auto';
        let fit='';
        if(measure&&maxWidth>0){
          measure.font=this.font;
          if(measure.measureText(text).width>maxWidth)fit=' textLength="'+coord(maxWidth)+'" lengthAdjust="spacingAndGlyphs"';
        }
        out.push('<text x="'+coord(x)+'" y="'+coord(y)+'" transform="'+this.transform+'" text-anchor="'+anchor+
          '" dominant-baseline="'+baseline+'" style="font:'+escape(this.font)+'" fill="'+escape(this.fillStyle)+'"'+fit+'>'+escape(text)+'</text>');
      }
    };
    const canvas={getContext:()=>ctx,addEventListener(){},removeEventListener(){}};
    if(scene.trend)root.TrendPlot.paint(ctx,scene);
    else {
      const chart=root.EchemChart.mount(canvas,{...scene,exportScale:1,vector:true});
      chart.destroy();
    }
    if(stack.length)throw Error('Unbalanced SVG drawing state');
    out.push('</svg>');
    return out.join('');
  }
  root.EchemVector=vector;
})(typeof window==='undefined'?globalThis:window);

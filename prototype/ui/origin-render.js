'use strict';
// An SVG is only decoded as an inert image. Never install it in the document.
(async()=>{
  const {invoke}=window.__TAURI__.core;
  async function image(svg){
    const safe=OriginPreview.clean(svg);
    const reader=new FileReader();
    const url=await new Promise((resolve,reject)=>{
      reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(reader.error);
      reader.readAsDataURL(new Blob([safe],{type:'image/svg+xml'}));
    });
    const img=new Image();
    img.src=url;await img.decode();
    if(!(img.naturalWidth>0&&img.naturalHeight>0))throw Error('Empty SVG');
    return img;
  }
  let png='';
  try {
    const panels=JSON.parse(new TextDecoder().decode(await invoke('preview_panels')));
    const images=await Promise.all(panels.map(image));
    const w=images.length===2?1400:2400;
    const heights=images.map(im=>Math.round(w*im.naturalHeight/im.naturalWidth));
    const h=Math.max(...heights);
    if(!heights.every(v=>v>0&&v<=6400))throw Error('Invalid image height');
    const canvas=document.createElement('canvas');
    canvas.width=w*images.length;canvas.height=h;
    const g=canvas.getContext('2d');g.fillStyle='white';g.fillRect(0,0,canvas.width,h);
    images.forEach((im,i)=>g.drawImage(im,i*w,0,w,heights[i]));
    png=canvas.toDataURL('image/png').split(',')[1];
  }catch(e){console.error('Preview rendering failed');}
  await invoke('preview_done',{png});
})();

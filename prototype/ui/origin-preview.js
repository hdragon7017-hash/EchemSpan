'use strict';
(function(root){
  const ns='http://www.w3.org/2000/svg';
  const number='[-.\\d]+';
  const segment=new RegExp('^M\\s+('+number+'),('+number+')\\s+L\\s+('+number+'),('+number+')$');
  function isOverline(label,path){
    if(!path || path.tag!=='path' || !String(path.style||'').includes('stroke-linecap:butt'))return false;
    const match=segment.exec(path.d||'');if(!match)return false;
    const transform=label.transform||'';
    if(transform&&!/^matrix\([^()]*\)$/.test(transform))return false;
    const matrix=transform?transform.slice(7,-1).trim().split(/\s+/).map(Number):[1,0,0,1,0,0];
    if(matrix.length!==6||!matrix.every(Number.isFinite))return false;
    const [ax,ay,nx,ny,ox,oy]=matrix;
    const x=Number(label.x||0),y=Number(label.y||0),size=Number(label.fontSize||0);
    const [x0,y0,x1,y1]=match.slice(1).map(Number);
    if(![x,y,size,x0,y0,x1,y1].every(Number.isFinite))return false;
    const tx=ax*x+nx*y+ox,ty=ay*x+ny*y+oy;
    const offset=(tx-x0)*nx+(ty-y0)*ny,start=(x0-tx)*ax+(y0-ty)*ay;
    const along=(x1-x0)*ax+(y1-y0)*ay,across=(x1-x0)*nx+(y1-y0)*ny;
    // Origin 2024 exports SimSun decorations at 45/58, 53/67 or 81/104 em.
    // Only accept the extra band on Origin-tagged labels with this typeface.
    const song=label.origin===true&&/^(宋体|SimSun)(,|$)/i.test(label.family||'');
    const decoration=(.80*size<offset&&offset<.91*size)||
      (song&&.765*size<offset&&offset<=.80*size);
    return Math.abs(start)<2&&Math.abs(across)<2&&along>0&&decoration;
  }
  const allowed=new Set('svg g defs path text tspan rect circle ellipse line polyline polygon clipPath mask linearGradient radialGradient stop pattern symbol use title desc style'.split(' '));
  function safeValue(value){
    // CSS escapes, comments and at-rules can hide network references.
    if(/[\\\\]/.test(value)||/\/\*|@|(?:javascript|data|https?|file):/i.test(value))return false;
    const stripped=value.replace(/url\(\s*['"]?#[\w:.-]+['"]?\s*\)/gi,'');
    return !/url\s*\(/i.test(stripped);
  }
  function clean(svgString){
    if(typeof svgString!=='string'||/<!ENTITY\b/i.test(svgString)||/<\?(?!xml\s)/i.test(svgString))throw Error('Invalid SVG');
    const doc=new DOMParser().parseFromString(svgString,'image/svg+xml');
    const svg=doc.documentElement;
    if(!svg||svg.namespaceURI!==ns||svg.localName!=='svg'||doc.querySelector('parsererror'))throw Error('Invalid SVG');
    for(const node of Array.from(doc.childNodes))if(node.nodeType===7)throw Error('Unsafe SVG');
    for(const element of [svg,...svg.querySelectorAll('*')]){
      if(element.namespaceURI!==ns||!allowed.has(element.localName))throw Error('Unsafe SVG element');
      for(const a of Array.from(element.attributes)){
        if(a.namespaceURI==='http://www.w3.org/2000/xmlns/')continue;
        const name=a.localName.toLowerCase();
        if(name.startsWith('on')||name==='base'||name==='src'||!safeValue(a.value))throw Error('Unsafe SVG attribute');
        if(name==='href'&&!/^#[\w:.-]+$/.test(a.value))throw Error('Unsafe SVG reference');
      }
      if(element.localName==='style'&&!safeValue(element.textContent))throw Error('Unsafe SVG style');
    }
    for(const label of svg.querySelectorAll('text')){
      const path=label.nextElementSibling;
      const origin=label.hasAttributeNS('http://www.originlab.com/namespaces/olab','comment');
      if(path&&path.namespaceURI===ns&&isOverline({origin,family:label.getAttribute('font-family'),transform:label.getAttribute('transform'),x:label.getAttribute('x'),y:label.getAttribute('y'),fontSize:label.getAttribute('font-size')},
        {tag:path.localName,style:path.getAttribute('style'),d:path.getAttribute('d')}))path.remove();
    }
    return new XMLSerializer().serializeToString(svg);
  }
  root.OriginPreview={clean,isOverline};
  if(typeof module!=='undefined')module.exports={clean,isOverline};
})(typeof globalThis==='undefined'?this:globalThis);


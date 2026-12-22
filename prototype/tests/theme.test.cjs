const test=require('node:test');
const assert=require('node:assert/strict');
const css=require('node:fs').readFileSync(require('node:path').join(__dirname,'../ui/theme.css'),'utf8');
function luminance(hex){
  const rgb=(hex.length===3?hex.split('').map(x=>x+x):hex.match(/../g)).map(x=>parseInt(x,16)/255)
    .map(s=>s<=0.04045?s/12.92:((s+0.055)/1.055)**2.4);
  return rgb[0]*.2126+rgb[1]*.7152+rgb[2]*.0722;
}
function contrast(a,b){
  const [lo,hi]=[a,b].map(luminance).sort((a,b)=>a-b);
  return (hi+.05)/(lo+.05);
}
for(const [i,match] of [...css.matchAll(/:root(?:\[data-theme="dark"\])?\s*\{([^}]+)\}/g)].entries()){
  test((i?'dark':'light')+' theme text contrast',()=>{
    const colors=Object.fromEntries([...match[1].matchAll(/--(\w+):\s*#([a-f0-9]+)/gi)].map(m=>[m[1],m[2]]));
    for(const text of ['ink','muted','accent','danger']){
      for(const surface of ['surface','bg','tint']){
        const ratio=contrast(colors[text],colors[surface]);
        assert.ok(ratio>=4.5,text+' on '+surface+' = '+ratio);
      }
    }
    assert.ok(contrast('fff',colors.primary)>=4.5);
  });
}
test('theme follows the system and provides keyboard focus',()=>{
  assert.match(css,/:root\[data-theme="dark"\]/);
  assert.match(css,/:focus-visible/);
  assert.match(css,/prefers-reduced-motion/);
});

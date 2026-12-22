'use strict';
(() => {
  const key='echemspan.appearance';
  const system=window.matchMedia('(prefers-color-scheme: dark)');
  const modes=[
    ['light','浅色','Light','M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0'],
    ['dark','深色','Dark','M20.8 14A9 9 0 0 1 10 3.2 9 9 0 1 0 20.8 14Z'],
    ['system','跟随系统','System','M5 4h14q2 0 2 2v9q0 2-2 2H5q-2 0-2-2V6q0-2 2-2M12 17v3M8 20h8']
  ];
  let choice='system';
  function restore(){
    try {
      const value=localStorage.getItem(key);
      choice=modes.some(([id])=>id===value)?value:'system';
    } catch { /* Storage can be disabled. Keep the current session choice. */ }
    apply();
  }
  function sync(button){
    button.setAttribute('aria-pressed',String(button.dataset.appearance===choice));
  }
  function apply(){
    document.documentElement.dataset.theme=choice==='system'?(system.matches?'dark':'light'):choice;
    document.querySelectorAll('.appearance button').forEach(sync);
  }
  restore();
  system.addEventListener('change',apply);
  window.addEventListener('storage',e=>{if(e.key===key||e.key===null)restore();});
  window.appearanceControl=en=>{
    const group=document.createElement('div');
    group.className='appearance';
    group.setAttribute('role','group');
    group.setAttribute('aria-label',en?'Appearance':'外观');
    for(const [id,zh,english,d] of modes){
      const b=document.createElement('button');
      b.type='button';b.dataset.appearance=id;
      b.title=en?english:zh;b.setAttribute('aria-label',b.title);
      const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
      svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
      const path=document.createElementNS(svg.namespaceURI,'path');
      path.setAttribute('d',d);svg.append(path);b.append(svg);
      b.onclick=()=>{
        choice=id;apply();
        try { localStorage.setItem(key,id); } catch { /* Session only. */ }
      };
      sync(b);group.append(b);
    }
    return group;
  };
})();

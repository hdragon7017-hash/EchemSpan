'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const api=require('../ui/updates.js');
class Element{
  constructor(tag){this.tag=tag;this.children=[];this.attributes={};this.dataset={};this.hidden=false;this.disabled=false;this.textContent='';this.classList={toggle(){}};}
  append(...nodes){this.children.push(...nodes);}
  setAttribute(name,value){this.attributes[name]=value;}
  addEventListener(name,fn){this['event_'+name]=fn;}
  showModal(){this.open=true;}
  close(){this.open=false;this.event_close?.();}
  remove(){this.removed=true;}
}
const descendants=e=>[e,...e.children.flatMap(descendants)];
const byClass=(e,cls)=>descendants(e).find(x=>x.className===cls);
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const base=(over={})=>({current:'0.2.0',enabled:true,skipped:null,lastCheck:null,release:null,notify:false,...over});
const release={version:'0.2.1',notes:'<script>unsafe()</script>\nChanges',size:3145728};
test('a failed download offers only the official manual URL and permits retry',async()=>{
  setup();
  const latest={...release,version:'0.2.2'};
  const ui=api.create(async(name,args)=>{
    if(name==='update_status')return base({current:'0.2.1',release:latest});
    if(name==='update_install'){assert.equal(args.version,'0.2.2');throw Error('download_offline');}
    throw Error('unexpected');
  });
  const dialog=ui.open(false);await dialog.updateReady;
  await byClass(dialog,'update-install').onclick();
  const text=byClass(dialog,'update-status').textContent;
  assert.match(text,/已确认新版/);
  assert.ok(text.endsWith('https://github.com/hdragon7017-hash/EchemSpan/releases/latest'));
  assert.equal(byClass(dialog,'update-install').disabled,false);
  assert.match(api.message('check_offline',true),/check the version/);
  assert.match(api.message('rate_limit',false),/请求频率/);
  assert.match(api.message('proxy_auth',true),/proxy requires authentication/);
  assert.ok(!api.message('integrity',false).includes('https://'));
});
test('a pending automatic result refreshes an open dialog and a skipped version can be restored',async()=>{
  setup();let resolve,action;
  const ui=api.create(async(name,args)=>{
    if(name==='update_check')return new Promise(done=>{resolve=done;});
    if(name==='update_status')return base();
    if(name==='update_preference'){action=args.action;return base({release,notify:true});}
    throw Error('Unexpected command');
  });
  const start=ui.start(),d=ui.open(false);await d.updateReady;
  assert.equal(byClass(d,'update-install').hidden,true);
  resolve(base({release,skipped:release.version}));await start;
  assert.equal(byClass(d,'update-install').hidden,false);
  assert.equal(byClass(d,'update-skip').textContent,'恢复提醒');
  await byClass(d,'update-skip').onclick();assert.equal(action,'reset');
});
function setup(confirm=true){
  global.document={body:new Element('body'),createElement:tag=>new Element(tag)};
  global.confirm=()=>confirm;
}
test('automatic check is nonblocking, once per controller, and announces only requested notifications',async()=>{
  setup();let call=0,resolve;const pending=new Promise(r=>{resolve=r;});
  const ui=api.create(async(name,args)=>{assert.equal(name,'update_check');assert.equal(args.manual,false);call++;return pending;});
  const button=new Element('button');ui.mount(button,false);const a=ui.start();await ui.start();assert.equal(call,1);
  assert.equal(button.textContent,'软件更新');resolve(base({release,notify:true}));await a;assert.match(button.textContent,/新版本/);
  const english=new Element('button');ui.mount(english,true);assert.match(english.textContent,/New version/);
});
test('manual check, release notes and preference controls use the backend state',async()=>{
  setup();const calls=[];let settings=base();
  const ui=api.create(async(name,args)=>{calls.push([name,args]);if(name==='update_status')return settings;
    if(name==='update_check')return settings=base({release,notify:true});
    if(name==='update_preference')return settings=base({enabled:args.action!=='disable',release,notify:args.action!=='skip'});
    throw Error('Unexpected command');});
  const dialog=ui.open(true);await flush();const input=descendants(dialog).find(x=>x.tag==='input');
  assert.equal(input.checked,true);input.checked=false;await input.onchange();
  assert.equal(calls.at(-1)[1].action,'disable');assert.equal(input.checked,false);
  await byClass(dialog,'update-check').onclick();
  assert.equal(calls.at(-1)[0],'update_check');assert.equal(calls.at(-1)[1].manual,true);
  assert.equal(byClass(dialog,'update-notes').textContent,release.notes);
  assert.equal(byClass(dialog,'update-version').textContent,'New version v0.2.1');
  assert.match(byClass(dialog,'update-size').textContent,/3.0 MiB/);
  await byClass(dialog,'update-skip').onclick();assert.equal(calls.at(-1)[1].action,'skip');assert.equal(dialog.open,false);assert.ok(dialog.removed);
});
test('failed preference restores the checkbox and leaves the dialog usable',async()=>{
  setup();const ui=api.create(async(name)=>{if(name==='update_status')return base();if(name==='update_preference')throw Error('storage');throw Error('unexpected');});
  const dialog=ui.open(false);await flush();const input=descendants(dialog).find(x=>x.tag==='input');input.checked=false;await input.onchange();
  assert.equal(input.checked,true);assert.equal(input.disabled,false);assert.match(byClass(dialog,'update-status').textContent,/权限/);
});
test('failed initial status still permits a manual retry',async()=>{
  setup();const ui=api.create(async(name)=>{if(name==='update_status')throw Error('offline');if(name==='update_check')return base();throw Error('unexpected');});
  const dialog=ui.open(true);await flush();assert.equal(byClass(dialog,'update-check').disabled,false);
  assert.equal(descendants(dialog).find(x=>x.tag==='input').disabled,true);
  await byClass(dialog,'update-check').onclick();assert.equal(descendants(dialog).find(x=>x.tag==='input').disabled,false);
  assert.match(byClass(dialog,'update-status').textContent,/up to date/);
});
test('manual check remains available while automatic checking is disabled',async()=>{
  setup();const calls=[];
  const ui=api.create(async(name,args)=>{calls.push([name,args]);if(name==='update_status')return base({enabled:false});if(name==='update_check')return base({enabled:false,release});throw Error('unexpected');});
  const dialog=ui.open(true);await dialog.updateReady;
  assert.equal(descendants(dialog).find(x=>x.tag==='input').checked,false);
  assert.equal(byClass(dialog,'update-check').disabled,false);
  await byClass(dialog,'update-check').onclick();
  assert.equal(calls.at(-1)[1].manual,true);assert.equal(byClass(dialog,'update-version').textContent,'New version v0.2.1');
});
test('installation needs confirmation and blocks dismissal and repeated requests while running',async()=>{
  setup(false);let resolve,calls=0;
  const pending=new Promise(r=>{resolve=r;});
  const ui=api.create(async(name,args)=>{if(name==='update_status')return base({release});if(name==='update_install'){calls++;assert.equal(args.version,'0.2.1');return pending;}throw Error('unexpected');});
  const dialog=ui.open(false);await flush();const install=byClass(dialog,'update-install');
  await install.onclick();assert.equal(calls,0);
  global.confirm=()=>true;const flight=install.onclick();assert.equal(calls,1);install.onclick();assert.equal(calls,1);
  assert.equal(byClass(dialog,'update-close').disabled,true);let prevented=false;dialog.event_cancel({preventDefault(){prevented=true;}});assert.equal(prevented,true);
  resolve();await flight;
});
test('installation failure re-enables controls and displays a translated error',async()=>{
  setup();const ui=api.create(async(name)=>{if(name==='update_status')return base({release});if(name==='update_install')throw Error('integrity');throw Error('unexpected');});
  const dialog=ui.open(false);await flush();await byClass(dialog,'update-install').onclick();
  assert.equal(byClass(dialog,'update-close').disabled,false);assert.equal(byClass(dialog,'update-install').disabled,false);
  assert.match(byClass(dialog,'update-status').textContent,/校验失败/);
});
test('later suppresses the notification and closes the dialog without installing',async()=>{
  setup();let state=base({release,notify:true});const calls=[];
  const ui=api.create(async(name,args)=>{calls.push([name,args]);if(name==='update_status')return state;if(name==='update_preference')return state=base({release,notify:false});throw Error('unexpected');});
  const button=new Element('button');ui.mount(button,true);const dialog=ui.open(true);await flush();assert.match(button.textContent,/New version/);
  await byClass(dialog,'update-later').onclick();assert.equal(calls.at(-1)[1].action,'later');assert.equal(button.textContent,'Software updates');assert.equal(dialog.open,false);
});

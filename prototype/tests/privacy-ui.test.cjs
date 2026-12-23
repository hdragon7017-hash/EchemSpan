const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../ui/theme.js'),'utf8');
class Element{
  constructor(tag){this.tag=tag;this.children=[];this.dataset={};this.attributes={};this.className='';this.textContent='';this.disabled=false;this.classList={add:()=>{},remove:()=>{}};}
  append(...children){this.children.push(...children);}
  setAttribute(name,value){this.attributes[name]=value;}
  addEventListener(name,fn){this['event_'+name]=fn;}
  showModal(){this.open=true;}
  close(){this.open=false;this.event_close?.();}
  remove(){this.removed=true;}
}
function setup(){
 const body=new Element('body');
 const document={body,documentElement:{dataset:{}},createElement:tag=>new Element(tag),querySelectorAll:()=>[]};
 const window={matchMedia:()=>({matches:false,addEventListener(){}}),addEventListener(){}};
 vm.runInNewContext(source,{window,document,localStorage:{getItem:()=>null},Number,Error});
 return {window,body};
}
function descendants(root){return [root,...root.children.flatMap(descendants)];}
const flush=()=>new Promise(resolve=>setImmediate(resolve));
test('privacy controls use the native setting, clear safely and report counts',async()=>{
 const {window}=setup(),calls=[];
 const invoke=async(name,args)=>{calls.push([name,args]);if(name==='privacy_set')return {enabled:args.enabled,removed:0,skipped:0};if(name==='privacy_clear')return {enabled:false,removed:2,skipped:1};return {enabled:true,removed:0,skipped:0};};
 const dialog=window.openPrivacySettings(true,invoke);
 assert.equal(dialog.open,true);
 const nodes=descendants(dialog),toggle=nodes.find(x=>x.tag==='input'),clear=nodes.find(x=>x.className==='privacy-clear'),status=nodes.find(x=>x.className==='privacy-status');
 assert.equal(toggle.disabled,true);await flush();
 assert.equal(toggle.checked,true);assert.equal(toggle.disabled,false);
 toggle.checked=false;await toggle.onchange();
 assert.equal(calls[1][0],'privacy_set');assert.equal(calls[1][1].enabled,false);
 await clear.onclick();assert.equal(calls[2][0],'privacy_clear');assert.match(status.textContent,/2.*1/);
 assert.equal(toggle.checked,false);
 assert.ok(nodes.some(x=>x.textContent.includes('.esproj')));
 dialog.close();assert.equal(dialog.removed,true);
});
test('failed setting update restores previous value and does not clear anything',async()=>{
 const {window}=setup(),calls=[];
 const dialog=window.openPrivacySettings(false,async(name)=>{calls.push(name);if(name==='privacy_set')throw Error('failed');return {enabled:true,removed:0,skipped:0};});
 await flush();const nodes=descendants(dialog),toggle=nodes.find(x=>x.tag==='input'),status=nodes.find(x=>x.className==='privacy-status');
 toggle.checked=false;await toggle.onchange();
 assert.equal(toggle.checked,true);assert.equal(toggle.disabled,false);assert.match(status.textContent,/未完成/);
 assert.deepEqual(calls,['privacy_status','privacy_set']);
});
test('status failure leaves modifying controls disabled',async()=>{
 const {window}=setup();const dialog=window.openPrivacySettings(true,async()=>{throw Error('failed');});await flush();
 const nodes=descendants(dialog);assert.equal(nodes.find(x=>x.tag==='input').disabled,true);assert.equal(nodes.find(x=>x.className==='privacy-clear').disabled,true);
});

test('opening privacy settings shows only counts from the last cleanup',async()=>{
 const {window}=setup();
 const dialog=window.openPrivacySettings(false,async()=>({enabled:true,removed:3,skipped:2}));
 await flush();
 const status=descendants(dialog).find(x=>x.className==='privacy-status');
 assert.match(status.textContent,/3.*2/);
});

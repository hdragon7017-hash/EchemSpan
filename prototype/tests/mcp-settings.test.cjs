'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const api=require('../ui/mcp-settings.js');
const command=['磁盘','含 空格','EchemSpan.exe'].join('\\');
test('MCP setup snippets use only the executable and stdio switch',()=>{
  const server=JSON.parse(api.snippet(command,'json')).mcpServers.echemspan;
  assert.deepEqual(server,{command,args:['--mcp']});
  const toml=api.snippet(command,'toml');
  assert.equal(JSON.parse(toml.split('\n')[1].split(' = ')[1]),command);
  assert.ok(toml.includes('args = ["--mcp"]'));
});
test('MCP presets omit empty fields and distinguish confirmed zero cycles',()=>{
  const controls=Object.fromEntries(['area','diameter','mass','loading','activation','formation'].map(k=>[k,{value:''}]));
  controls.activation.value='0';controls.area.value='1.13';
  assert.deepEqual(api.presets(controls),{activation:0,area:1.13});
  controls.mass.value='0';assert.throws(()=>api.presets(controls));
  controls.mass.value='1';controls.formation.value='2.4';assert.throws(()=>api.presets(controls));
});
class Element{
  constructor(tag){this.tag=tag;this.children=[];this.classList={toggle(){}};this.value='';}
  append(...a){this.children.push(...a);}
  replaceChildren(){this.children=[];}
  setAttribute(){}
  addEventListener(){}
  showModal(){this.open=true;}
  add(option){if(!this.value)this.value=option.value;}
}
const descendants=e=>[e,...e.children.filter(c=>typeof c==='object').flatMap(descendants)];
test('granting folders, enabling and removing access require an explicit save',async()=>{
  global.document={createElement:tag=>new Element(tag),body:new Element('body')};
  global.Option=class{constructor(label,value){this.value=value;}};
  const folders=['inputs','outputs'],saves=[];
  const d=await api.open(false,async(k,a)=>{
    if(k==='mcp_get_settings')return {command,config:{roots:[],output:null,presets:{},enabled:false}};
    if(k==='mcp_pick_folder')return folders.shift();
    if(k==='mcp_set_settings')return saves.push(structuredClone(a.config));
    assert.fail(k);
  });
  const click=txt=>descendants(d).find(e=>e.textContent===txt).onclick();
  const toggle=descendants(d).find(e=>e.type==='checkbox');
  assert.equal(toggle.checked,false);toggle.checked=true;
  await click('保存设置');assert.equal(saves.length,0);
  await click('添加目录');await click('选择目录');assert.equal(saves.length,0);
  await click('保存设置');assert.deepEqual(saves[0],{enabled:true,direct_paths:false,roots:['inputs'],output:'outputs',presets:{}});
  await click('移除');toggle.checked=false;await click('保存设置');
  assert.deepEqual(saves[1].roots,[]);assert.equal(saves[1].enabled,false);
});
test('direct paths work without folders and switching modes preserves existing grants',async()=>{
  global.document={createElement:tag=>new Element(tag),body:new Element('body')};
  global.Option=class{constructor(label,value){this.value=value;}};
  const saves=[];
  const d=await api.open(false,async(k,a)=>{
    if(k==='mcp_get_settings')return {command,config:{roots:['existing'],output:'old-output',presets:{},enabled:true,direct_paths:true}};
    if(k==='mcp_set_settings')return saves.push(structuredClone(a.config));
    assert.fail(k);
  });
  const all=()=>descendants(d), click=txt=>all().find(e=>e.textContent===txt).onclick();
  const mode=all().find(e=>e.tag==='select' && typeof e.onchange==='function' && e.value==='direct');
  const directoryGroup=all().find(e=>e.children.some(c=>c.children?.some(n=>n.textContent==='可读取的数据目录')));
  assert.equal(directoryGroup.hidden,true);
  await click('保存设置');assert.deepEqual(saves[0],{enabled:true,direct_paths:true,roots:['existing'],output:'old-output',presets:{}});
  mode.value='restricted';mode.onchange();assert.equal(directoryGroup.hidden,false);
  await click('保存设置');assert.equal(saves[1].direct_paths,false);assert.deepEqual(saves[1].roots,['existing']);assert.equal(saves[1].output,'old-output');
  mode.value='direct';mode.onchange();assert.equal(directoryGroup.hidden,true);
  await click('保存设置');assert.equal(saves[2].direct_paths,true);assert.deepEqual(saves[2].roots,['existing']);
});
test('direct paths permit enabling with no input or output folders',async()=>{
  global.document={createElement:tag=>new Element(tag),body:new Element('body')};
  global.Option=class{constructor(label,value){this.value=value;}};
  const saves=[];
  const d=await api.open(true,async(k,a)=>{
    if(k==='mcp_get_settings')return {command,config:{roots:[],output:null,presets:{},enabled:false,direct_paths:true}};
    if(k==='mcp_set_settings')return saves.push(structuredClone(a.config));
    assert.fail(k);
  });
  descendants(d).find(e=>e.type==='checkbox').checked=true;
  await descendants(d).find(e=>e.textContent==='Save settings').onclick();
  assert.deepEqual(saves[0],{enabled:true,direct_paths:true,roots:[],output:null,presets:{}});
});

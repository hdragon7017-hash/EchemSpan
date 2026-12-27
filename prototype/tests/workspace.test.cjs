const test = require('node:test');
const assert = require('node:assert/strict');
global.window = {};
require('../ui/workspace.js');
const {scene,csv,titles}=window.NativeLab;
const {profileHints}=window.NativeLab;
test('full-cell hints use the complete formal range and identify an absent manual selection',()=>{
  const data={params:{profileRanges:[[1,29]],cycles:[1,5,10,20],omitted:[30]},
    tables:[{rows:[[1,4],[29,32]]}]};
  const cn=profileHints(data,false),en=profileHints(data,true);
  assert.match(cn.range,/1–29/);
  assert.match(cn.warning,/第 30 圈不存在.*跳过.*29/);
  assert.match(en.warning,/Cycle 30 was not recorded.*29/);
  assert.equal(profileHints({params:{cycles:[1,5]}},false),null);
});
test('profile hints preserve gaps, distinguish incomplete records and clear old warnings',()=>{
  const data={params:{profileRanges:[[1,2],[4,4]],cycles:[],omitted:[3]},
    tables:[{rows:[[1,4],[2,5],[3,6],[4,7]]}]};
  assert.equal(profileHints(data,true).range,'Available cycles 1–2, 4');
  assert.match(profileHints(data,false).warning,/不完整.*3.*仅显示长循环主图/);
  assert.match(profileHints(data,true).warning,/Only the cycling plot/);
  assert.match(profileHints(data,true,'full_rate').warning,/Only the rate plot/);
  assert.match(profileHints(data,false,'cycle_profiles').warning,/过电位/);
  data.params={profileRanges:[[1,2]],cycles:[1],omitted:[]};
  assert.equal(profileHints(data,true).warning,'');
  data.params={profileRanges:[],cycles:[],omitted:[2,3]};
  assert.match(profileHints(data,false).range,/暂无完整/);
  assert.match(profileHints(data,true).warning,/2, 3/);
});
const plot={xlabel:'Cycle',ylabel:'Capacity',rightLabel:'CE',series:[
  {label:'Q',axis:0,x:[3,1],y:[1.2345678901234567,2]},
  {label:'CE',axis:1,x:[3],y:[99.98]}
]};
test('all standalone routes have localized titles',()=>{
  assert.equal(Object.keys(titles).length,8);
  for(const labels of Object.values(titles)) assert.ok(labels[0]&&labels[1]);
});
test('full cell axes stay independent and preserve source order',()=>{
  const view=scene(plot,'full_rate',0);
  assert.deepEqual(view.rightLimits,[0,110]);
  assert.equal(view.limits[2],0);
  assert.ok(view.limits[3]<3);
  assert.deepEqual(view.series[0].x,[3,1]);
});
test('CSV keeps double precision and axis columns, neutralizes formula strings',()=>{
  const data={plots:[plot],tables:[{headers:['name','V'],rows:[[' =1,"x"',-0.01]]}]};
  const decode=tab=>new TextDecoder().decode(csv(data,tab));
  assert.match(decode(0),/3,1\.2345678901234567,\r\n/);
  assert.match(decode(0),/3,,99\.98\r\n/);
  assert.ok(decode(1).includes('"\' =1,""x""",-0.01'));
});

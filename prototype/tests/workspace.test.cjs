const test = require('node:test');
const assert = require('node:assert/strict');
global.window = {};
require('../ui/workspace.js');
const {scene,csv,titles}=window.NativeLab;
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

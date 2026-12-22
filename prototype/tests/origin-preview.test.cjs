'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {isOverline}=require('../ui/origin-preview.js');
const label={x:'10',y:'20',fontSize:'10'};
const path=d=>({tag:'path',style:'fill:none;stroke-linecap:butt;stroke:#000',d});
test('horizontal and transformed vertical Origin decorations',()=>{
  assert.equal(isOverline(label,path('M 10,11.5 L 35,11.5')),true);
  assert.equal(isOverline({x:'10',y:'20',fontSize:'10',transform:'matrix(0 -1 1 0 100 200)'},path('M 111.5,190 L 111.5,165')),true);
  assert.equal(isOverline({x:'0',y:'0',fontSize:'10',transform:'matrix(1 0 0 1 200 300)'},path('M 200,291.5 L 230,291.5')),true);
});
test('offset and directional bounds do not erase axes or plotted lines',()=>{
  for(const d of ['M 10,12 L 35,12','M 10,10.9 L 35,10.9','M 12,11.5 L 35,11.5',
    'M 10,11.5 L 35,13.5','M 10,11.5 L 0,11.5','M 10,11.5 L 35,11.5 L 40,9',
    'M 0,20 L 100,20','M 10,11.5 L 10,11.5'])assert.equal(isOverline(label,path(d)),false,d);
  assert.equal(isOverline(label,{...path('M 10,11.5 L 35,11.5'),style:'stroke-linecap:round'}),false);
  assert.equal(isOverline({...label,transform:'rotate(90)'},path('M 10,11.5 L 35,11.5')),false);
  assert.equal(isOverline(label,{...path('M 10,11.5 L 35,11.5'),tag:'line'}),false);
});

test('Origin-tagged SimSun metrics do not expand the generic matching band',()=>{
  const caption={x:719,y:1897,fontSize:67,family:"宋体,'MS PGothic',SimSun",origin:true};
  const line=path('M 719,1844 L 1263,1844');
  assert.ok(isOverline(caption,line));
  assert.equal(isOverline({...caption,origin:false},line),false);
  assert.equal(isOverline({...caption,family:'Times New Roman'},line),false);
  assert.equal(isOverline(caption,path('M 719,1850 L 1263,1850')),false);
});

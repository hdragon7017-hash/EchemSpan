const {test}=require('node:test');
const assert=require('node:assert/strict');
require('../ui/chart.js');
require('../ui/vector.js');
const base={width:1120,height:650,box:[100,50,1000,550],limits:[0,5,0,10],rightLimits:[0,100],
  publication:true,serif:true,xlabel:'Time <h> & A',ylabel:'U',rightLabel:'CE (%)',
  series:[{x:[0,1,2,3,4,5],y:[0,2,null,6,8,10],color:'#123456',label:'</text><script/>'},
          {x:[0,5],y:[90,80],axis:1,color:'#234567',marker:'hollow'}]};
test('SVG retains real vector geometry, separate axes, gaps, text, and clip bounds',()=>{
  const s=EchemVector(base);
  assert.ok(s.startsWith('<svg xmlns="http://www.w3.org/2000/svg" '));
  assert.ok(s.endsWith('</svg>'));
  assert.match(s,/M100 550L280 450M640 250L820 150L1000 50/);
  assert.match(s,/M100 100L1000 150/);
  assert.match(s,/<circle cx="100" cy="100"/);
  assert.match(s,/Time &lt;h&gt; &amp; A/);
  assert.match(s,/clip-path="url\(#plot1\)"/);
  assert.match(s,/Times New Roman/);
  assert.doesNotMatch(s,/<script|<image|NaN|Infinity/);
});
test('SVG line retains every finite point of a dense trace',()=>{
  const x=Array.from({length:20000},(_,k)=>5*k/19999);
  const s=EchemVector({...base,series:[{x,y:x,color:'#987654'}]});
  const d=s.match(/<path d="([^"]+)" fill="none" stroke="#987654"/)[1];
  assert.equal((d.match(/L/g)||[]).length,19999);
});

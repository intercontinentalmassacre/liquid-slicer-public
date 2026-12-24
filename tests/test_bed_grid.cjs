// Check the projected grid on a panned, rotated plate, including grazing angles.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../desktop/bridge.js'),'utf8');
const {drawBedGrid,screenScaleMm}=vm.runInNewContext(source+'\n;({drawBedGrid,screenScaleMm})',{window:{}});

function sample(elevation,px){
  const a=-1.1,sa=Math.sin(a),ca=Math.cos(a),s=Math.sin(elevation),c=Math.cos(elevation);
  const axes=[[-sa,ca,0],[-ca*s,-sa*s,c],[ca*c,sa*c,s]];
  const project=([x,y])=>[150+px*(x*axes[0][0]+y*axes[0][1]),190-px*(x*axes[1][0]+y*axes[1][1])];
  let start;
  const segments=[];
  const ctx={beginPath(){},stroke(){},moveTo(x,y){start=[x,y];},lineTo(x,y){segments.push([...start,x,y]);}};
  drawBedGrid(ctx,project,axes,[900,600],0,px,500,420,true);
  return segments;
}
for(const px of [.2,2.7,50,4500]){
  const lines=sample(.6,px);
  assert.ok(lines.length>0 && lines.length<250,'Draw only visible grid levels and intervals');
  assert.equal(new Set(lines.map(l=>l.join(','))).size,lines.length,'One stroke per grid line');
  assert.ok(lines.every(l=>l.every(Number.isFinite)));
  const length=screenScaleMm(px)*px;
  assert.ok(length>30 && length<=84);
}
assert.equal(sample(-Math.PI/2,40).length,0);
assert.equal(sample(0,40).length,0);

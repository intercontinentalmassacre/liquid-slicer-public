const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=['sketch-curves','sketch-constraints','viewer'].map(n=>fs.readFileSync('desktop/'+n+'.js','utf8')).join('\n');
const {sketchAnnotations,sketchAngleText}=vm.runInNewContext(source+'\n;({sketchAnnotations,sketchAngleText})');
assert.equal(sketchAngleText(62.5),'62°30′');
assert.equal(sketchAngleText(12+59/60+59.999/3600),'13°');
assert.equal(sketchAngleText(12+1/3600),'12°0′1″');
const curve={kind:'path',points:[[0,0],[10,0],[10,10]],bulges:[0,0,0]};
const shape={atPlane:p=>p,rings:[{curve,closed:false,uvHandles:curve.points}],activeContour:0,selected:null,
 constraints:[{kind:'angle',contour:0,vertex:0,otherContour:0,otherVertex:1,value:90,side:-1}]};
const project=([x,y])=>[x*10,-y*10];
const dimensions=sketchAnnotations(shape,project).dimensions;
assert.equal(dimensions.length,1);
const d=dimensions[0];
assert.equal(d.text,'90°');assert.equal(d.edit.kind,'angle');assert.equal(d.edit.index,0);
assert.equal(d.arrows.length,2);assert(d.hitLines.length>10);
assert.equal(d.lines.length,d.hitLines.length+2);
assert(d.label.every(Number.isFinite));
assert(d.angle>=-Math.PI/2&&d.angle<=Math.PI/2);
assert(d.hitLines.every(line=>line.flat().every(Number.isFinite)));
// An edge-on projection degenerates cleanly rather than producing invalid points.
const edgeOn=sketchAnnotations(shape,([x])=>[x,0]).dimensions;
assert(edgeOn.every(a=>a.lines.every(line=>line.flat().every(Number.isFinite))));
function rayAngle(start,end){
  const point=degrees=>[10*Math.cos(degrees*Math.PI/180),10*Math.sin(degrees*Math.PI/180)];
  const ring={kind:'path',points:[point(start),[0,0],point(end)],bulges:[0,0,0]};
  const s={atPlane:p=>p,rings:[{curve:ring,closed:false,uvHandles:ring.points}],activeContour:0,selected:null,
    constraints:[{kind:'angle',contour:0,vertex:0,otherContour:0,otherVertex:1,value:Math.abs(end-start),side:1}]};
  return sketchAnnotations(s,([x,y])=>[x*10,y*10]).dimensions[0];
}
for(const [start,end,inside] of [[15,115,true],[-115,-15,false]]){
  const a=rayAngle(start,end), mid=a.hitLines[Math.floor(a.hitLines.length/2)][0];
  assert.notEqual(a.angle,0,'normal arc stays on tangent');
  const radialDot=(a.label[0]-mid[0])*mid[0]+(a.label[1]-mid[1])*mid[1];
  assert(inside ? radialDot<0 : radialDot>0,'label is on the specified side');
}
const tiny=rayAngle(10,20);
assert.equal(tiny.angle,0,'small angle uses horizontal shelf');
assert.equal(tiny.lines.length,tiny.hitLines.length+6,'shelf and outside arrow extensions stay outside hitLines');
for(const [i,arrow] of tiny.arrows.entries()){
  const segment=tiny.hitLines[i?tiny.hitLines.length-1:0];
  const neighbor=segment[i?0:1], tip=arrow[0], base=arrow[1];
  assert((neighbor[0]-tip[0])*(base[0]-tip[0])+(neighbor[1]-tip[1])*(base[1]-tip[1])<0,'arrow base points outside arc');
}
const hatched=rayAngle(-50,50);
assert.equal(hatched.angle,0,'steep tangent uses shelf even with adequate arc length');
assert.equal(hatched.lines.length,hatched.hitLines.length+4);
assert.equal(rayAngle(0,0.0001).edit.kind,'angle','a very small dimension stays editable');
const distant={kind:'path',points:[[20,0],[30,0]],bulges:[0,0]};
const vertical={kind:'path',points:[[0,20],[0,30]],bulges:[0,0]};
const detached=sketchAnnotations({...shape,rings:[distant,vertical].map(curve=>({curve,closed:false,uvHandles:curve.points})),
  constraints:[{kind:'angle',contour:0,vertex:0,otherContour:1,otherVertex:0,value:90,side:1}]},project).dimensions[0];
assert.deepEqual(Array.from(detached.lines[detached.hitLines.length][0]),[200,0]);

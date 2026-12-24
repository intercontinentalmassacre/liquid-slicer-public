const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = ['surface-normals', 'support-regions'].map(name =>
  fs.readFileSync(require.resolve('../desktop/' + name + '.js'), 'utf8')).join('\n');
const geometry = vm.runInNewContext(source + '\n(xyz,faces)=>supportRegionGeometry(xyz,faces,surfaceTopology(xyz,faces))');

function cylinders(count, chamfer=false) {
  const vertices=[], triangles=[];
  function vertex(x,y,z) {
    vertices.push(x+12, (y+z)*Math.SQRT1_2+3, (z-y)*Math.SQRT1_2-7);
    return vertices.length/3-1;
  }
  for(const offset of [0,32]) {
    const bottom=vertex(offset,0,0), top=vertex(offset,0,10);
    const rings=(chamfer?[[10,0],[10,5],[10,9],[9.5,10]]:[[10,0],[10,5],[10,10]]).map(([r,z])=>
      Array.from({length:count},(_,i)=>vertex(offset+r*Math.cos(i*2*Math.PI/count),r*Math.sin(i*2*Math.PI/count),z)));
    for(let k=1;k<rings.length;k++) for(let i=0;i<count;i++) {
      const j=(i+1)%count, lo=rings[k-1], hi=rings[k];
      triangles.push(lo[i],lo[j],hi[j],lo[i],hi[j],hi[i]);
    }
    for(let i=0;i<count;i++) {
      const j=(i+1)%count, last=rings.at(-1);
      triangles.push(bottom,rings[0][j],rings[0][i],top,last[i],last[j]);
    }
  }
  return geometry(Float32Array.from(vertices),Uint32Array.from(triangles));
}
for(const count of [8,48,360]) {
  const g=cylinders(count,true), totalPerPart=count*8;
  const walls=g.surface(0,0,totalPerPart);
  assert.equal(walls.length,count*4,'both rows around the complete side');
  assert(walls.every(f=>f<count*4),'stops at the chamfer and at the bottom');
  assert.deepEqual(new Set(g.surface(3*count+1)),new Set(walls));
  for (const [seed,parity] of [[6*count,0],[6*count+1,1]]) {
    const cap=g.surface(seed);
    assert.equal(cap.length,count,'the cap spans its entire triangle fan');
    assert(cap.every(f=>f>=6*count && f<totalPerPart && f%2===parity));
  }
  const surfaceHit=[1,.25,.25];
  assert.equal(g.sketchFrame(surfaceHit,false),null,'a cylinder side requires a tangent datum');
  const tangent=g.sketchFrame(surfaceHit,true);
  assert.ok(tangent);
  const [x,y,z]=tangent.origin;
  const radial=[x-12, ((y-3)-(z+7))*Math.SQRT1_2];
  assert.ok(Math.abs(Math.hypot(...radial)-10)<1e-4);
  assert.ok(Math.abs(tangent.normal[0]-radial[0]/10)<1e-5);
  assert.ok(Math.abs(tangent.normal.reduce((sum,v,i)=>sum+v*tangent.x[i],0))<1e-6);
  assert.equal(g.sketchFrame([6*count+1,.2,.3],true),null);
  assert.ok(g.sketchFrame([6*count+1,.2,.3],false),'a cap accepts an ordinary sketch');
  assert.equal(g.surface(totalPerPart,0,totalPerPart).length,0,'selection stays on the active part');
}
const box=cylinders(4);
assert.equal(box.surface(0).length,4,'a square prism keeps a separate planar side');

// Corner normals preserve hard, disconnected and non-manifold boundaries.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const normals=vm.runInNewContext(fs.readFileSync(require.resolve('../desktop/surface-normals.js'),'utf8')+'\nsurfaceNormals');
function near(a,b){assert.ok(a.every((x,i)=>Math.abs(x-b[i])<1e-5),a+' != '+b);}
function fold(angle,extra=[]){
  const r=angle*Math.PI/180;
  const out=normals(Float32Array.from([0,0,0, 1,0,0, 0,1,0, 0,-Math.cos(r),Math.sin(r), 0,0,-1]),
                    Uint32Array.from([0,1,2, 1,0,3,...extra]));
  return Array.from({length:out.length/3},(_,i)=>Array.from(out.slice(3*i,3*i+3)));
}
let n=fold(30);
near(n[0],n[4]);near(n[1],n[3]);near(n[2],[0,0,1]);
near(n[0],[0,Math.sin(Math.PI/12),Math.cos(Math.PI/12)]);
n=fold(45);near(n[0],[0,0,1]);near(n[4],[0,Math.SQRT1_2,Math.SQRT1_2]);
n=fold(20,[0,1,4]);near(n[0],[0,0,1]);
const touching=normals([0,0,0, 1,0,0, 0,1,0, -1,0,0, 0,-1,.2],[0,1,2,0,3,4]);
near(touching.slice(0,3),[0,0,1]);
assert.ok(Array.from(normals([0,0,0,1,1,1],[0,0,1])).every(Number.isFinite));

// A collapsed extra triangle must not create a false non-manifold seam.
n=fold(20,[0,1,0]);
near(n[0],n[4]);near(n[0],[0,Math.sin(Math.PI/18),Math.cos(Math.PI/18)]);
assert.ok(n.flat().every(Number.isFinite));

// Consistently oriented quad patches give identical endpoint normals whichever
// diagonal triangulates either patch, even when corner triangle counts change.
const r=Math.PI/6;
const patch=[0,0,0, 1,0,0, 1,1,0, 0,1,0, -Math.cos(r),0,Math.sin(r), -Math.cos(r),1,Math.sin(r)];
const diagonalA=[0,1,2, 0,2,3, 0,3,5, 0,5,4];
const diagonalB=[0,1,3, 1,2,3, 0,3,4, 3,5,4];
for(const faces of [diagonalA,diagonalB]){
  const out=normals(patch,faces);
  for(let i=0;i<faces.length;i++){
    const expected=faces[i]===0||faces[i]===3
      ?[Math.sin(r/2),0,Math.cos(r/2)]
      :faces[i]<4?[0,0,1]:[Math.sin(r),0,Math.cos(r)];
    near(out.slice(i*3,i*3+3),expected);
  }
}

// Sharing an edge with inconsistent winding cannot join surfaces.
const reversed=normals([0,0,0,1,0,0,0,1,0,0,-1,.1],[0,1,2,0,1,3]);
near(reversed.slice(0,3),[0,0,1]);
assert.equal(normals([],[]).length,0);
console.log('surface normals: manifold, crease, touching, degenerate and triangulation checks passed');

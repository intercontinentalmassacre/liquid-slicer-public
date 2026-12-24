const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const cavity=vm.runInNewContext(fs.readFileSync(require.resolve('../desktop/surface-normals.js'),'utf8')+'\n'+fs.readFileSync(require.resolve('../desktop/surface-cavity.js'),'utf8')+'\nsurfaceCavity');
const xyz=[0,0,0,1,0,0,0,1,0,0,0,1];
let out=cavity(xyz,[0,1,2,1,0,3]);
assert.deepEqual(Array.from(out),[0,0,1,0,0,1]); // opposite the shared edge only
assert.ok(Array.from(cavity(xyz,[0,1,2,0,1,3])).every(x=>x===0));
assert.ok(Array.from(cavity([0,0,0,1,0,0,0,1,0,0,-1,0],[0,1,2,1,0,3])).every(x=>x===0));
assert.ok(Array.from(cavity(xyz,[0,1,2,1,0,3,0,1,3])).every(x=>x===0)); // nonmanifold
assert.deepEqual(Array.from(cavity(xyz,[0,1,2,1,0,3,0,1,0])).slice(0,6),[0,0,1,0,0,1]);
assert.equal(cavity([],[]).length,0);
assert.ok(Array.from(cavity([0,0,0],[0,0,0])).every(x=>x===0));

// Closed L prism: only the reentrant vertical corner is concave. Its planar
// cap diagonals and every outside corner remain clean, with either winding.
const outline=[[0,0],[2,0],[2,1],[1,1],[1,2],[0,2]];
const prism=[...outline.flatMap(([x,y])=>[x,y,0]),...outline.flatMap(([x,y])=>[x,y,1])];
const cap=[0,1,3,1,2,3,0,3,5,3,4,5],faces=[];
for(let i=0;i<cap.length;i+=3)faces.push(cap[i+2],cap[i+1],cap[i]);
faces.push(...cap.map(i=>i+6));
for(let i=0;i<6;i++){const j=(i+1)%6;faces.push(i,j,j+6,i,j+6,i+6);}
function verify(points,indices){
  const result=cavity(points,indices);let active=0;
  for(let k=0;k<indices.length;k++){
    const f=k-k%3,edge=[indices[f+(k%3+1)%3],indices[f+(k%3+2)%3]].sort((a,b)=>a-b);
    const expected=edge[0]%12===3 && edge[1]%12===9?1:0;
    assert.ok(Math.abs(result[k]-expected)<1e-6,`${k}: ${result[k]} expected ${expected}`);
    active+=result[k]>0;
  }
  assert.equal(active,indices.length===faces.length?2:4);
}
verify(prism,faces);
const reversed=faces.flatMap((_,i)=>i%3===0?[faces[i],faces[i+2],faces[i+1]]:[]);
verify(prism,reversed);
verify(prism.map((x,i)=>x+(i%3===0?1e8:0)),faces);
// Disconnected components independently correct their opposite winding.
verify([...prism,...prism.map((x,i)=>x+(i%3===0?5:0))],[...faces,...reversed.map(i=>i+12)]);
console.log('surface cavity: signed folds, opposite edges, closed winding, components, planar and invalid edges passed');
const field=vm.runInNewContext(fs.readFileSync(require.resolve('../desktop/surface-normals.js'),'utf8')+'\n'+fs.readFileSync(require.resolve('../desktop/surface-cavity.js'),'utf8')+'\ncavityField');
assert.equal(field([0,0,0,1,0,0,0,1,0],[0,1,2],.9),null);
assert.equal(field(xyz,[0,1,2,1,0,3],0),null);
let band=field(xyz,[0,1,2,1,0,3],.2);
assert.ok(Array.from(band).some(x=>x<0),'negative distances survive vertex interpolation');
function groove(nx,ny){
  const points=[],triangles=[];
  for(let y=0;y<=ny;y++)for(let x=0;x<=nx;x++)points.push(2*x/nx,4*y/ny,0);
  const at=(x,y)=>y*(nx+1)+x;
  for(let y=0;y<ny;y++)for(let x=0;x<nx;x++){
    const a=at(x,y),b=at(x+1,y),c=at(x+1,y+1),d=at(x,y+1);
    triangles.push(a,b,c,a,c,d);
  }
  for(const x of [0,nx]){
    const top=[];
    for(let y=0;y<=ny;y++){top.push(points.length/3);points.push(2*x/nx,4*y/ny,1);}
    for(let y=0;y<ny;y++){
      const a=at(x,y),b=at(x,y+1),c=top[y+1],d=top[y];
      triangles.push(...(x===0?[a,b,c,a,c,d]:[b,a,d,b,d,c]));
    }
  }
  return {points,triangles,floorCorners:nx*ny*6};
}
const mesh=groove(40,40),width=.9;
band=field(mesh.points,mesh.triangles,width);
assert.equal(band.length,mesh.triangles.length*3);
for(let i=0;i<mesh.floorCorners;i++){
  const x=mesh.points[3*mesh.triangles[i]];
  const expected=Math.max(0,1-Math.min(x,2-x)/width);
  const actual=Math.max(0,...band.slice(i*3,i*3+3));
  assert.ok(Math.abs(actual-expected)<1e-5,`subdivided floor x=${x}: ${actual} != ${expected}`);
}
// A separate coplanar shell at identical coordinates receives no borrowed crease.
const offset=mesh.points.length/3;
const separate=field([...mesh.points,0,0,0,.2,0,0,0,.2,0],[...mesh.triangles,offset,offset+1,offset+2],width);
assert.ok(Array.from(separate.slice(-9)).every(x=>x===0));
const dense=groove(200,100),start=performance.now();
const denseField=field(dense.points,dense.triangles,width);
const elapsed=performance.now()-start;
assert.ok(denseField && Array.from(denseField).every(Number.isFinite));

console.log(`cavity field: diagonal continuity, two walls, dense floor propagation and disconnected shells passed (${elapsed.toFixed(0)}ms / 40k triangles)`);
// One common vertex or a collapsed bridge must not connect shading fans.
const touchPoints=[...mesh.points,-.2,0,0,0,-.2,0];
const touchFaces=[...mesh.triangles,0,offset,offset+1];
assert.ok(Array.from(field(touchPoints,touchFaces,width).slice(-9)).every(x=>x===0));
const bridgeFaces=[...mesh.triangles,0,offset,offset+1,offset,offset+1,offset+2];
const bridgePoints=[...mesh.points,0,0,0,.2,0,0,0,.2,0];
assert.ok(Array.from(field(bridgePoints,bridgeFaces,width).slice(-9)).every(x=>x===0));
function ripples(n,height){
  const points=[],triangles=[];
  for(let y=0;y<=n;y++)for(let x=0;x<=n;x++)points.push(x*.01,y*.01,(x%2)*height);
  for(let y=0;y<n;y++)for(let x=0;x<n;x++){
    const a=y*(n+1)+x,b=a+1,c=b+n+1,d=a+n+1;triangles.push(a,b,c,a,c,d);
  }
  return {points,triangles};
}
const shallow=ripples(80,.00001);
assert.equal(field(shallow.points,shallow.triangles,width),null,'tiny scan ripples are suppressed');
// Thousands of sharp short teeth all overlap the band: work remains bounded
// by four accepted sources per fan. Timing is diagnostic, never a CI gate.
const teeth=ripples(100,.02),stressStart=performance.now();
const stress=field(teeth.points,teeth.triangles,width);
assert.equal(stress.length,teeth.triangles.length*3);
assert.ok(Array.from(stress).every(Number.isFinite));
console.log(`cavity field: touching fans, degenerate bridges, shallow noise and 20k sharp teeth stress passed (${(performance.now()-stressStart).toFixed(0)}ms)`);

// A STEP-style annular groove has two separate circular creases. Check the
// interpolated signal inside triangles, including both diagonals of a quad.
function checkTurnedGroove(segments){
  const points=[],indices=[],profile=[[17,0],[17,1],[15.2,1],[15.2,3.4],[17,3.4],[17,5]];
  for(const [radius,z] of profile)for(let i=0;i<segments;i++){
    const angle=2*Math.PI*i/segments;
    points.push(radius*Math.cos(angle),radius*Math.sin(angle),z);
  }
  for(let row=0;row<profile.length-1;row++)for(let i=0;i<segments;i++){
    const a=row*segments+i,b=row*segments+(i+1)%segments,c=a+segments,d=b+segments;
    indices.push(...(i%2?[a,b,c,b,d,c]:[a,b,d,a,d,c]));
  }
  const samples=field(points,indices,.9);
  const insideGroove=12*segments,end=insideGroove+6*segments;
  for(let f=insideGroove;f<end;f+=3){
    for(const u of [.02,.1,.5,.85])for(const v of [.02,.1,.5,.85]){
      const w=1-u-v;if(w<0)continue;
      const height=w*points[3*indices[f]+2]+u*points[3*indices[f+1]+2]+v*points[3*indices[f+2]+2];
      const expected=Math.max(0,1-Math.min(height-1,3.4-height)/.9);
      let actual=0;
      for(let k=0;k<3;k++)actual=Math.max(actual,
        w*samples[3*f+k]+u*samples[3*f+3+k]+v*samples[3*f+6+k]);
      assert.ok(Math.abs(actual-expected)<1e-5,'both groove rims must shade continuously across the diagonal');
    }
  }
}
checkTurnedGroove(16);
checkTurnedGroove(128);

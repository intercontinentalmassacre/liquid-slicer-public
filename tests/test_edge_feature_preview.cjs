const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const normals=fs.readFileSync(require.resolve('../desktop/surface-normals.js'),'utf8');
const source=fs.readFileSync(require.resolve('../desktop/viewer.js'),'utf8');
const api=vm.runInNewContext(normals+'\n'+source+'\n({decodeFeatureEdgeMesh,projectEdgeMesh,projectedEdgeIndex,pickProjectedEdgeMesh,modelEdgeGroup,edgePreviewWirePath})',{atob});
const n=32,v=[],f=[];
for(let i=0;i<n;i++){const a=i*2*Math.PI/n;v.push(Math.cos(a)*10,Math.sin(a)*10,0);}
for(let i=0;i<n;i++){const a=i*2*Math.PI/n;v.push(Math.cos(a)*10,Math.sin(a)*10,5);}
v.push(0,0,0,0,0,5);
for(let i=0;i<n;i++){const j=(i+1)%n;f.push(2*n,j,i, i,j,n+j, i,n+j,n+i, 2*n+1,n+i,n+j);}
const vertices=Buffer.from(new Float32Array(v).buffer).toString('base64'),faces=Buffer.from(new Uint32Array(f).buffer).toString('base64');
const mesh=api.decodeFeatureEdgeMesh({vertices,faces,picks:[]});
const first=api.modelEdgeGroup(mesh,0,1),second=api.modelEdgeGroup(mesh,4,1);
const top=api.modelEdgeGroup(mesh,3,1);
assert.ok(first && second && top);
assert.equal(first.key,second.key);
assert.notEqual(first.key,top.key);
assert.equal(first.corners.length,n);
assert.equal(top.corners.length,n);
assert.equal(api.modelEdgeGroup(mesh,1,1).corners.length,1);
// Both incident triangles resolve to the same full rim.
assert.equal(api.modelEdgeGroup(mesh,1,0),first);
const projected=api.projectEdgeMesh(mesh,([x,y,z])=>[x+20,y+20,z]);
const underneath=api.projectEdgeMesh(mesh,([x,y,z])=>[x+20,y+20,-z]);
for(const [p,group] of [[projected,top],[underneath,first]]){
  for(const angle of [0.09,1.66,3.8,5.45]){
    const picked=api.pickProjectedEdgeMesh(mesh,p,20+9.85*Math.cos(angle),20+9.85*Math.sin(angle));
    assert.equal(picked?.key,group.key);
  }
}
const large=api.projectEdgeMesh(mesh,([x,y,z])=>[x*6+100,y*6+100,z]);
assert.equal(api.pickProjectedEdgeMesh(mesh,large,164,100)?.key,top.key);
assert.equal(api.pickProjectedEdgeMesh(mesh,large,173,100),null);
const index=mesh.edgePickIndex;
assert.equal(api.pickProjectedEdgeMesh(mesh,large,163,100)?.key,top.key);
assert.equal(mesh.edgePickIndex,index);

// Oblique view. At x=100 one side seam starts at the top rim and ends
// at the bottom rim. The near cap boundary should win over the seam.
const oblique=api.projectEdgeMesh(mesh,([x,y,z])=>[x*6+100,y*3.6-z*4.8+100,y*.8+z*.6]);
const obliqueIndex=api.projectedEdgeIndex(oblique,mesh.faces);
assert.equal(api.pickProjectedEdgeMesh(mesh,oblique,100,116,{index:obliqueIndex})?.key,top.key);
assert.equal(api.pickProjectedEdgeMesh(mesh,oblique,100,140,{index:obliqueIndex})?.key,first.key);
assert.equal(api.pickProjectedEdgeMesh(mesh,oblique,100,64,{index:obliqueIndex}),null);
assert.equal(api.pickProjectedEdgeMesh(mesh,oblique,100,140,{
  index:obliqueIndex,selectable:()=>false
}),null);
const elongated=api.projectEdgeMesh(mesh,([x,y,z])=>[x*6+100,y*3.6-z*12+100,y*.8+z*1.5]);
const seam=api.pickProjectedEdgeMesh(mesh,elongated,100,106);
assert.ok(seam);
assert.equal(api.modelEdgeGroup(mesh,seam.face,seam.edge).circular,false);
// The pointer can be over free space while the rim directly below it is hidden.
const blocker=api.projectedEdgeIndex([
  146,87,10, 162,87,10, 162,113,10,
  146,87,10, 162,113,10, 146,113,10
],null);
assert.equal(api.pickProjectedEdgeMesh(mesh,large,164,100,{
  index,externalDepth:(x,y)=>blocker.front(x,y).depth
}),null);

const zoomedOut=api.projectEdgeMesh(mesh,([x,y,z])=>[x/5+20,y/5+20,z]);
const outline=api.edgePreviewWirePath(top.corners,mesh.faces,zoomedOut,40,40,1024,.01);
assert.equal((outline.match(/M/g)||[]).length,n);
assert.equal(api.pickProjectedEdgeMesh(mesh,projected,100,100),null);
assert.throws(()=>api.decodeFeatureEdgeMesh({vertices,faces:'AAAA',picks:[]}));

// A plate with a through-hole: top and bottom annuli plus vertical walls.
function annulus(n, bottomRadius=5, mirrored=false){
  const vertices=[],faces=[];
  for(const [radius,z] of [[bottomRadius,0],[10,0],[5,5],[10,5]])for(let i=0;i<n;i++){
    const angle=i*2*Math.PI/n;vertices.push((mirrored?-1:1)*radius*Math.cos(angle),radius*Math.sin(angle),z);
  }
  for(let i=0;i<n;i++){
    const j=(i+1)%n,bi=i,bj=j,oi=n+i,oj=n+j,ti=2*n+i,tj=2*n+j,ui=3*n+i,uj=3*n+j;
    faces.push(ti,ui,uj,ti,uj,tj, bi,bj,oj,bi,oj,oi, oi,oj,uj,oi,uj,ui, bi,ti,tj,bi,tj,bj);
  }
  return api.decodeFeatureEdgeMesh({vertices:Buffer.from(new Float32Array(vertices).buffer).toString('base64'),
    faces:Buffer.from(new Uint32Array(faces).buffer).toString('base64'),mirrored});
}
for(const mirrored of [false,true]){
  const hole=annulus(32,5,mirrored);
  const a=api.modelEdgeGroup(hole,1,2),b=api.modelEdgeGroup(hole,9,2);
  assert.equal(a.corners.length,32);assert.equal(a.key,b.key);
  const outside=api.modelEdgeGroup(hole,0,1);
  assert.equal(outside.corners.length,32);
  assert.equal(outside.key,api.modelEdgeGroup(hole,8,1).key);
  assert.notEqual(outside.key,a.key);
}
// A conical wall is not a cylindrical hole, despite a circular cap boundary.
assert.equal(api.modelEdgeGroup(annulus(32,4),1,2).corners.length,1);
// An octagonal opening is rejected by the backend's minimum segment count.
assert.equal(api.modelEdgeGroup(annulus(8),1,2).corners.length,1);

// Hundreds of thousands of edges never generate an unbounded SVG payload.
const count=300000, many=new Uint32Array(count), denseFaces=new Uint32Array(count*3), densePositions=new Float32Array(count*9);
for(let i=0;i<count;i++){
  many[i]=i*3; denseFaces[i*3]=i*3;denseFaces[i*3+1]=i*3+1;denseFaces[i*3+2]=i*3+2;
  densePositions[i*9]=(i%1000);densePositions[i*9+1]=(Math.floor(i/1000)%300);
  densePositions[i*9+3]=densePositions[i*9]+4;densePositions[i*9+4]=densePositions[i*9+1]+2;
}
const start=performance.now(),wire=api.edgePreviewWirePath(many,denseFaces,densePositions,1000,300);
assert.ok(wire.length<200000);assert.ok((wire.match(/M/g)||[]).length<=2500);
console.log('300k preview edges:',wire.length,'bytes,',Math.round(performance.now()-start),'ms');

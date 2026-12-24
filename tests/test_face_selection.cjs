const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const source=fs.readFileSync(require.resolve('../desktop/viewer.js'),'utf8');
const {rasterFaceIds,sweptFaceIds,boxedFaceIds,enclosedFaceIds,repairLineRadius,repairBoundaryCorners,pickRepairBoundary,repairWirePath}=vm.runInThisContext(
  '(function(){'+source+'\nreturn {rasterFaceIds,sweptFaceIds,boxedFaceIds,enclosedFaceIds,repairLineRadius,repairBoundaryCorners,pickRepairBoundary,repairWirePath};})()');

const patchFaces=new Uint32Array([0,1,2,3,4,5,4,3,6,3,4,7]);
const boundary=repairBoundaryCorners(patchFaces,{first:1,end:4,vertex:3,vertexCount:5});
assert.deepEqual(boundary.sort((a,b)=>a-b),[4,5,7,8,10,11]);
const patchProjection=new Float32Array([0,0,0,0,0,0,0,0,0, 5,5,0,45,5,0,45,35,0,5,35,0,25,-25,0]);
assert.equal(pickRepairBoundary(boundary,patchFaces,patchProjection,45,20,()=>false),4);
assert.equal(pickRepairBoundary(boundary,patchFaces,patchProjection,45,20,()=>true),null);
assert.equal(pickRepairBoundary(boundary,patchFaces,patchProjection,45,35,()=>false),null);
assert.equal(pickRepairBoundary(boundary,patchFaces,patchProjection,25,5,()=>false),null);

// Repair outlines stay bounded on dense open meshes.
{
  const count=300000, many=new Uint32Array(count), denseFaces=new Uint32Array(count*3), densePositions=new Float32Array(count*9);
  for(let i=0;i<count;i++){
    many[i]=i*3; denseFaces[i*3]=i*3;denseFaces[i*3+1]=i*3+1;denseFaces[i*3+2]=i*3+2;
    densePositions[i*9]=(i%1000);densePositions[i*9+1]=(Math.floor(i/1000)%300);
    densePositions[i*9+3]=densePositions[i*9]+4;densePositions[i*9+4]=densePositions[i*9+1]+2;
  }
  const wire=repairWirePath(many,denseFaces,densePositions,1000,300);
  assert.ok(wire.length<200000);assert.ok((wire.match(/M/g)||[]).length<=2500);
}

const ids=new Int32Array(60*45).fill(-1),depth=new Float32Array(ids.length).fill(-Infinity);
const buffer={ids,width:60,height:45,scale:2};
const triangle=(x,y,z)=>[x,y,z,x+14,y,z,x,y+14,z];
const projected=new Float32Array([
  ...triangle(4,4,0), // Rear face of the selected part.
  ...triangle(4,4,2), // Front face.
  ...triangle(43,27,0), // Across a long, coalesced motion.
  ...triangle(10,24,0), // In the bounding rectangle, outside the diagonal brush.
  ...triangle(4,4,5), // Other visible part occluding the tip of the front face.
]);
projected[4*9+3]=11;
projected[4*9+7]=11;
const faces=new Uint32Array([0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,12,12,12]);
rasterFaceIds(ids,depth,60,45,projected,faces,0,4,projected,null);
assert.deepEqual([...sweptFaceIds(buffer,[3,3],[3,3],.75)],[]);
assert.deepEqual([...sweptFaceIds(buffer,[6.5,4],[6.5,4],.75)],[1]);
assert.deepEqual([...sweptFaceIds(buffer,[6,3],[26,18],1.5)].sort(),[1,2]);
assert.deepEqual([...sweptFaceIds(buffer,[26,18],[6,3],1.5)].sort(),[1,2]);
assert.deepEqual([...boxedFaceIds(buffer,[29,21],[2,2])].sort(),[1,2,3]);
assert.deepEqual([...boxedFaceIds(buffer,[-10,-10],[3,3])],[]);
assert.deepEqual([...sweptFaceIds(buffer,[6,3],[26,18],repairLineRadius)].sort(),[1,2]);
assert.deepEqual([...enclosedFaceIds(buffer,[[2.5,2.5],[3.5,2.5],[3.5,3.5],[2.5,3.5]])],[]);
const concave=[[3.5,2],[10,2],[10,12],[29,12],[29,22],[21,22],[21,7],[3.5,7]];
assert.deepEqual([...enclosedFaceIds(buffer,concave)].sort(),[1,2]);
assert.deepEqual([...enclosedFaceIds(buffer,concave.slice().reverse())].sort(),[1,2]);
assert.deepEqual([...enclosedFaceIds(buffer,[[2,2],[9,9],[2,2]])],[]);
assert.deepEqual([...enclosedFaceIds(buffer,[[-10,-10],[10,-10],[10,10],[-10,10]])],[1]);

// Clipping removes a nearer face, exposing the underlying one.
ids.fill(-1);depth.fill(-Infinity);
rasterFaceIds(ids,depth,60,45,projected,faces,0,4,projected,1);
assert.deepEqual([...boxedFaceIds(buffer,[2,2],[9,9])],[0]);
assert.deepEqual([...enclosedFaceIds(buffer,[[2,2],[9,2],[9,9],[2,9]])],[0]);

// Unindexed display geometry, such as a neighboring plate, occludes a brush pick.
ids.fill(-1);depth.fill(-Infinity);
const neighbor=new Float32Array(triangle(4,4,8));
rasterFaceIds(ids,depth,60,45,neighbor,null,0,0,neighbor,null);
rasterFaceIds(ids,depth,60,45,projected,faces,0,4,projected,null);
assert.deepEqual([...boxedFaceIds(buffer,[2,2],[9,9])],[]);
assert.deepEqual([...enclosedFaceIds(buffer,[[2,2],[9,2],[9,9],[2,9]])],[]);

// Shell highlighting still marks the rear triangle when other geometry occludes the brush.
const covered=new Uint8Array(ids.length);
rasterFaceIds(covered,null,60,45,projected,new Uint32Array([0,1,2,6,7,8]),0,0,projected,null);
assert.equal(covered[6*60+6],1);
assert.equal(covered[29*60+45],1);
assert.equal(covered[29*60+12],0);

// A long narrow triangle exercises the row bounds without filling its entire box.
ids.fill(-1);depth.fill(-Infinity);
const sliver=new Float32Array([0,0,1,55,40,1,53,41,1]);
rasterFaceIds(ids,depth,60,45,sliver,null,0,1,sliver,null);
assert.deepEqual([...boxedFaceIds(buffer,[14,10],[24,18])],[0]);
assert.deepEqual([...boxedFaceIds(buffer,[20,2],[25,7])],[]);

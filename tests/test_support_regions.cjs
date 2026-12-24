const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const read=name=>fs.readFileSync(require.resolve('../desktop/'+name),'utf8');
const {surfaceTopology,supportRegionGeometry}=vm.runInNewContext(
  read('surface-normals.js')+'\n'+read('support-regions.js')+'\n({surfaceTopology,supportRegionGeometry})'
);
const xyz=new Float32Array([
  0,0,5, 12,0,5, 12,12,5, 0,12,5, 0,0,15,
  24,0,7, 30,0,7, 24,6,7,
  0,0,0, 12,0,0, 12,12,0, 0,12,0
]);
const faces=new Uint32Array([0,2,1,0,3,2,0,1,4,5,7,6,8,9,10,8,10,11]);
const geometry=supportRegionGeometry(xyz,faces,surfaceTopology(xyz,faces));
const plain=value=>JSON.parse(JSON.stringify(value));
const point=([face,u,v])=>[0,1,2].map(k=>xyz[3*faces[face*3]+k]*(1-u-v)
  +xyz[3*faces[face*3+1]+k]*u+xyz[3*faces[face*3+2]+k]*v);
const patch=geometry.planar(0);
assert.deepEqual(plain(patch),[0,1], 'shares a planar edge and preserves input IDs');
assert.deepEqual(plain(geometry.planar(2)),[2], 'stops at a fold');
assert.deepEqual(plain(geometry.planar(-1)),[]);
assert.equal(geometry.boundary(patch).length,4,'excludes the triangulation diagonal');

const interior=geometry.sample(patch,'face',4,[],false);
assert.ok(interior.marks.map(point).some(([x,y,z])=>x===4 && y===4 && z===5));
assert.ok(interior.marks.map(point).every(([x,y])=>x>0 && y>0 && x<12 && y<12),'face mode samples the interior');
assert.ok(interior.marks.every(([i,u,v])=>i<2 && u>=0 && v>=0 && u+v<=1));
assert.equal(geometry.sample(patch,'face',4,interior.marks,false).marks.length,0,'repeat adds no duplicates');
const edge=geometry.sample(patch,'edge',4,[],false);
assert.equal(edge.marks.length,12);
for(const mark of edge.marks){
  const [x,y]=point(mark);
  assert.ok(x===0 || y===0 || x===12 || y===12,'lies on the external boundary');
}
const blocked=geometry.sample(patch,'edge',4,[],true,-7);
assert.equal(blocked.marks.length,0,'build-plate-only rejects points above another surface');
assert.equal(blocked.unreachable,12);
assert.equal(geometry.sample(patch,'edge',4,[],false,5).marks.length,0,'zero clearance cannot print a support');

const zones=geometry.overhangs(45);
assert.deepEqual(plain(zones.map(z=>z.region)),[[0,1],[3]]);
assert.deepEqual(plain(zones[1].min),[24,0,7]);
assert.deepEqual(plain(zones[1].max),[30,6,7]);
const second=geometry.sample(zones[1].region,'zone',31,[],false);
assert.deepEqual(plain(second.marks),[[3,1/3,1/3]],'retains a contact on a zone smaller than the grid');
assert.equal(geometry.sample([4,5],'face',4,[],false).marks.length,0,'rejects upward-only contacts');

const tiltedXYZ=new Float32Array(xyz);
for(let i=0;i<4;i++)tiltedXYZ[3*i+2]=5+.75*tiltedXYZ[3*i];
const tilted=supportRegionGeometry(tiltedXYZ,faces,surfaceTopology(tiltedXYZ,faces));
const tiltedPosition=([face,u,v])=>[0,1,2].map(k=>tiltedXYZ[faces[face*3]*3+k]*(1-u-v)
  +tiltedXYZ[faces[face*3+1]*3+k]*u+tiltedXYZ[faces[face*3+2]*3+k]*v);
function projected(contourStep,fillStep,contacts=[],plateOnly=false,include){
  return tilted.projection(patch,{contourStep,fillStep},contacts,plateOnly,-2,include);
}
const borderOnly=projected(4,0),fillOnly=projected(0,4),both=projected(4,4);
assert.equal(borderOnly.contour,12,'contour interval is measured in XY despite the tilted surface');
assert.equal(borderOnly.fill,0);
assert.equal(fillOnly.contour,0);
assert.equal(fillOnly.fill,4,'infill excludes contour points and includes interior tessellation edges');
assert.deepEqual(plain(both.marks),plain([...borderOnly.marks,...fillOnly.marks]));
assert.equal(projected(4,6).contour,both.contour);
assert.equal(projected(3,4).fill,both.fill);
assert.equal(projected(4,4,both.marks).marks.length,0,'applying the same layout again is idempotent');
for(const mark of both.marks){
  const [face,u,v]=mark,[x,,z]=tiltedPosition(mark);
  assert.ok(patch.includes(face) && u>=0 && v>=0 && u+v<=1);
  assert.ok(Math.abs(z-5-.75*x)<1e-6,'contacts follow the original 3D surface');
}
assert.equal(projected(4,4,[],true).unreachable,both.marks.length,'a surface below obstructs plate-only supports');
assert.equal(projected(4,4,[],true,face=>face<4).marks.length,both.marks.length,'excluded parts do not block supports');
assert.deepEqual(plain(tilted.overhangs(45,face=>face!==3).map(zone=>zone.region)),[[0,1]]);

const ringXYZ=new Float32Array([
  0,0,6, 12,0,6, 12,12,6, 0,12,6,
  4,4,6, 8,4,6, 8,8,6, 4,8,6
]);
const ringFaces=new Uint32Array([0,5,1,0,4,5,1,6,2,1,5,6,2,7,3,2,6,7,3,4,0,3,7,4]);
const ring=supportRegionGeometry(ringXYZ,ringFaces,surfaceTopology(ringXYZ,ringFaces));
const ringProjection=ring.projection(ring.overhangs(45)[0].region,{contourStep:4,fillStep:3},[],true,0);
assert.equal(ringProjection.contour,16,'the projected contour includes the hole');
for(const [face,u,v] of ringProjection.marks){
  const [x,y]=[0,1].map(k=>ringXYZ[3*ringFaces[face*3]+k]*(1-u-v)
    +ringXYZ[3*ringFaces[face*3+1]+k]*u+ringXYZ[3*ringFaces[face*3+2]+k]*v);
  assert.ok(!(x>4 && x<8 && y>4 && y<8),'a bounding rectangle would place supports in the opening');
}

const bandXYZ=new Float32Array([
  0,0,0, 10,0,0, 10,10,0, 0,10,0,
  0,0,10, 10,0,10, 10,10,10, 0,10,10,
  20,0,0, 20,10,0, 20,0,10,
]);
const bandFaces=new Uint32Array([0,1,5,0,5,4,1,2,6,1,6,5,2,3,7,2,7,6,3,0,4,3,4,7,8,9,10]);
const band=supportRegionGeometry(bandXYZ,bandFaces,surfaceTopology(bandXYZ,bandFaces));
const section=band.section(0,8,5);
assert.equal(section.chains.length,1,'connects adjacent faces around one contour');
assert.equal(section.lines.length,8,'excludes the unselected triangle');
const onSection=band.sample(section,'section',4,[],false,0);
assert.equal(onSection.marks.length,10,'spacing uses the contour length across triangle boundaries');
assert.ok(onSection.marks.every(([face,u,v])=>face<8 && u>=0 && v>=0 && u+v<=1));
assert.ok(section.lines.flat().every(p=>p[2]===5));
assert.equal(band.sample(section,'section',4,onSection.marks,false,0).marks.length,0);
assert.equal(band.section(0,8,0).lines.length,4,'retains boundary at a shared elevation');
assert.equal(band.section(0,8,11).lines.length,0);

const owner={first:0,end:3};
const baseline=geometry.coverage(owner,[],3,-7,false,true).patches.length;
const nearby=geometry.coverage(owner,[[0,0,0]],3,-7,false,true).patches.length;
assert.ok(baseline>nearby,'adding a nearby manual contact removes covered patches');
const centerCoverage=geometry.coverage(owner,[[0,.5,0]],3,-7,false,true).patches.length;
assert.notEqual(nearby,centerCoverage,'moving a contact updates the uncovered patches');
assert.equal(geometry.coverage(owner,[[0,0,0]],3,-7,true,true).patches.length,baseline,
  'a blocked contact does not count towards straight supports');
assert.equal(geometry.coverage(owner,[[3,0,0]],3,-7,false,false).patches.length,baseline,
  'contacts belonging to other parts do not cover the selected part');
assert.equal(geometry.coverage(owner,[],3,5,false,false).patches.length,0,
  'the plate directly supports surfaces seated on the floor');

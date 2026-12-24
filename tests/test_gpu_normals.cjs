const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../desktop/viewer.js'),'utf8');
const gpuSource=source.slice(source.indexOf('  function createGpu(gl)'),source.indexOf('  let ctx=context?null:'));
let bound,id=0;
const calls=[];
const gl=new Proxy({
  createProgram:()=>({}),createShader:()=>({}),createBuffer:()=>++id,
  getShaderParameter:()=>true,getProgramParameter:()=>true,
  getAttribLocation:(_,name)=>name,getUniformLocation:(_,name)=>name,
  bindBuffer(target,buffer){bound=buffer;},
  bufferData(target,data,usage){calls.push({op:'data',buffer:bound,data});},
  bufferSubData(target,offset,data){calls.push({op:'sub',buffer:bound,offset,data});},
  vertexAttribPointer(...args){calls.push({op:'attribute',args});},
  drawArrays(...args){calls.push({op:'draw',args});},
  drawElements(...args){calls.push({op:'elements',args});},
},{get:(obj,key)=>key in obj?obj[key]:(/^[A-Z_]+$/.test(key)?key:()=>{})});
const normals=new Float32Array([0,0,1, .70710677,0,.70710677, -1,0,0, 0,-1,0, 0,0,-1, .6,.8,0]);
const state={
  supportContactDepthBias:.0001,supportContactGrazingAngle:.08,renderSupportContacts:null,
  projectionDepth:()=>2.1,showEditableSupportMarks:()=>state.manual,
  xyz:new Float32Array([0,0,0,1,0,0,0,1,0,1,1,0]),
  faces:new Uint32Array([0,1,2,1,3,2,0,2,3]),modelFaces:new Uint32Array([0,1,2,1,3,2]),
  modelNormals:normals,modelCavity:new Float32Array(18).fill(.1234567),
  hollowMesh:null,renderSupport:{normals:new Float32Array([0,0,1,0,0,1,0,0,1])},visible:true,
  xAxis:[1,0,0],yAxis:[0,1,0],zAxis:[0,0,1],sx:1,sy:1,radius:2,camera:[0,0,0],centerZ:0,
  resinRGB:[156,214,212],resinOpacity:1,plate:null,bed:[100,100],pixelX:1,sectionZ:null,highlight:null,editNormals:null,editing:false,
  lightBasis:()=>[[1,0,0],[0,1,0],[0,0,1]],tableLightDirection:()=>[0,0,1],
  faceHidden:()=>false,drain:false,manual:false,editContacts:false,selectedContact:-1,drains:[],points:[],supportRegion:null,overhangs:false,location:()=>[0,0,0],
};
const context=vm.createContext(state);
const make=vm.runInContext(gpuSource+'\ncreateGpu',context);
let gpu=make(gl);gpu.set();
const subs=calls.filter(c=>c.op==='sub');
assert.equal(subs[0].data.BYTES_PER_ELEMENT,2);
assert.equal(subs[1].offset,normals.length*2);
assert.equal(subs[1].data.length,9);
for(let i=0;i<normals.length;i++)assert.ok(Math.abs(subs[0].data[i]/32767-normals[i])<=1/65534+1e-8);
assert.ok(calls.some(c=>c.op==='data'&&c.data===state.faces.length*6));
assert.ok(calls.some(c=>c.op==='data'&&c.data===state.modelCavity));
calls.length=0;gpu.draw();
assert.ok(calls.some(c=>c.op==='attribute'&&c.args[0]==='normal'&&c.args[2]==='SHORT'&&c.args[3]===true));
assert.deepEqual(calls.filter(c=>c.op==='draw').map(c=>c.args),[['TRIANGLES',0,6],['TRIANGLES',6,3]]);
state.highlight=[{first:0,end:1,dim:true},{first:1,end:2,dim:false}];state.editNormals=[[1,0,0],[0,1,0],[0,0,1]];
state.editing=true;state.manual=true;state.points=[[0,0,0]];
calls.length=0;gpu.draw();
assert.deepEqual(calls.filter(c=>c.op==='draw').map(c=>c.args),[['TRIANGLES',0,3],['TRIANGLES',3,3],['POINTS',0,1]]);
calls.length=0;state.xyz[3]=2;gpu.update({first:1,end:2});
const update=calls.find(c=>c.op==='sub');assert.equal(update.offset,36);assert.equal(update.data[0],2);assert.equal(update.data.length,9);
// A fresh GPU after context restore rebuilds the same compact data.
calls.length=0;gpu=make(gl);gpu.set();assert.equal(calls.find(c=>c.op==='sub').data.byteLength,normals.length*2);
// A million triangles retains every corner, using 18 MB instead of 36 MB of normals.
state.modelFaces=new Uint32Array(3000000);state.faces=state.modelFaces;
state.modelNormals=new Float32Array(9000000);state.renderSupport=null;state.visible=false;state.modelCavity=null;
calls.length=0;gpu.set();assert.equal(calls.find(c=>c.op==='sub').data.byteLength,18000000);
console.log('GPU normals: precision, ranges, support, marker, update, restore, and million-triangle checks passed');

// Smooth grid-like repetition shares corners; exact cavity and normal seams
// remain separate even at the same original vertex. Index order is unchanged.
state.faces=new Uint32Array(60000);state.modelFaces=state.faces;
state.modelNormals=new Float32Array(180000);state.modelCavity=new Float32Array(180000);
for(let i=0;i<60000;i++){state.faces[i]=i%4;state.modelNormals[i*3+2]=1;}
state.modelNormals[0]=1;state.modelNormals[2]=0; // normal seam at vertex 0
state.modelCavity[4*3]=.125; // field seam at the same vertex
state.modelCavity[8*3]=.12500001; // retain distinct Float32 values exactly
state.editing=false;state.manual=false;state.highlight=null;state.renderSupport=null;state.visible=false;
calls.length=0;gpu.set();
let uploads=calls.filter(c=>c.op==='data');
let index=uploads.find(c=>c.data instanceof Uint32Array)?.data;
// Cross-realm arrays do not share constructors.
index=uploads.find(c=>c.data?.BYTES_PER_ELEMENT===4 && c.data.constructor.name==='Uint32Array').data;
const vertexUpload=uploads.find(c=>c.data?.constructor.name==='Float32Array').data;
assert.equal(vertexUpload.length/3,7);
assert.notEqual(index[0],index[4]);assert.notEqual(index[4],index[8]);assert.notEqual(index[8],index[12]);
for(let i=12;i<60000;i++)assert.equal(index[i],index[12+i%4]);
calls.length=0;gpu.draw();assert.deepEqual(calls.find(c=>c.op==='elements').args,['TRIANGLES',60000,'UNSIGNED_INT',0]);
state.highlight=[{first:0,end:1,dim:true},{first:1,end:20000,dim:false}];
calls.length=0;gpu.draw();assert.deepEqual(calls.filter(c=>c.op==='elements').map(c=>c.args),[['TRIANGLES',3,'UNSIGNED_INT',0],['TRIANGLES',59997,'UNSIGNED_INT',12]]);
// Asynchronously arriving cavity data can split previously shared vertices.
state.modelCavity[12*3]=.75;calls.length=0;gpu.setCavity();
assert.equal(calls.find(c=>c.op==='data'&&c.data?.constructor.name==='Float32Array').data.length/3,8);
state.editing=true;calls.length=0;gpu.update({first:0,end:1});
assert.ok(calls.some(c=>c.op==='sub'));calls.length=0;gpu.draw();assert.ok(calls.some(c=>c.op==='draw'));
state.editing=false;calls.length=0;gpu.update({first:0,end:1});
assert.ok(calls.some(c=>c.op==='data'&&c.data?.constructor.name==='Uint32Array'));
console.log('Indexed GPU: 60,000 corners -> 7 vertices; exact field/normal seams, ranges, cavity arrival, edit fallback passed');
// Actual connected planar mesh and the production cavity/normal builders.
const surfaces=vm.runInNewContext(fs.readFileSync(require.resolve('../desktop/surface-normals.js'),'utf8')+'\n'+fs.readFileSync(require.resolve('../desktop/surface-cavity.js'),'utf8')+'\n({surfaceNormals,cavityField})');
const side=101,grid=[],triangles=[];
for(let y=0;y<side;y++)for(let x=0;x<side;x++)grid.push(x,y,0);
for(let y=0;y<side-1;y++)for(let x=0;x<side-1;x++){
  const a=y*side+x,b=a+1,c=a+side,d=c+1;triangles.push(a,b,c,b,d,c);
}
state.xyz=new Float32Array(grid);state.faces=new Uint32Array(triangles);state.modelFaces=state.faces;
state.modelNormals=surfaces.surfaceNormals(state.xyz,state.faces);state.modelCavity=surfaces.cavityField(state.xyz,state.faces,.9);
state.highlight=null;calls.length=0;gpu.set();
const compactPositions=calls.find(c=>c.op==='data'&&c.data?.constructor.name==='Float32Array').data;
const compactIndices=calls.find(c=>c.op==='data'&&c.data?.constructor.name==='Uint32Array').data;
assert.equal(compactPositions.length/3,10201);
for(let corner=0;corner<state.faces.length;corner++)for(let axis=0;axis<3;axis++)
  assert.equal(compactPositions[compactIndices[corner]*3+axis],state.xyz[state.faces[corner]*3+axis]);
console.log('Production grid: 20,000 triangles, 60,000 corners -> 10,201 GPU vertices; geometry exactly preserved');
// High valence with an exact field seam at every corner safely declines reuse.
state.faces.fill(0);state.modelCavity=new Float32Array(180000);
for(let corner=0;corner<60000;corner++)state.modelCavity[corner*3]=corner;
calls.length=0;gpu.set();assert.ok(calls.some(c=>c.op==='sub'));
console.log('60,000 distinct seams at one vertex: bounded search completed, expanded fallback preserved every corner');
// Indexed supports keep face-order offsets and a zero cavity field.
state.faces=new Uint32Array([...triangles,0,1,side]);state.modelFaces=new Uint32Array(triangles);
state.modelCavity=surfaces.cavityField(state.xyz,state.modelFaces,.9);
state.visible=true;state.renderSupport={normals:new Float32Array([0,0,1,0,0,1,0,0,1])};
calls.length=0;gpu=make(gl);gpu.set();gpu.draw();
assert.deepEqual(calls.filter(c=>c.op==='elements').map(c=>c.args),[['TRIANGLES',60000,'UNSIGNED_INT',0],['TRIANGLES',3,'UNSIGNED_INT',240000]]);
console.log('Indexed context restore and support stream offsets passed');

// The GTK pass list must preserve byte offsets and never upload mesh geometry on orbit.
const packets=[];
Object.assign(context,{btoa,innerWidth:800,innerHeight:600});
const createGtk=vm.runInContext(fs.readFileSync(require.resolve('../desktop/gtk-scene.js'),'utf8')+'\ngtkSceneBackend',context);
const gtk=createGtk({postMessage:text=>packets.push(JSON.parse(text))});
const native=make(gtk);
native.set();
const rect={left:0,top:0,width:800,height:580};
function nativeFrame(){
  gtk.begin({},rect,false);native.draw();gtk.present();
  return packets.at(-1).frame;
}
const opaque=nativeFrame();
assert.deepEqual(opaque.draws.map(d=>[d.indexed,d.first,d.count,d.uniforms.supports]),[[true,0,60000,0],[true,60000,3,1]]);
const key=opaque.draws[0].indices;
const indices=Buffer.alloc(packets.find(m=>m.buffer===key && m.size!==undefined).size);
for(const packet of packets.filter(m=>m.buffer===key && m.bytes))Buffer.from(packet.bytes,'base64').copy(indices,packet.offset);
const expectedIndices=calls.find(c=>c.op==='data'&&c.data?.constructor.name==='Uint32Array').data;
assert.deepEqual(indices,Buffer.from(expectedIndices.buffer,expectedIndices.byteOffset,expectedIndices.byteLength));
packets.length=0;
state.sx=.75;state.resinOpacity=.46;
const transparent=nativeFrame();
assert.equal(packets.length,1);
assert.equal(transparent.draws[1].writeColor,false);
assert.equal(transparent.draws[2].blend,true);
assert.equal(transparent.draws[2].uniforms.projection[0],.75);
assert.equal(opaque.draws[0].uniforms.projection[0],1);
console.log('GTK mesh uploads, indexed supports, camera-only frames and transparent passes passed');

// A large multi-shell model keeps identical triangles and attributes for
// every camera pose, including when returning to the starting projection.
{
  const side=201,perShell=side*side, vertices=[], corners=[];
  for(let shell=0;shell<2;shell++){
    for(let y=0;y<side;y++)for(let x=0;x<side;x++)vertices.push(x,y,0);
    for(let y=0;y<side-1;y++)for(let x=0;x<side-1;x++){
      const a=shell*perShell+y*side+x;
      corners.push(a,a+1,a+side,a+1,a+side+1,a+side);
    }
  }
  state.xyz=new Float32Array(vertices);
  state.faces=state.modelFaces=new Uint32Array(corners);
  state.renderSupport=null;state.visible=false;
  state.resinOpacity=1;state.modelCavity=null;state.modelNormals=new Float32Array(corners.length*3);
  native.set();
  const model=nativeFrame().draws[0];
  packets.length=0;
  const xAxis=state.xAxis,zAxis=state.zAxis;
  state.xAxis=[0,0,-1];state.zAxis=[1,0,0];
  const orbit=nativeFrame().draws[0];
  assert.notDeepEqual(orbit.uniforms.projection,model.uniforms.projection);
  assert.deepEqual(orbit.attributes,model.attributes);
  assert.equal(orbit.indices,model.indices);
  assert.equal(orbit.count,corners.length);
  state.xAxis=xAxis;state.zAxis=zAxis;
  assert.deepEqual(nativeFrame().draws[0],model);
  assert.equal(packets.length,2);
}

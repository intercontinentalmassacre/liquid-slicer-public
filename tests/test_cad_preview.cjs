const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../desktop/viewer.js'),'utf8');
const normals=fs.readFileSync(require.resolve('../desktop/surface-normals.js'),'utf8');
const decode=vm.runInNewContext(normals+'\n'+source+'\ndecodeCadPreview',{atob});
const vertices=Buffer.from(new Float32Array([0,0,0, 1,0,0, 0,1,0]).buffer).toString('base64');
const faces=Buffer.from(new Uint32Array([0,1,2]).buffer).toString('base64');
const preview=decode({vertices,faces});
assert.equal(preview.expanded.length,9);assert.equal(preview.normals.length,9);
assert.deepEqual(Array.from(preview.expanded),[0,0,0,1,0,0,0,1,0]);
assert.throws(()=>decode({vertices,faces:'AAAA'}));
assert.throws(()=>decode({vertices,faces:Buffer.from(new Uint32Array([0,1,9]).buffer).toString('base64')}));
const maskCode=source.slice(source.indexOf('  function maskHiddenFaces(mesh)'),source.indexOf('  function updateRenderMesh()'));
const original=new Uint32Array([0,1,2, 1,2,3, 2,3,4]);
const maskCtx={parts:[{id:'a',first:0,end:1},{id:'b',first:1,end:2},{id:'c',first:2,end:3}],
  edgeFeaturePreview:null,cadPreview:{replacedIds:['a','c']},hiddenFaces:[],sourceMesh:{faces:original},faceHidden:()=>false};
const mask=vm.runInNewContext(maskCode+'\nmaskHiddenFaces',maskCtx);
assert.deepEqual(Array.from(mask({faces:original}).faces),[0,0,0,1,2,3,0,0,0]);
assert.deepEqual(Array.from(original),[0,1,2,1,2,3,2,3,4]);
maskCtx.cadPreview=null;assert.equal(mask({faces:original}).faces,original);
// Exercise the real GPU renderer with and without a loaded source model.
const gpuCode=source.slice(source.indexOf('  function createGpu(gl)'),source.indexOf('  let ctx=context?null:'));
let id=0,bound;const calls=[];
const gl=new Proxy({createProgram:()=>({}),createShader:()=>({}),createBuffer:()=>++id,
 getShaderParameter:()=>true,getProgramParameter:()=>true,getAttribLocation:(_,v)=>v,getUniformLocation:(_,v)=>v,
 bindBuffer(target,buffer){bound=buffer;},bufferData(target,data){calls.push({type:'upload',bound,data});},
 bufferSubData(){},vertexAttribPointer(){},drawArrays(...args){calls.push({type:'draw',args});},drawElements(){}},
 {get:(target,key)=>key in target?target[key]:(/^[A-Z_]+$/.test(key)?key:()=>{})});
const state={xyz:null,faces:null,modelFaces:null,modelNormals:null,modelCavity:null,hollowMesh:null,renderSupport:null,visible:false,
 supportContactDepthBias:.0001,supportContactGrazingAngle:.08,renderSupportContacts:null,
 projectionDepth:()=>105,showEditableSupportMarks:()=>false,
 xAxis:[1,0,0],yAxis:[0,1,0],zAxis:[0,0,1],sx:1,sy:1,radius:100,camera:[0,0,0],centerZ:0,
 resinRGB:[156,214,212],resinOpacity:1,plate:null,bed:[100,100],pixelX:1,sectionZ:null,highlight:null,editNormals:null,editing:false,
 lightBasis:()=>[[1,0,0],[0,1,0],[0,0,1]],tableLightDirection:()=>[0,0,1],world:{extent:0},worldCeiling:0,
 faceHidden:()=>false,drain:false,manual:false,editContacts:false,selectedContact:-1,drains:[],points:[],supportRegion:null,overhangs:false,location:()=>[0,0,0]};
const make=vm.runInNewContext(gpuCode+'\ncreateGpu',state),gpu=make(gl);
gpu.setCad(preview);calls.length=0;gpu.draw();
assert.deepEqual(calls.filter(c=>c.type==='draw').map(c=>c.args),[['TRIANGLES',0,3]]);
state.xyz=preview.xyz;state.faces=state.modelFaces=preview.faces;state.modelNormals=preview.normals;
gpu.set();calls.length=0;gpu.draw();
assert.deepEqual(calls.filter(c=>c.type==='draw').map(c=>c.args),[['TRIANGLES',0,3],['TRIANGLES',0,3]]);
gpu.setCad(null);calls.length=0;gpu.draw();
assert.deepEqual(calls.filter(c=>c.type==='draw').map(c=>c.args),[['TRIANGLES',0,3]]);
// The same preview buffers are captured by the native GTK GL bridge.
const packets=[],gtkFactory=vm.runInNewContext(fs.readFileSync(require.resolve('../desktop/gtk-scene.js'),'utf8')+'\ngtkSceneBackend',{innerWidth:800,innerHeight:600,btoa});
const gtk=gtkFactory({postMessage:value=>packets.push(JSON.parse(value))}),native=make(gtk);
state.xyz=null;state.faces=null;state.modelFaces=null;state.modelNormals=null;
native.setCad(preview);gtk.begin({}, {left:0,top:0,width:800,height:600}, false);native.draw();gtk.present();
let frame=packets.at(-1).frame;
assert.equal(frame.draws.length,1);assert.equal(frame.draws[0].count,3);assert.equal(frame.draws[0].indexed,false);
native.setCad(null);gtk.begin({}, {left:0,top:0,width:800,height:600}, false);native.draw();gtk.present();
frame=packets.at(-1).frame;assert.equal(frame.draws.length,0);
// Exercise the actual viewer lifecycle, including a first body on an empty bed.
{
  const stage={addEventListener(){}},canvas={parentElement:stage,classList:{toggle(){}},
    getBoundingClientRect:()=>({left:0,top:0,width:800,height:600}),getContext:type=>type==='webgl2'?gl:null,
    closest:()=>null,addEventListener(){},focus(){}};
  let frame;const doc={getElementById:id=>id==='plate'?{}:null,body:{classList:{contains:()=>true}},
    documentElement:{dataset:{},classList:{add(){},remove(){}}}};
  const env={document:doc,window:{addEventListener(){},devicePixelRatio:1},parts:[],atob,
    requestAnimationFrame:fn=>{frame=fn;return 1;},drawLiquidBed(){},screenScaleMm:()=>10,
    matchMedia:()=>({matches:true,addEventListener(){}}),ResizeObserver:class{observe(){}},
    performance:{now:()=>0},setTimeout,clearTimeout,cavityField:()=>null};
  const editor=vm.runInNewContext(fs.readFileSync(require.resolve('../desktop/plate-world.js'),'utf8')+'\n'+normals+'\n'+source+'\nmeshEditor',env)(canvas);
  let api;editor.attachTableTools(value=>{api=value;return {draw(){},dragging(){return false;}};});
  editor.fitBed();frame();const before=Array.from(api.project([1,2,3]));
  calls.length=0;assert.equal(editor.setCadPreview({token:null,part:null,replacedIds:[],vertices,faces}),true);frame();
  assert.ok(calls.some(c=>c.type==='draw' && c.args[2]===3));
  assert.deepEqual(Array.from(api.project([1,2,3])),before);
  assert.equal(editor.setCadPreview({token:'stale',part:null,vertices,faces}),false);
  assert.equal(editor.setCadPreview({token:null,part:null,vertices,faces:'AAAA'}),false);
  calls.length=0;editor.setCadPreview(null);frame();
  assert.equal(calls.filter(c=>c.type==='draw').length,0);
  assert.deepEqual(Array.from(api.project([1,2,3])),before);
  const originalVertices=new Float32Array([0,0,0,1,0,0,0,1,0]), originalFaces=new Uint32Array([0,1,2]);
  env.parts.push({id:'a',first:0,end:1,hidden:false});
  editor.load(originalVertices,originalFaces,'scene1',[1,1,1]);frame();
  const loadedProjection=Array.from(api.project([1,2,3]));
  calls.length=0;
  assert.equal(editor.setCadPreview({token:'scene1',part:'a',replacedIds:['a'],vertices,faces}),true);
  assert.deepEqual(Array.from(originalFaces),[0,1,2]);
  assert.ok(calls.some(c=>c.type==='upload' && c.data?.constructor.name==='Float32Array' &&
    c.data.length===9 && Array.from(c.data).every(value=>value===0)));
  frame();assert.deepEqual(Array.from(api.project([1,2,3])),loadedProjection);
  calls.length=0;editor.load(originalVertices,originalFaces,'scene2',[1,1,1]);frame();
  assert.equal(calls.filter(c=>c.type==='draw' && c.args[2]===3).length,1);
}
// Chunk-assembled typed arrays are accepted without a source-buffer copy.
const rawVertices=new Float32Array([0,0,0,1,0,0,0,1,0]),rawFaces=new Uint32Array([0,1,2]);
const typed=decode({vertices:rawVertices,faces:rawFaces});
assert.equal(typed.xyz,rawVertices);assert.equal(typed.faces,rawFaces);

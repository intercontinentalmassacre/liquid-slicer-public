const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const read=name=>fs.readFileSync(require.resolve('../desktop/'+name),'utf8');
const viewer=read('viewer.js'),source=read('surface-cavity.js');
const {surfaceTopology,cavityField}=vm.runInNewContext(read('surface-normals.js')+'\n'+source+'\n({surfaceTopology,cavityField})');
const urls=new Map(),workers=[];
let failConstructor=false,revoked=0;
class BlobMock{constructor(parts){this.source=parts.join('');}}
class WorkerMock{
  constructor(url){if(failConstructor)throw Error('CSP');this.source=urls.get(url).source;workers.push(this);}
  postMessage(data,transfer){this.data=structuredClone(data,{transfer});}
  terminate(){this.terminated=true;}
  complete(){
    const self={postMessage:field=>this.onmessage?.({data:field})};
    vm.runInNewContext(this.source,{self,Float32Array});
    self.onmessage({data:this.data});
  }
}
const start=vm.runInNewContext(viewer+'\nstartCavityWorker',{
  document:{getElementById:()=>({textContent:source})},Blob:BlobMock,Worker:WorkerMock,Float32Array,
  URL:{createObjectURL:blob=>{const url='blob:'+urls.size;urls.set(url,blob);return url;},revokeObjectURL:url=>{urls.delete(url);revoked++;}}
});
// Preserve offsets, visible ranges and the original backing buffers.
const backing=new Float32Array([99,0,0,0,1,0,0,0,1,0,0,0,1,99]);
const xyz=backing.subarray(1,13),indexBacking=new Uint32Array([99,0,1,2,1,0,3,99]);
const faces=indexBacking.subarray(1,7),expected=cavityField(xyz,faces,.9);
let result,failed,callbacks=0;
const complete=(field,error)=>{result=field;failed=error;callbacks++;};
const topology=surfaceTopology(xyz,faces);
start(xyz,faces,topology,complete);
assert.equal(topology.normals.length,0);assert.equal(topology.twins.length,0);
assert.deepEqual(Array.from(workers[0].data.xyz),Array.from(xyz));
assert.deepEqual(Array.from(workers[0].data.faces),Array.from(faces));
assert.equal(backing.length,14);assert.equal(indexBacking.length,8);
workers[0].complete();
assert.deepEqual(Array.from(result),Array.from(expected));
assert.equal(callbacks,1);assert.equal(failed,false);assert.ok(workers[0].terminated);assert.equal(urls.size,0);
// A queued late completion cannot publish after cancellation.
const cancel=start(xyz,faces,surfaceTopology(xyz,faces),complete),late=workers[1].onmessage;
cancel();cancel();late({data:new Float32Array(faces.length*3)});
assert.equal(callbacks,1);assert.ok(workers[1].terminated);
// CSP/creation errors and runtime failures leave an empty field and release URLs.
failConstructor=true;
start(xyz,faces,surfaceTopology(xyz,faces),complete);
assert.equal(result,null);assert.equal(failed,true);assert.equal(callbacks,2);assert.equal(urls.size,0);
failConstructor=false;
start(xyz,faces,surfaceTopology(xyz,faces),complete);
let prevented=false;workers[2].onerror({preventDefault(){prevented=true;}});
assert.ok(prevented);assert.equal(result,null);assert.equal(failed,true);assert.equal(callbacks,3);assert.equal(urls.size,0);
assert.equal(revoked,4);
console.log('cavity worker: shared algorithm, subarrays, owned mesh buffers, cancellation, CSP and errors passed');
// A blocked Worker leaves the initial draw available. A queued fallback must
// not publish to a cleared scene or to a newly loaded mesh.
const timers=new Map();
let timerId=0,calculations=0;
const noop=()=>{};
const canvas={getContext:()=>null,addEventListener:noop,parentElement:{addEventListener:noop}};
const editor=vm.runInNewContext(read('plate-world.js')+'\n'+viewer+'\nmeshEditor',{
  document:{getElementById:()=>null},window:{addEventListener:noop},
  matchMedia:()=>({addEventListener:noop}),ResizeObserver:class{observe(){}},
  requestAnimationFrame:()=>1,
  setTimeout:fn=>{const id=++timerId;timers.set(id,fn);return id;},clearTimeout:id=>timers.delete(id),
  surfaceTopology:(v,f)=>({twins:new Int32Array(f.length)}),surfaceNormals:()=>null,
  cavityField:()=>{calculations++;return null;}
})(canvas);
const manyFaces=new Uint32Array(60000);
editor.load(xyz,manyFaces,'first',[1,1,1]);
assert.equal(calculations,0);
const obsolete=[...timers.values()][0];
editor.clear();obsolete();assert.equal(calculations,0);
editor.load(xyz,manyFaces,'second',[1,1,1]);
const replaced=[...timers.values()].at(-1);
editor.load(xyz,manyFaces.slice(),'third',[1,1,1]);
replaced();assert.equal(calculations,0);
[...timers.values()].at(-1)();
assert.equal(calculations,1);assert.equal(editor.token,'third');
console.log('cavity viewer fallback: deferred computation, clear and replacement generations passed');

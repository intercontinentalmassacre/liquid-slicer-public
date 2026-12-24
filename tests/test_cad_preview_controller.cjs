const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const source=fs.readFileSync(require.resolve('../desktop/cad-preview.js'),'utf8');
const readChunk=fs.readFileSync(require.resolve('../desktop/scene.js'),'utf8')
  .split('function readMeshChunk')[1].split('function requestChunk')[0];
let scheduled, nextTimer=0;
const messages=[], overlays=[];
const viewer={token:'current',setCadPreview(data){overlays.push(data);return data?.vertices!=='rejected';}};
let receive, updates=0;
const window={dispatchEvent(event){assert.equal(event.type,'cadpreviewchange');updates++;}};
vm.runInNewContext('function readMeshChunk'+readChunk+source,{
  viewer,window,Event,atob,
  host:{onMessage(fn){receive=fn;}},
  post:data=>messages.push(JSON.parse(JSON.stringify(data))),
  setTimeout(fn,delay){assert.equal(delay,150);scheduled={fn,id:++nextTimer};return nextTimer;},
  clearTimeout(id){if(scheduled?.id===id)scheduled=null;}
});

const manager=window.cadPreview;
const advance=()=>{const {fn}=scheduled;scheduled=null;fn();};
const args={action:'cad_extrude',token:'current',part:'body',index:0,feature:{depth:4}};
manager.request('editor',args);
manager.request('editor',{...args,feature:{depth:7}});
assert.equal(messages.length,0);
advance();
const running=messages.at(-1);
assert.deepEqual(running,{...args,feature:{depth:7},cmd:'cad_preview',request:2});

manager.request('editor',args);
assert.deepEqual(messages.at(-1),{cmd:'cancel_cad_preview',request:2});
receive({cadPreview:{...running,vertices:'old',faces:'old'}});
assert.deepEqual(overlays,[]);
advance();
const latest=messages.at(-1);
receive({cadPreview:{...latest,part:'wrong',vertices:'xx',faces:'xx'}});
assert.deepEqual(overlays,[]);
const rendered={...latest,vertices:'new',faces:'new'};
receive({cadPreview:rendered});
assert.deepEqual(overlays,[rendered]);
manager.clear('elsewhere');
assert.deepEqual(overlays,[rendered]);

manager.request('other',{action:'finish_edge',token:'current',part:'body'});
assert.deepEqual(overlays,[rendered,null]);
manager.request('editor',args);
assert.equal(manager.status('editor'),null);
advance();
const edge=messages.at(-1);
assert.equal(edge.action,'finish_edge');
receive({cadPreview:{...edge,error:'Размер слишком велик.'}});
assert.equal(manager.status('other').phase,'error');
assert.equal(manager.status('other').error,'Размер слишком велик.');
manager.request('other',{action:'finish_edge',token:'current',part:'body'});
assert.equal(scheduled,null);
viewer.token='next';
receive({mesh:true});
assert.equal(manager.status('other'),null);

viewer.token=undefined;
manager.request('editor',{...args,token:null,part:null,index:null});
advance();
const empty=messages.at(-1);
const result={...empty,vertices:'first',faces:'first',replacedIds:[]};
receive({cadPreview:result});
assert.deepEqual(overlays,[rendered,null,result]);
viewer.token='new-plate';
receive({mesh:true});
assert.equal(overlays.at(-1),null);
assert.ok(updates>=7);

manager.request('editor',{...args,token:'new-plate'});
advance();
const {request,token,part}=messages.at(-1), identity={request,token,part};
receive({cadPreview:{...identity,vertices:12,faces:12}});
assert.deepEqual(messages.at(-1),{cmd:'cad_preview_chunk',request,token,stream:'vertices',offset:0});
const chunk=(stream,offset,bytes)=>({cadPreviewChunk:{...identity,stream,offset,chunk:Buffer.from(bytes).toString('base64')}});
receive(chunk('vertices',4,[0,0,0,0]));
assert.equal(messages.at(-1).offset,0);
receive(chunk('vertices',0,[0,0,128,63]));
assert.equal(messages.at(-1).offset,4);
receive(chunk('vertices',4,new Uint8Array(8)));
assert.equal(messages.at(-1).stream,'faces');
receive(chunk('faces',0,new Uint8Array(12)));
assert.deepEqual(messages.at(-1),{cmd:'cancel_cad_preview',request});
assert.equal(manager.status('editor').phase,'ready');
assert.deepEqual(Array.from(overlays.at(-1).vertices),[1,0,0]);
assert.deepEqual(Array.from(overlays.at(-1).faces),[0,0,0]);

manager.request('editor',{...args,token:'new-plate',index:1});
advance();
receive({cadPreview:{...messages.at(-1),noChange:true}});
assert.equal(manager.status('editor').phase,'ready');
assert.equal(overlays.at(-1),null);

manager.request('editor',{...args,token:'new-plate',index:2});
advance();
receive({cadPreview:{...messages.at(-1),vertices:'rejected',faces:'test'}});
assert.equal(manager.status('editor').phase,'error');
assert.match(manager.status('editor').error,/показать/);

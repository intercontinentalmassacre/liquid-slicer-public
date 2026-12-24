// Exercise the real scene message handler without a browser or printer.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const nodes=new Map(),handlers=[],sent=[];
const get=id=>{
  if(!nodes.has(id))nodes.set(id,{value:id==='machine'?'mars5-ultra':'auto',disabled:false,hidden:false,
    addEventListener(){},setAttribute(){}});
  return nodes.get(id);
};
const viewer={token:'model',points:[],drains:[],refreshView(){},discardSupports(){},hasSupports:false};
let forgotten=0;
const context=vm.createContext({window:{liquidDesktop:{postMessage(m){sent.push(m.cmd);},onMessage(h){handlers.push(h);}}},
  parts:[],externalLayers:false,document:{getElementById:get},meshEditor:()=>viewer,desktopControls(){},forgetLayers(){forgotten++;}});
vm.runInContext(fs.readFileSync(require.resolve('../desktop/scene.js'),'utf8'),context);
const run=source=>vm.runInContext(source,context),receive=handlers[0];
run("db={};machines={'mars5-ultra':{sdcp:['Mars 5 Ultra']}}");

// The desktop importer cannot know whether the form has changed since its last slice.
for(const changed of [false,true]){
  receive({done:true,job:'slice',ready:true});
  assert.equal(get('upload').disabled,false);
  if(changed)run('dirty()');
  assert.equal(sent.includes('invalidate_slice'),changed);
  receive({loading:true});
  assert.equal(get('upload').disabled,true);
  receive({done:true,text:'Damaged STL'});
  assert.equal(get('upload').disabled,changed);
  assert.equal(run('active'),false);
  assert.equal(get('state').textContent,'Damaged STL');
}

// Support previews preserve readiness; slice and upload replies explicitly set it.
receive({done:true,job:'preview',ready:true});
assert.equal(get('upload').disabled,true);
receive({done:true,job:'slice',ready:true});
receive({done:true,job:'preview',ready:false});
assert.equal(get('upload').disabled,false);
receive({done:true,job:'slice',ready:false});
assert.equal(get('upload').disabled,true);
receive({done:true,job:'slice',ready:true});
receive({done:true,job:'upload',ready:true,text:'Connection failed'});
assert.equal(get('upload').disabled,false);

sent.length=0;
run('ready=false;dirty()');
assert.deepEqual(sent,[]);
run('externalLayers=true;dirty()');
assert.deepEqual(sent,['invalidate_slice']);

// An import failure also leaves the current layer preview intact.
const workspace=fs.readFileSync(require.resolve('../desktop/workspace.js'),'utf8');
const start=workspace.indexOf('  if(m.done){'),end=workspace.indexOf('  if(m.repairReport',start);
assert.ok(start>=0 && end>start);
Object.assign(context,{tableTools:{},ownLayerGeometry:null,ownIslandReport:null,setIslandReport(){},
  controls(){},layoutPending:true});
run('function receiveWorkspace(m){'+workspace.slice(start,end)+'}');
const before=forgotten;
run('receiveWorkspace({done:true,text:"Damaged STL"})');
assert.equal(forgotten,before);
assert.equal(run('layoutPending'),false);
run('receiveWorkspace({done:true,job:"slice",ready:false})');
assert.equal(forgotten,before+1);

const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../desktop/workspace.js'), 'utf8');
const start = source.indexOf('let navigationRevision=');
const end = source.indexOf('function layerPage(', start);
assert.ok(start >= 0 && end > start);

const posted = [], scheduled = [], chosen = [];
const context = vm.createContext({
  window:{}, workspacePage:'layersTab', sidebarExpanded:true, ready:false, showingLayers:true, layerCount:10, layerToken:'own', desiredLayer:1,
  displayedLayer:1, playingLayers:false, post:m=>posted.push(m.state),
  queueMicrotask:fn=>scheduled.push(fn),
  requestLayer:n=>{chosen.push(n);context.desiredLayer=n;},
  toggleLayerPlayback:()=>{context.playingLayers=!context.playingLayers;}
});
vm.runInContext(source.slice(start,end),context);
const navigate = (token,revision,value)=>context.window.navigateLayers({token,revision,action:'layer',value});
function sync(){
  context.syncLayerNavigation();
  assert.equal(scheduled.length,1);
  scheduled.shift()();
}
vm.runInContext("layerHeight='Z слоя 0,05 мм';layerExposure='Засветка 2 с';",context);
sync();
assert.equal(posted.at(-1).height,'Z слоя 0,05 мм');
navigate('previous-job',7,8);
navigate('own',2,4);
navigate('own',1,2);
navigate('own',3,7);
sync();
assert.deepEqual(chosen,[4,7]);
assert.equal(posted.at(-1).index,7);
assert.equal(posted.at(-1).height,'');
assert.equal(posted.at(-1).revision,3);

context.displayedLayer=7;
context.window.navigateLayers({token:'own',revision:4,action:'play'});
sync();
assert.equal(posted.at(-1).playing,true);
context.showingLayers=false;
context.workspacePage='prepareTab';
navigate('own',5,2);
sync();
assert.equal(posted.at(-1),null);
assert.deepEqual(chosen,[4,7]);

// Preparation uses the slicer's sample plane, including an offset print floor.
const cuts=[];
Object.assign(context,{
  ready:true,modelSliceToken:'model-2',modelLayer:1,modelSectionZ:null,
  ownIslandReport:{layers:[{sample_z_mm:-.98},{sample_z_mm:-.91}]},
  ownLayerGeometry:{floorZ:-1},get:()=>({disabled:false}),
  viewer:{setSection:(...args)=>cuts.push(args)}
});
const modelStart=source.indexOf('function nominalLayerZ(');
vm.runInContext(source.slice(modelStart,source.indexOf('host.onMessage(',modelStart)),context);
navigate('model-2',6,2);
sync();
assert.deepEqual(cuts.at(-1),[-.91,-1]);
assert.equal(posted.at(-1).height,'Z среза 0,09 мм');
assert.equal(posted.at(-1).page,'prepare');
const whole=(revision,value)=>context.window.navigateLayers({token:'model-2',revision,action:'whole',value});
whole(7,true);
sync();
assert.deepEqual(cuts.at(-1),[null]);
assert.equal(posted.at(-1).index,2);
assert.equal(posted.at(-1).whole,true);
whole(8,false);
sync();
assert.deepEqual(cuts.at(-1),[-.91,-1]);
context.get=()=>({disabled:true});
navigate('model-2',9,1);
sync();
assert.equal(posted.at(-1).enabled,false);
assert.equal(posted.at(-1).index,2);
context.ready=false;
navigate('model-2',10,1);
sync();
assert.equal(posted.at(-1),null);

// Compensated print Z maps back to the nominal geometry and its shifted view floor.
Object.assign(context,{ready:true,get:()=>({disabled:false}),
  ownLayerGeometry:{floorZ:-1.5,sourceFloorZ:-1,nominalScale:.8}});
navigate('model-2',11,2);
sync();
assert.equal(cuts.at(-1)[0],-1.428);
assert.equal(cuts.at(-1)[1],-1.5);
assert.equal(posted.at(-1).height,'Z среза 0,09 мм');

// Returning from the mask keeps the whole-model view and updates the remembered section.
vm.runInContext(source.slice(end,source.indexOf('function forgetLayers()',end)),context);
Object.assign(context,{externalLayers:false,controls:()=>{},stopLayerPlayback:()=>{},
  document:{body:{dataset:{}}}, get:()=>({setAttribute(){}})});
context.viewer.mode=()=>{};
whole(12,true);
sync();
Object.assign(context,{showingLayers:true,workspacePage:'layersTab',layerCount:2,desiredLayer:1});
context.layerPage(false);
sync();
assert.equal(posted.at(-1).whole,true);
assert.equal(posted.at(-1).index,1);
assert.deepEqual(cuts.at(-1),[null]);
whole(13,false);
sync();
assert.deepEqual(cuts.at(-1),[-1.484,-1.5]);
whole(14,true);
sync();
Object.assign(context,{showingLayers:true,workspacePage:'layersTab',desiredLayer:2});
context.layerPage(false,{showSection:true});
sync();
assert.equal(posted.at(-1).whole,false);
assert.equal(posted.at(-1).index,2);
assert.deepEqual(cuts.at(-1),[-1.428,-1.5]);

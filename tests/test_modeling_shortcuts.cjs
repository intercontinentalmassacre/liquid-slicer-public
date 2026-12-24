const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const source=fs.readFileSync(require.resolve('../desktop/workspace.js'),'utf8');
const start=source.indexOf('function modelingShortcut(');
const end=source.indexOf("window.addEventListener('keydown',plateShortcut)",start);
assert.ok(start>=0 && end>start);
const calls=[], nodes=new Map();
function get(id){
  if(!nodes.has(id))nodes.set(id,{hidden:false,disabled:false,click:()=>calls.push(id)});
  return nodes.get(id);
}
for(const id of ['modelingExtrudeFields','modelingEdgeFeatureFields','modelingPatternFields'])get(id).hidden=true;
let profile={shape:'polygon',closed:false}, popup=false, dragging=false, canvasDrag=false, smallDrag=false;
const canvas={closest:()=>null};
const state={
  get,window:{
    sketchProfileState:()=>profile,stopSketchDrawing(){calls.push('stop');return true;},
    sketchProfileGestureActive:()=>smallDrag,
    CSS:{supports:()=>true}
  },
  document:{activeElement:canvas,querySelector:selector=>popup && selector===':popover-open'},
  workspacePage:'modelingTab',showingLayers:false,active:false,transfer:null,layoutPending:false,fieldEdits:false,
  tableTools:{dragging:()=>dragging},viewer:{gestureActive:()=>canvasDrag,token:'scene'},
  parts:[],selectedParts:new Set(),edit:command=>calls.push(command)
};
const handler=vm.runInNewContext(source.slice(start,end)+'\nplateShortcut',state);
function press(key,extra={}){
  calls.length=0;
  let prevented=false;
  handler({key,target:canvas,preventDefault(){prevented=true;},...extra});
  return [prevented,...calls];
}
assert.deepEqual(press('д',{code:'KeyL'}),[true,'sketchToolLine']);
assert.deepEqual(press('с'),[true,'sketchToolCircle']);
assert.deepEqual(press('Д'),[true,'sketchToolLine']);
assert.deepEqual(press('C',{ctrlKey:true,code:'KeyC'}),[true]);
assert.deepEqual(press('c',{altKey:true}),[false]);
assert.deepEqual(press('l',{repeat:true}),[false]);
assert.deepEqual(press('с',{isComposing:true}),[false]);
assert.deepEqual(press('c',{target:{isContentEditable:true}}),[false]);
assert.deepEqual(press('Escape',{target:{closest:()=>({tagName:'INPUT'})}}),[false]);
assert.deepEqual(press('Enter',{target:{closest:selector=>selector.startsWith('button') ? {} : null}}),[false]);
popup=true;assert.deepEqual(press('Escape'),[false]);popup=false;
dragging=true;assert.deepEqual(press('Escape'),[false]);dragging=false;
canvasDrag=true;assert.deepEqual(press('c'),[false]);canvasDrag=false;
smallDrag=true;assert.deepEqual(press('Enter'),[false]);smallDrag=false;
get('modelingToggle').disabled=true;assert.deepEqual(press('c'),[false]);get('modelingToggle').disabled=false;
get('sketchToolCircle').disabled=true;assert.deepEqual(press('c'),[false]);get('sketchToolCircle').disabled=false;
assert.deepEqual(press('Escape'),[true,'stop']);

assert.deepEqual(press('Enter'),[true,'modelingPolygonClose']);
get('modelingPolygonClose').disabled=true;
assert.deepEqual(press('Enter'),[false]);
get('modelingPolygonClose').disabled=false;
profile.closed=true;
assert.deepEqual(press('Enter'),[true,'sketchToolAdvance']);
profile.drawingCurve='circle';
assert.deepEqual(press('Enter'),[true,'modelingCircleApply']);
profile.drawingCurve='arc';
assert.deepEqual(press('Enter'),[true,'modelingPolygonAdd']);
for(const tool of ['rectangle','slot']){
  profile.drawingCurve=tool;
  assert.deepEqual(press('Enter'),[true]);
  assert.deepEqual(press('Escape'),[true,'stop']);
}
assert.deepEqual(press('Enter',{shiftKey:true}),[false]);
get('modelingSketchFields').hidden=true;
get('modelingExtrudeFields').hidden=false;
assert.deepEqual(press('Enter'),[true,'modelingApplyExtrusion']);
assert.deepEqual(press('c'),[false]);
get('modelingApplyExtrusion').disabled=true;
assert.deepEqual(press('Enter'),[false]);
get('modelingExtrudeFields').hidden=true;get('modelingEdgeFeatureFields').hidden=false;
assert.deepEqual(press('Enter'),[true,'modelingApplyEdgeFeature']);

calls.length=0;
assert.equal(state.window.modelingShortcut({key:'Enter',native:true}),true);
assert.deepEqual(calls,['modelingApplyEdgeFeature']);
state.workspacePage='prepareTab';
assert.deepEqual(press('Enter'),[false]);

state.workspacePage='modelingTab';get('modelingEdgeFeatureFields').hidden=true;
get('modelingPatternFields').hidden=false;
assert.deepEqual(press('Enter'),[true,'modelingApplyPattern']);
get('modelingApplyPattern').disabled=true;assert.deepEqual(press('Enter'),[false]);
assert.deepEqual(press('Escape'),[true,'sketchToolCancel']);

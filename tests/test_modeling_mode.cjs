const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync(require.resolve('../desktop/scene-toolbar.js'), 'utf8');
const workspace = fs.readFileSync(require.resolve('../desktop/workspace.js'), 'utf8');
const html = fs.readFileSync(require.resolve('../desktop/layout.html'), 'utf8');
const editor = html.split('<section id="modelingEditor"')[1].split('</section>')[0];
for (const id of ['primitiveX', 'primitiveKind', 'addPrimitive', 'booleanOperation', 'applyBoolean']) {
  assert.ok(editor.includes(`id="${id}"`));
  assert.equal(html.split(`id="${id}"`).length, 2);
}
assert.match(editor, /id="modelingFeatures" open/);
assert.match(html, /<nav class="workspace-modes"[^>]*>\s*<button[^>]*id="prepareTab"[^>]*>[^<]+<\/button>\s*<button[^>]*id="modelingTab"[^>]*>/);
assert.doesNotMatch(html.split('class="scene-tool-rail"')[1].split('id="faceHint"')[0], /modelingToggle/);

const controls = new Map();
const get = id => {
  if (!controls.has(id)) controls.set(id, {
    id, hidden: true, disabled: false, attributes: new Map(), classList: {
      values: new Set(),
      contains(value) {return this.values.has(value); },
      toggle(value) { if(this.values.delete(value))return false; this.values.add(value);return true; },
    },
    setAttribute(name, value) { this.attributes.set(name, value); },
    getAttribute(name) { return this.attributes.get(name); },
    matches(selector) { return selector === ':disabled' && this.disabled; },
    addEventListener() {},
    click() { if(!this.disabled)this.onclick?.(); },
    focus() { this.focused = true; },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    getClientRects() { return [{}]; },
  });
  return controls.get(id);
};

let activeTool = 'orbit', featureOpen=false;
const move = get('move');
move.dataset = {tool: 'move'};
move.hidden = false;
move.querySelector = () => ({getAttribute: () => '#moveIcon'});
move.onclick = () => {activeTool='move';move.setAttribute('aria-pressed', 'true');};
get('modelTools').querySelectorAll = () => [move];
get('modelTools').inert = true;
get('view').getBoundingClientRect = () => ({width: 1000, height: 600, bottom: 600});
const texture = get('texture');
texture.hidden = false;
texture.dataset = {tool: 'texture'};
texture.querySelector = () => ({getAttribute: () => '#textureIcon'});
get('modelTools').querySelectorAll = () => [move, texture];

const snapshots = [];
const queued = [];
const primitive = get('primitiveX');
const context = {
  window: {}, get, innerHeight: 600, viewer: {token: null, mode() {}},
  document: {querySelector: () => get('cameraTools'), body:{dataset:{}}},
  selectedParts: new Set(), parts: [], showingLayers: false, workspacePage:'prepareTab', sidebarExpanded:true,
  ready:false, externalLayers:false, layerCount:0, modelSectionZ:null,
  workspaceAllowsTool:name=>context.workspacePage==='prepareTab' || ['move','orbit'].includes(name),
  stopLayerPlayback(){}, syncLayerNavigation(){}, controls:()=>context.window.syncSceneTools(),
  tableTools:{get name(){return activeTool;},orbit(){activeTool='orbit';}},
  queueMicrotask: callback => queued.push(callback),
  post: ({cmd,state}) => {if(cmd==='scene_tools')snapshots.push(state);},
  MutationObserver: class { observe() {} },
  ResizeObserver: class { observe() {} },
  modelingObjectEditor: () => ({sync() {}}),
  modelingHistoryTip: () => ({sync() {}}),
  modelingFeatureEditor: () => ({sync(value) {featureOpen=value;}, featureTitle:()=>'Выдавливание', draftContext:()=>'Шаг 8 · Планка'}),
  modelingHoleEditor: () => ({sync() {}}),
  modelingEdgeEditor: () => ({sync() {}}),
  modelingSizeEditor: () => ({sync() {}}),
  nativeForm() {
    const targets = new Map();
    return {targets, rows(node) {
      if(node.id==='modelingOutline')return [];
      assert.equal(node.id, 'modelingFields');
      targets.set(primitive.id, primitive);
      return [{id: primitive.id, value: primitive.value}];
    }};
  },
  applyNativeField(node, action, value) { node.value = value; },
};
vm.runInNewContext(source, context);
vm.runInNewContext(workspace.slice(workspace.indexOf('function layerPage('),workspace.indexOf('function forgetLayers('))+
  workspace.slice(workspace.indexOf("get('prepareTab').onclick="),workspace.indexOf("get('pickPrinter').onclick=",workspace.indexOf("get('prepareTab').onclick="))),context);
const flush = () => {
  while (queued.length) queued.shift()();
  return snapshots.at(-1);
};
assert.equal(flush().modelAvailable, true);
assert.equal(flush().page, 'prepareTab');
assert.equal(flush().modelOpen, false);
assert.equal(flush().visible, false);

get('modelingTab').disabled = true;
context.window.setModelingOpen(true);
assert.equal(flush().page,'prepareTab');
get('modelingTab').disabled = false;
context.window.setModelingOpen(true);
const first = flush();
assert.equal(first.modelOpen, true);
assert.equal(first.page, 'modelingTab');
assert.equal(get('settingsSidebar').hidden, true);
assert.equal(first.modelFields[0].id, primitive.id);
assert.equal(get('modelingEditor').hidden, false);

get('plateSelect').value = '1';
context.window.syncSceneTools();
assert.notEqual(flush().modelToken, first.modelToken);

context.viewer.token = 'first-model';
context.parts.push({id: 'base'});
context.selectedParts.add('base');
get('modelTools').inert = false;
context.window.syncSceneTools();
const selected = flush();
assert.notEqual(selected.modelToken, first.modelToken);

context.window.modelingFieldAction({id: primitive.id, action: 'input', value: '59', token: first.modelToken, revision: 1});
assert.equal(flush().modelRevision, 1);
assert.equal(primitive.value, undefined);
context.window.modelingFieldAction({id: primitive.id, action: 'input', value: '35', token: selected.modelToken, revision: 2});
assert.equal(flush().modelFields[0].value, '35');
assert.equal(flush().modelRevision, 2);

context.window.selectSceneTool('move');
assert.equal(activeTool, 'move');
assert.equal(flush().modelOpen, true);
assert.deepEqual(Array.from(flush().tools, item=>item.name), ['move']);
get('closeModeling').click();
assert.equal(flush().page, 'modelingTab');
assert.equal(get('modelingEditor').classList.contains('collapsed'), true);
assert.equal(featureOpen,true); // A collapsed inspector must not close the active sketch.
context.layerPage(true);
assert.equal(flush().modelOpen, false);
assert.equal(flush().page, 'layersTab');
assert.equal(get('modelingEditor').hidden, true);

context.layerPage(false);
assert.equal(flush().modelOpen, false);
assert.equal(flush().page, 'prepareTab');
assert.equal(get('settingsSidebar').hidden, false);
assert.deepEqual(Array.from(flush().tools, item=>item.name), ['move','texture']);
context.window.setModelingOpen(true);
assert.equal(flush().modelOpen, true);
assert.notEqual(flush().modelToken, selected.modelToken);
assert.equal(activeTool, 'move');
assert.deepEqual([...context.selectedParts], ['base']);
context.window.setModelingOpen(false);
assert.equal(flush().modelOpen, false);
assert.equal(flush().page, 'prepareTab');

// The sketch rail replaces the transform rail and forwards actions to the shared controls.
context.window.setModelingOpen(true);flush();
get('modelingSketchFields').hidden=false;
get('modelingSketchShape').value='polygon';
context.window.sketchProfileState=()=>({shape:'polygon',drawingCurve:'arc'});
let invoked=[];
for(const id of ['modelingPolygonLine','modelingPolygonArc','modelingPolygonCircle','modelingPolygonRectangle',
  'modelingPolygonSlot','modelingContinueExtrusion','modelingCancelFeature']){
  get(id).disabled=false;get(id).onclick=()=>invoked.push(id);
}
context.window.syncSceneTools();
const sketch=flush();
assert.equal(sketch.sketchVisible,true);assert.equal(sketch.visible,false);
assert.equal(get('sketchToolbar').hidden,false);assert.equal(get('sketchToolArc').getAttribute('aria-pressed'),'true');
get('sketchToolArc').click();get('sketchToolAdvance').click();
assert.deepEqual(invoked,['modelingPolygonArc','modelingContinueExtrusion']);
get('modelingPolygonCircle').disabled=true;context.window.syncSceneTools();flush();
get('sketchToolCircle').click();assert.equal(invoked.length,2);
for(const [tool,suffix] of [['rectangle','Rectangle'],['slot','Slot']]){
  assert.ok(html.includes('href="#sketch'+suffix+'Icon"'));
  assert.ok(editor.includes('id="modelingPolygon'+suffix+'"'));
  context.window.sketchProfileState=()=>({shape:'polygon',drawingCurve:tool});
  context.window.syncSceneTools();
  const action=flush().sketchTools.find(item=>item.name===tool);
  assert.equal(action.active,true);
  assert.equal(action.icon,'liquid-sketch'+tool+'-symbolic');
  const button=get('sketchTool'+suffix), source=get('modelingPolygon'+suffix);
  assert.equal(button.getAttribute('aria-pressed'),'true');
  button.click();assert.equal(invoked.at(-1),source.id);
  source.disabled=true;context.window.syncSceneTools();flush();
  const count=invoked.length;
  button.click();assert.equal(invoked.length,count);
}
get('modelingSketchFields').hidden=true;context.window.syncSceneTools();
assert.equal(flush().sketchVisible,true);assert.equal(flush().modelStage,'idle');assert.equal(get('sketchToolbar').hidden,false);
// Switching from a legacy standalone shape must use the preserving conversion.
get('modelingSketchFields').hidden=false;
get('modelingSketchShape').value='rectangle';
get('modelingSketchShape').disabled=false;
let converted=0;
context.window.convertSketchToPolygon=()=>{converted++;get('modelingSketchShape').value='polygon';get('modelingPolygonCircle').disabled=false;return true;};
context.window.syncSceneTools();flush();
get('sketchToolCircle').click();
assert.equal(converted,1);assert.equal(invoked.at(-1),'modelingPolygonCircle');
get('modelingSketchShape').value='rectangle';
context.window.convertSketchToPolygon=()=>{converted++;get('modelingSketchShape').value='polygon';get('modelingPolygonSlot').disabled=false;return true;};
context.window.syncSceneTools();flush();
get('sketchToolSlot').click();
assert.equal(converted,2);assert.equal(invoked.at(-1),'modelingPolygonSlot');
// A rejected conversion must not execute a downstream tool.
get('modelingSketchShape').value='circle';
context.window.convertSketchToPolygon=()=>false;
context.window.syncSceneTools();flush();
const countBefore=invoked.length;get('sketchToolCircle').click();assert.equal(invoked.length,countBefore);
assert.match(editor,/<div hidden>\s*<button id="modelingPolygonLine"[\s\S]*?<button id="modelingPolygonArc"[\s\S]*?<\/div>/);
assert.match(editor,/<button id="modelingContinueExtrusion"[^>]*hidden/);
// The magnet uses the same inspector state and exposes its current step.
get('modelingSketchShape').value='polygon';get('sketchGridSize').value='0.5';get('sketchGridEnabled').checked=false;
context.window.sketchGridToggle=()=>{get('sketchGridEnabled').checked=!get('sketchGridEnabled').checked;};
context.window.syncSceneTools();flush();get('sketchToolGrid').click();
const gridState=flush().sketchTools.find(item=>item.name==='grid');
assert.equal(gridState.active,true);assert.match(gridState.hint,/0,5 мм/);

// CAD idle, extrusion and edge edit expose only commands for the current stage.
get('modelingSketchFields').hidden=true;get('modelingExtrudeFields').hidden=true;
get('modelingEdgeFeatureFields').hidden=true;get('modelingEdge').hidden=false;get('modelingEdge').open=false;
get('modelingStartSketch').disabled=false;context.window.syncSceneTools();
let rail=flush();assert.equal(rail.modelStage,'idle');
assert.deepEqual(Array.from(rail.sketchTools,x=>x.name),['newSketch','faceSketch','tangentPlane','wrap','orbit','move','rotate','scale','chamfer','fillet','pattern','circularPattern','hole']);
assert.equal(rail.sketchTools.find(x=>x.name==='hole').enabled,true);
get('modelingExtrudeFields').hidden=false;get('modelingSketchBack').disabled=false;get('modelingApplyExtrusion').disabled=false;
let applied=0;get('modelingApplyExtrusion').onclick=()=>applied++;
context.window.syncSceneTools();rail=flush();
assert.equal(rail.modelStage,'extrusion');assert.equal(rail.modelTitle,'Выдавливание');
assert.deepEqual(Array.from(rail.sketchTools,x=>x.name),['back','apply','cancel']);
get('cadToolApply').click();assert.equal(applied,1);
get('modelingExtrudeFields').hidden=true;get('modelingEdge').open=true;get('edgeOperation').value='fillet';
get('pickModelEdge').disabled=false;get('applyModelEdge').disabled=true;
context.window.syncSceneTools();rail=flush();
assert.equal(rail.modelStage,'edge');assert.equal(rail.modelTitle,'Скругление');
assert.deepEqual(Array.from(rail.sketchTools,x=>x.name),['pickEdge','apply','closeEdge']);
assert.equal(get('cadToolApply').disabled,true);
get('modelingEdge').open=false;get('modelingEdgeFeatureFields').hidden=false;
get('modelingEdgeFeatureLabel').textContent='Радиус, мм';get('modelingApplyEdgeFeature').disabled=false;
context.window.syncSceneTools();rail=flush();assert.equal(rail.modelStage,'edge');
assert.deepEqual(Array.from(rail.sketchTools,x=>x.name),['apply','cancel']);
// A paused line tool must not be presented as active.
get('modelingEdgeFeatureFields').hidden=true;get('modelingSketchFields').hidden=false;
context.window.sketchProfileState=()=>({shape:'polygon',drawingCurve:null,linePaused:true});
context.window.syncSceneTools();rail=flush();assert.equal(rail.sketchTools.find(x=>x.name==='line').active,false);
// Idle operations open their actual inspector controls without applying geometry.
get('modelingSketchFields').hidden=true;get('modelingExtrudeFields').hidden=true;
get('modelingEdgeFeatureFields').hidden=true;get('modelingEdge').hidden=false;get('modelingEdge').open=false;
let shown=0;context.window.showModelingFields=()=>shown++;
context.Event=function(type,options){this.type=type;this.options=options;};
get('edgeOperation').dispatchEvent=()=>{};
let startedEdgePick=0;
get('pickModelEdge').onclick=()=>startedEdgePick++;
context.window.syncSceneTools();flush();get('cadToolChamfer').click();
assert.equal(get('modelingEdge').open,true);assert.equal(get('edgeOperation').value,'chamfer');
assert.equal(shown,1);assert.equal(get('edgeSize').focused,true);assert.equal(startedEdgePick,1);
get('modelingEdge').open=false;
const primitiveSection={open:false};get('primitiveKind').closest=()=>primitiveSection;get('primitiveOperation').dispatchEvent=()=>{};
context.window.syncSceneTools();flush();get('cadToolHole').click();
assert.equal(primitiveSection.open,true);assert.equal(get('primitiveKind').value,'cylinder');
assert.equal(get('primitiveOperation').value,'cutter');assert.equal(get('primitiveX').focused,true);
get('modelingFeatures').open=false;get('modelingStartSketch').disabled=false;
let sketchStarted=0;get('modelingStartSketch').onclick=()=>sketchStarted++;
context.window.syncSceneTools();flush();get('cadToolSketch').click();
assert.equal(get('modelingFeatures').open,true);assert.equal(sketchStarted,1);
assert.equal(get('modelingSketchPlane').focused,true);assert.equal(shown,3);

// A pattern can use only a difference within the active history prefix.
get('modelingSketchFields').hidden=true;get('modelingExtrudeFields').hidden=true;
get('modelingEdgeFeatureFields').hidden=true;get('modelingEdge').open=false;get('modelingPatternFields').hidden=true;
context.parts[0].features=[{operation:'new',shape:'rectangle'},{operation:'difference',shape:'circle'}];
context.parts[0].featureTip=0;context.window.syncSceneTools();rail=flush();
assert.equal(rail.sketchTools.find(x=>x.name==='pattern').enabled,false);
assert.equal(rail.sketchTools.find(x=>x.name==='circularPattern').enabled,false);
context.parts[0].featureTip=1;context.window.syncSceneTools();rail=flush();
assert.equal(rail.sketchTools.find(x=>x.name==='pattern').enabled,true);
assert.equal(rail.sketchTools.find(x=>x.name==='circularPattern').enabled,true);
get('modelingStartCircularPattern').disabled=false;let circularStarted=0;get('modelingStartCircularPattern').onclick=()=>circularStarted++;
get('cadToolCircularPattern').click();assert.equal(circularStarted,1);
get('modelingStartPattern').disabled=false;let patternStarted=0;get('modelingStartPattern').onclick=()=>patternStarted++;
get('cadToolPattern').click();assert.equal(patternStarted,1);assert.equal(get('modelingPatternSource').focused,true);
get('modelingPatternFields').hidden=false;get('modelingApplyPattern').disabled=false;
let patternApplied=0;get('modelingApplyPattern').onclick=()=>patternApplied++;
context.window.syncSceneTools();rail=flush();assert.equal(rail.modelStage,'pattern');assert.equal(rail.modelTitle,'Линейный массив');
assert.deepEqual(Array.from(rail.sketchTools,x=>x.name),['apply','cancel']);
get('cadToolApply').click();assert.equal(patternApplied,1);

// Circular pattern shares the confirmation rail but reports its own title.
get('modelingPatternFields').dataset={kind:'circularPattern'};
context.window.syncSceneTools();rail=flush();
assert.equal(rail.modelStage,'pattern');assert.equal(rail.modelTitle,'Круговой массив');
assert.deepEqual(Array.from(rail.sketchTools,x=>x.name),['apply','cancel']);

// Exercise the same key handler that the WebKit workspace registers on its window.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../desktop/workspace.js'), 'utf8');
const start = source.indexOf('function plateShortcut(');
const end = source.indexOf("window.addEventListener('keydown',plateShortcut)", start);
assert.ok(start >= 0 && end > start);

const calls = [];
const state = {
  window: {}, parts: [{id: 'a'}, {id: 'b'}], selectedParts: new Set(['b']), viewer: {token: 'scene'},
  workspacePage: 'prepareTab', showingLayers: false, layoutPending: false, fieldEdits: false, active: false, transfer: null,
  tableTools: {dragging: () => false}, selectParts: ids => calls.push(ids.join(',')),
  edit: cmd => calls.push(cmd), controls() {},
};
const handle = vm.runInNewContext(source.slice(start, end) + '\nplateShortcut', state);
function press(code, extra = {}) {
  let prevented = false;
  calls.length = 0;
  handle({ctrlKey: true, code, target: {closest: () => null},
          preventDefault() { prevented = true; }, ...extra});
  return [prevented, ...calls];
}
assert.deepEqual(press('KeyA', {key: 'ф'}), [true, 'a,b']);
assert.deepEqual(press('KeyG', {key:'п'}), [true, 'group']);
assert.deepEqual(press('KeyG', {key:'П', shiftKey:true}), [true, 'ungroup']);
assert.deepEqual(press('KeyG', {target:{isContentEditable:true}}), [false]);
assert.deepEqual(press('KeyC'), [true, 'copy']);
assert.deepEqual(press('KeyZ', {shiftKey: true}), [true, 'redo_plate']);
assert.deepEqual(press('KeyV', {target: {closest: () => ({tagName: 'INPUT'})}}), [false]);
assert.deepEqual(press('KeyX', {repeat: true}), [true]);
state.showingLayers = true;
assert.deepEqual(press('Delete', {ctrlKey: false, key: 'Delete'}), [false]);
state.showingLayers = false;
state.tableTools.removeCutPin=()=>{calls.push('remove pin');return true;};
assert.deepEqual(press('Delete', {ctrlKey:false,key:'Delete'}), [true,'remove pin']);
state.tableTools.removeCutPin=()=>false;
assert.deepEqual(press('Delete', {ctrlKey:false,key:'Delete'}), [true,'remove']);
state.window.geometryDiagnostics={browsingShells:true};
state.get=id=>({click:()=>calls.push(id)});
assert.deepEqual(press('Delete', {ctrlKey:false,key:'Delete'}), [true,'removeShell']);
state.window.geometryDiagnostics=null;
state.viewer.editingContacts=true;
state.viewer.selectAllContacts=()=>calls.push('select contacts');
assert.deepEqual(press('Delete', {ctrlKey:false,key:'Delete'}), [true,'deleteContact']);
state.viewer.contactBatch=true;
assert.deepEqual(press('KeyA'), [true,'select contacts']);
assert.deepEqual(press('Delete', {ctrlKey:false,key:'Delete'}), [true,'deleteContactBatch']);
state.viewer.editingContacts=false;
state.workspacePage='modelingTab';
const removeFeature={hidden:false,disabled:false,click:()=>calls.push('remove feature')};
const sketch={hidden:true}, shape={value:'polygon'}, removeVertex={disabled:false,click:()=>calls.push('remove vertex')};
const models={modelingRemoveFeature:removeFeature,modelingSketchFields:sketch,modelingSketchShape:shape,
  modelingPolygonRemove:removeVertex};
state.get=id=>models[id] ?? {hidden:false};
assert.deepEqual(press('Delete', {ctrlKey:false,key:'Delete'}), [true,'remove feature']);
sketch.hidden=false;
assert.deepEqual(press('Delete', {ctrlKey:false,key:'Delete'}), [true,'remove vertex']);
assert.deepEqual(press('BackSpace', {ctrlKey:false,key:'Backspace'}), [true,'remove vertex']);
assert.deepEqual(press('Delete', {ctrlKey:false,key:'Delete',target:{closest:()=>({tagName:'INPUT'})}}), [false]);
removeVertex.disabled=true;
assert.deepEqual(press('Delete', {ctrlKey:false,key:'Delete'}), [true]);
sketch.hidden=true;
removeFeature.hidden=true;
assert.deepEqual(press('Delete', {ctrlKey:false,key:'Delete'}), [true]);
state.workspacePage='prepareTab';
state.parts = [];
state.selectedParts.clear();
state.viewer.token = null;
assert.deepEqual(press('KeyV'), [true, 'paste']);
assert.deepEqual(press('KeyX'), [true]);
state.layoutPending = true;
assert.deepEqual(press('KeyV'), [true]);

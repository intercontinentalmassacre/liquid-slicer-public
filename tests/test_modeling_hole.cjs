const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const nodes = new Map();
function get(id) {
  if (!nodes.has(id)) nodes.set(id, {
    value: '', hidden: false, disabled: false, open: true,
    matches: function(selector) { return selector === ':disabled' && this.disabled; },
    get valueAsNumber() { return this.value === '' ? NaN : Number(this.value); },
    replaceChildren(...options) { this.options = options; },
    setCustomValidity() {}
  });
  return nodes.get(id);
}

get('modelingHoleXSide').value = 'min';
get('modelingHoleYSide').value = 'min';
get('modelingHoleReference').value = 'bounds';
const base = {id: 'base', name: 'Основная', xy: [9, -5], bottom: 0, size: [10, 8, 3]};
const other = {id: 'other', name: 'Другая', xy: [15, 15], bottom: 0, size: [12, 14, 8]};
const cutter = {id: 'hole', name: 'Заготовка', xy: [9, -5], bottom: 2, size: [2, 2, 5], cutter: true};
const selectedParts = new Set([base.id, cutter.id]);
const calls = [];
let edgeActive, edgeCurrent = null, edgeRefs = null;
const state = {
  get, parts: [base, cutter, other], selectedParts, showingLayers: false, viewer: {token: 'scene'},
  Option: function(text, value) { this.text = text; this.value = value; },
  fieldNumber: value => value, tableTools: {preserveCamera() {}},
  createHoleEdgeReferences: () => ({
    sync(model, tool, active) { edgeActive = active && model === base && tool === cutter; },
    current: () => edgeCurrent, payload: () => edgeRefs
  }),
  edit: (command, data) => calls.push(JSON.parse(JSON.stringify({command,data})))
};
vm.createContext(state);
vm.runInContext(fs.readFileSync(require.resolve('../desktop/modeling-hole.js'), 'utf8'), state);
const editor = state.modelingHoleEditor();
const x = get('modelingHoleXOffset'), y = get('modelingHoleYOffset'), apply = get('applyModelingHole');
const model = get('modelingHoleBase'), xSide = get('modelingHoleXSide');
editor.sync(true);
assert.equal(model.disabled, true);
assert.equal(model.value, 'base');
assert.equal(x.valueAsNumber, 5);
assert.equal(y.valueAsNumber, 4);
assert.equal(apply.disabled, true);
y.value = '2'; y.oninput();
xSide.value = 'max'; xSide.oninput();
assert.equal(y.valueAsNumber, 2);
x.value = '0'; x.oninput();
apply.onclick();
assert.deepEqual(calls.pop(), {command: 'position_hole',
  data: {base: 'base', cutter: 'hole', offsets: [0, 2], sides: ['max', 'min']}});

selectedParts.delete(base.id);
editor.sync(true);
assert.equal(model.disabled, false);
assert.equal(model.value, '');
assert.equal(apply.disabled, true);
assert.deepEqual(Array.from(model.options, option => option.value), ['', 'base', 'other']);
model.value = 'base'; model.oninput();
assert.equal(x.valueAsNumber, 5);
get('modelingHoleReference').value = 'edges'; get('modelingHoleReference').oninput();
assert.equal(edgeActive, true);
assert.equal(x.disabled, true);
assert.equal(get('pickHoleEdgeX').hidden, false);
assert.equal(get('modelingHoleXBoundary').hidden, true);
edgeCurrent = [5, 4]; edgeRefs = [[1, 0], [8, 2]];
editor.sync(true);
x.value = '7'; x.oninput();
edgeRefs = [[2, 1], [4, 2]];
editor.sync(true);
assert.equal(x.valueAsNumber, 5);
y.value = '0'; y.oninput();
apply.onclick();
assert.deepEqual(calls.pop(), {command: 'position_hole',
  data: {base: 'base', cutter: 'hole', offsets: [5, 0], refs: [[2, 1], [4, 2]], token: 'scene'}});
get('modelingToggle').disabled = true;
editor.sync(true);
assert.equal(edgeActive, false);
assert.equal(apply.disabled, true);

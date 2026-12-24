const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync(require.resolve('../desktop/modeling-size.js'), 'utf8');
const fields = new Map();
const get = id => {
  if (!fields.has(id)) fields.set(id, {
    value: '', disabled: false, customValidity: '',
    get valueAsNumber() { return this.value.trim() ? Number(this.value) : NaN; },
    matches(selector) { return selector === ':disabled' && this.disabled; },
    setCustomValidity(message) { this.customValidity = message; },
    click() { if (!this.disabled) this.onclick?.(); },
  });
  return fields.get(id);
};

const edited = [], overlays = [];
let cameraPreserved = 0;
const context = {
  get, showingLayers: false, parts: [], selectedParts: new Set(),
  fieldNumber: value => Number(value.toPrecision(12)),
  viewer: {setModelDimensions: bounds => overlays.push(bounds)},
  tableTools: {preserveCamera: () => {cameraPreserved++;}},
  edit: (command, data) => edited.push([command, Array.from(data.dimensions)]),
};
const editor = vm.runInNewContext(source + '\nmodelingSizeEditor()', context);
const section = get('modelingDimensions'), link = get('modelingKeepProportions');
const apply = get('applyModelingSize');
const [x, y, z] = ['X', 'Y', 'Z'].map(axis => get('modelingSize' + axis));
const type = (input, value) => {input.value = value;input.oninput();};
const dimensions = () => [x, y, z].map(input => input.valueAsNumber);
const same = (actual, expected) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected);

section.open = true;
editor.sync(true);
assert.equal(x.disabled, true);
assert.equal(apply.disabled, true);

const exactY = 3.3333333333333335;
const rotated = {id: 'rotated', size: [10, exactY, 8], baseSize: [6, 8, 10], xy: [4, -2],
  bottom: 5, angles: [0, 0, 45], scale: [100, 100, 100]};
context.parts = [rotated];
context.selectedParts.add(rotated.id);
editor.sync(true);
same(dimensions(), [10, 3.33333333333, 8]);
same(overlays.at(-1), [[-1, -2 - exactY/2, 5], [9, -2 - exactY/2 + exactY, 13]]);

// The displayed rounded Y stays at its exact source value in the transaction.
type(x, '12.5');
editor.sync(true);
assert.equal(x.value, '12.5');
assert.deepEqual([overlays.at(-1)[0][0],overlays.at(-1)[1][0]],[-2.25,10.25]);
apply.click();
same(edited.at(-1), ['size_selection', [12.5, exactY, 8]]);
assert.equal(cameraPreserved, 1);

link.checked = true;
link.oninput();
same(dimensions(), [12.5, Number((exactY * 1.25).toPrecision(12)), 10]);
type(z, '16');
assert.equal(x.valueAsNumber, 20);
apply.click();
same(edited.at(-1), ['size_selection', [20, exactY * 2, 16]]);

for(const invalid of ['', 'not a number', '-6', '0', 'Infinity']){
  type(x, invalid);
  editor.sync(true);
  assert.equal(x.value, invalid);
  assert.equal(apply.disabled, true);
}
assert.equal(edited.length, 2);

link.checked = false;
link.oninput();
type(x, '17e');
get('modelingToggle').disabled = true;
editor.sync(true);
assert.equal(apply.disabled, true);
get('modelingToggle').disabled = false;
editor.sync(true);
assert.equal(x.value, '17e');
assert.equal(apply.disabled, true);
type(x, '17.2');
assert.equal(apply.disabled, false);

section.open = false;
editor.sync(true);
assert.equal(overlays.at(-1), null);
assert.equal(apply.disabled, true);
section.open = true;
editor.sync(true);
assert.equal(x.value, '17.2');
assert.ok(overlays.at(-1));

const other = {id: 'other', size: [4, 4, 2], xy: [12, 0], bottom: 1};
context.parts.push(other);
context.selectedParts.add(other.id);
editor.sync(true);
same(overlays.at(-1), [[-1, -2 - exactY/2, 1], [14, 2, 13]]);
same(dimensions(), [15, Number((4 + exactY/2).toPrecision(12)), 12]);
assert.equal(apply.disabled, true);
type(x, '18');
get('plateSelect').value = '2';
editor.sync(true);
assert.equal(x.value, '15');
assert.equal(apply.disabled, true);

// Undo and a replacement on the same table use the new geometry, not drafts.
type(x, '18');
rotated.size = [8, exactY, 8];
editor.sync(true);
assert.equal(x.value, '14');
assert.equal(apply.disabled, true);
context.selectedParts = new Set([other.id]);
other.size = [4, 4, 0];
editor.sync(true);
assert.equal(z.disabled, true);
type(x, '6');
apply.click();
same(edited.at(-1), ['size_selection', [6, 4, 0]]);
other.size = [4, 4, 4 * Math.cos(Math.PI / 2)];
editor.sync(true);
assert.equal(z.disabled, true);
type(y, '5');
apply.click();
same(edited.at(-1), ['size_selection', [4, 5, 0]]);

editor.sync(false);
assert.equal(overlays.at(-1), null);
assert.equal(apply.disabled, true);

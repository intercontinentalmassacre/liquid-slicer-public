const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const nodes = new Map();
function get(id) {
  if (!nodes.has(id)) {
    const attributes = new Map();
    nodes.set(id, {
      setAttribute: (name, value) => attributes.set(name, value),
      getAttribute: name => attributes.get(name)
    });
  }
  return nodes.get(id);
}

const model = {id: 'solid', printEnabled: true};
const cutter = {id: 'hole', printEnabled: false, cutter: true};
const selectedParts = new Set([cutter.id]);
const calls = [];
const state = {
  window: {}, host: {onMessage() {}}, get,
  parts: [model, cutter], selectedParts, db: true,
  edit: (command, data) => calls.push([command, data.field, data.value])
};
vm.runInNewContext(fs.readFileSync(require.resolve('../desktop/virtual-plates.js'), 'utf8'), state);
assert.equal(state.window.isLockedPlateEdit('edit_edge_feature'),true);

const exclude = get('partExclude');
state.window.syncVirtualPlates(false);
assert.equal(exclude.disabled, true);
assert.equal(get('partHide').disabled, false);
selectedParts.add(model.id);
state.window.syncVirtualPlates(false);
assert.equal(exclude.disabled, false);
assert.equal(exclude.textContent, 'Исключить из печати');
exclude.onclick();
assert.deepEqual(calls.pop(), ['part_flags', 'print_enabled', false]);
model.printEnabled = false;
state.window.syncVirtualPlates(false);
assert.equal(exclude.textContent, 'Включить в печать');
exclude.onclick();
assert.deepEqual(calls.pop(), ['part_flags', 'print_enabled', true]);

const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const read = name => fs.readFileSync(require.resolve('../desktop/' + name), 'utf8');
const html = read('layout.html');
const options = html.match(/<div class="parameter-rows" id="supportDisplayOptions" hidden>([\s\S]*?)<\/div>/)[1];
assert.match(options, /<label for="supportDisplayMode"><span>Вид опор<\/span><select id="supportDisplayMode" disabled>/);
assert.deepEqual(Array.from(options.matchAll(/<option value="(\w+)"/g), match => match[1]), ['full', 'tops', 'contacts']);

const preview = {hidden: false};
const row = {hidden: true};
const field = {
  id: 'supportDisplayMode', value: 'full', disabled: true,
  dispatchEvent(event) {
    if (event.type === 'input') settingsInput({target: this});
    if (event.type === 'change') this.onchange({currentTarget: this});
  },
};
const elements = {supportDisplayOptions: row, supportDisplayMode: field, preview,
  settings: {addEventListener(type, handler) { assert.equal(type, 'input'); settingsInput = handler; }}};
let settingsInput;
let controlsUpdates = 0;
let editorCloses = 0;
const modes = [];
const viewer = {
  hasSupportDisplayModes: false, showsSupports: false, supportDisplayMode: 'full',
  setSupportDisplayMode(value) { this.supportDisplayMode = value; modes.push(value); },
};
const context = vm.createContext({viewer, get: id => elements[id], showingLayers: false, Event,
  dirty() { assert.fail('Изменение вида не должно сбрасывать результат'); },
  summaries() { assert.fail('Вид опор не является настройкой задания'); },
  closeSupportStemEditor() { editorCloses++; },
  controls() { controlsUpdates++; context.syncSupportDisplay(false); },
});
const workspace = read('workspace.js');
vm.runInContext(workspace.slice(workspace.indexOf('function syncSupportDisplay('), workspace.indexOf('function desktopControls(')), context);
const scene = read('scene.js');
vm.runInContext(scene.slice(scene.indexOf("get('settings').addEventListener('input'"), scene.indexOf("get('savePrinter').onclick")), context);
const nativeSidebar = read('prepare-sidebar.js');
vm.runInContext(nativeSidebar.slice(nativeSidebar.indexOf('function applyNativeField('), nativeSidebar.indexOf('(() => {')), context);

context.syncSupportDisplay(false);
assert.equal(row.hidden, true);
assert.equal(field.disabled, true);

viewer.hasSupportDisplayModes = viewer.showsSupports = true;
context.syncSupportDisplay(false);
assert.equal(row.hidden, false);
assert.equal(field.disabled, false);

// HTML select emits input and change. GTK dispatches the same events through the bridge.
field.value = 'tops';
field.dispatchEvent(new Event('input'));
field.dispatchEvent(new Event('change'));
context.applyNativeField(field, 'choose', 'contacts');
context.applyNativeField(field, 'choose', 'full');
assert.deepEqual(modes, ['tops', 'contacts', 'full']);
assert.equal(controlsUpdates, 3);
assert.equal(editorCloses, 2);

context.applyNativeField(field, 'choose', 'tops');
viewer.showsSupports = false;
context.syncSupportDisplay(false);
assert.equal(row.hidden, false);
assert.equal(field.disabled, true);
viewer.showsSupports = true;
context.syncSupportDisplay(true);
assert.equal(field.disabled, true);
context.syncSupportDisplay(false);
assert.equal(field.disabled, false);
assert.equal(field.value, 'tops');

for (const state of ['draining', 'editingContacts']) {
  viewer[state] = true;
  context.syncSupportDisplay(false);
  assert.equal(field.disabled, true);
  viewer[state] = false;
}
context.showingLayers = true;
context.syncSupportDisplay(false);
assert.equal(row.hidden, true);
context.showingLayers = false;
viewer.hasSupportDisplayModes = false;
context.syncSupportDisplay(false);
assert.equal(row.hidden, true);
assert.equal(field.disabled, true);

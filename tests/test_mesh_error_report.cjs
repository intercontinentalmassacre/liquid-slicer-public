const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync(require.resolve('../desktop/geometry-diagnostics.js'), 'utf8');
const native = fs.readFileSync(require.resolve('../desktop/prepare-sidebar.js'), 'utf8');
const layout = fs.readFileSync(require.resolve('../desktop/layout.html'), 'utf8');
for (const id of ['detectMeshErrors', 'meshErrorReport', 'meshErrorStatus', 'meshErrorGrouping']) {
  assert.match(layout, new RegExp('id="'+id+'"'));
}

class Element {
  constructor(tag, id = '') {
    this.tag = tag;
    this.id = id;
    this.children = [];
    this.hidden = false;
    this.textContent = '';
  }
  replaceChildren(...children) {
    this.children = children;
    for (const child of children) child.parentElement = this;
  }
  matches(selectors) {
    return selectors.split(',').some(selector => {
      if (selector.startsWith('#meshErrorReport ')) {
        return selector.endsWith(' '+this.tag) &&
          (this.parentElement?.id === 'meshErrorReport' || this.parentElement?.matches('#meshErrorReport '+this.parentElement.tag));
      }
      return selector === this.tag || selector === '#'+this.id;
    });
  }
}

const posts = [];
const state = {
  detectErrors: new Element('button', 'detectMeshErrors'),
  errorGrouping: new Element('select', 'meshErrorGrouping'),
  errorReport: new Element('div', 'meshErrorReport'),
  errorStatus: new Element('p', 'meshErrorStatus'),
  viewer: {token: 'scene'},
  selectedParts: new Set(['a', 'b']),
  parts: [{id: 'a'}, {id: 'b'}],
  document: {createElement: tag => new Element(tag)},
  layoutPending: false,
  controls: () => {},
  post: message => posts.push(message),
};
vm.createContext(state);
const script = source.slice(source.indexOf('  let meshErrorRequest=0'), source.indexOf('  function clearWalls()'));
const receive = source.slice(source.indexOf('    if(m.parts && meshErrorContext)'), source.indexOf('    if(m.parts){'));
vm.runInContext(native.slice(native.indexOf('function nativeForm()'), native.indexOf('function applyNativeField'))
  + script + '\nfunction receive(m){'+receive+'}\nconst form=nativeForm()', state);

const labels = () => JSON.parse(vm.runInContext(
  'JSON.stringify(form.rows(errorReport).map(({type,label})=>[type,label]))', state));
state.errorGrouping.value = 'model';
state.detectErrors.onclick();
assert.deepEqual(JSON.parse(JSON.stringify(posts[0])), {
  cmd: 'detect_mesh_errors', token: 'scene', selection: ['a', 'b'], meshErrorRequest: 1,
});
const reply = {
  meshErrorRequest: 1, meshErrorScene: 'scene',
  meshErrors: [
    {name: 'Открытый', defects: [['открытые рёбра', 3]], details: [['компоненты', 1]]},
    {name: 'Повтор', defects: [['открытые рёбра', 4]], details: [['компоненты', 2]]},
  ],
};
state.receive({...reply, meshErrorScene: 'old scene'});
assert.deepEqual(labels(), []);
state.receive(reply);
assert.deepEqual(labels(), [
  ['heading', 'Открытый'], ['note', 'открытые рёбра (3)'], ['note', 'компоненты (1)'],
  ['heading', 'Повтор'], ['note', 'открытые рёбра (4)'], ['note', 'компоненты (2)'],
]);
state.errorGrouping.value = 'type';
state.errorGrouping.onchange();
assert.deepEqual(labels(), [
  ['heading', 'открытые рёбра'], ['note', 'Открытый (3)'], ['note', 'Повтор (4)'],
  ['heading', 'компоненты'], ['note', 'Открытый (1)'], ['note', 'Повтор (2)'],
]);
assert.equal(posts.length, 1);
state.selectedParts.clear();
state.syncMeshErrors(false);
state.receive(reply);
assert.equal(state.errorReport.hidden, true);
assert.deepEqual(labels(), []);

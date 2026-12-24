const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function node(){
  return {
    children: [], open: true, disabled: false, value: '', textContent: '',
    append(...children){this.children.push(...children);},
    replaceChildren(...children){this.children=children;},
    matches(selector){return selector===':disabled' && this.disabled;}
  };
}
const nodes = new Map();
const get = id => {
  if(!nodes.has(id))nodes.set(id,node());
  return nodes.get(id);
};
const parts = [], selectedParts = new Set(), calls = [];
const document = {createElement: node, createTextNode: text => ({textContent:text})};
let receive;
const state = {
  window: {}, host: {onMessage(fn){receive=fn;}}, get, document, parts, selectedParts, viewer: {token:'scene'},
  pickPart(id,extend){
    assert.equal(extend,true);
    if(!selectedParts.delete(id))selectedParts.add(id);
  },
  selectParts(ids){selectedParts.clear();ids.forEach(id=>selectedParts.add(id));},
  controls(){},
  edit(command){calls.push(command);}
};
vm.createContext(state);
vm.runInContext(fs.readFileSync(require.resolve('../desktop/modeling-objects.js'),'utf8'),state);
const editor = state.modelingObjectEditor();
get('plateSelect').value='0';
editor.sync(true);
assert.equal(get('modelingObjectEmpty').hidden,false);
assert.equal(get('modelingUndo').disabled,true);
assert.equal(get('modelingRemove').disabled,true);
receive({plateHistory:{plate:0,undo:true,redo:false}});
editor.sync(true);
assert.equal(get('modelingUndo').disabled,false);
get('modelingUndo').onclick();
assert.equal(calls.pop(),'undo_plate');

parts.push(...Array.from({length:500},(_,index)=>({id:String(index),name:'Объект '+index})));
editor.sync(true);
assert.equal(get('modelingObjectList').children.length,8);
assert.equal(get('modelingObjectNext').disabled,false);
get('modelingObjectNext').onclick();
assert.equal(get('modelingObjectPage').textContent,'2 / 63');
let input=id=>get('modelingObjectList').children.map(row=>row.children[0]).find(field=>field.id==='modelingObject-'+id);
input('9').checked=true; input('9').oninput();editor.sync(true);
input('10').checked=true; input('10').oninput();editor.sync(true);
assert.deepEqual([...selectedParts],['9','10']);
assert.equal(get('modelingObjectCount').textContent,'Выбрано 2 из 500');
get('modelingDuplicate').onclick();get('modelingRemove').onclick();
assert.deepEqual(calls.splice(0),['duplicate','remove']);

parts[499].name='После переименования';
parts[499].cutter=true;
parts[499].hidden=true;
state.selectParts(['499']);
editor.sync(true);
assert.equal(get('modelingObjectPage').textContent,'63 / 63');
assert.equal(get('modelingObjectList').children.length,4);
assert.equal(input('499').checked,true);
const row=get('modelingObjectList').children.at(-1);
assert.equal(row.children[1].textContent,'После переименования');
assert.equal(row.children[2].textContent,'Заготовка отверстия · Скрыта');

get('modelingClearSelection').onclick();editor.sync(true);
assert.equal(selectedParts.size,0);
assert.equal(get('modelingRemove').disabled,true);
get('plateSelect').value='1';
editor.sync(true);
assert.equal(get('modelingObjectPage').textContent,'1 / 63');
assert.equal(get('modelingUndo').disabled,true);
receive({plateHistory:{plate:1,undo:false,redo:true}});
editor.sync(true);
get('modelingRedo').onclick();
assert.equal(calls.pop(),'redo_plate');
get('modelingToggle').disabled=true;
editor.sync(true);
assert.equal(get('modelingRedo').disabled,true);
assert.equal(input('0').disabled,true);

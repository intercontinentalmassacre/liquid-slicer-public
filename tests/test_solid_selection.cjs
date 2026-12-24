const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../desktop/solid-tools.js'), 'utf8');
const nodes = new Map();
const get = id => {
  if (!nodes.has(id)) nodes.set(id, {
    value: '', validity: {valid:true}, disabled:false, textContent:'', open:true,
    setAttribute(){}, addEventListener(){},
    replaceChildren(...options){this.options=options; this.value=options[0]?.value || '';}
  });
  return nodes.get(id);
};
const parts = [{id:'cut',name:'Hole',cutter:true}, {id:'body',name:'Body'}, {id:'cut2',name:'Hole 2',cutter:true}];
const selectedParts = new Set(['cut','body']);
const ctx = {get,parts,selectedParts,selectedPartId:'',partSelector:{children:[]},
  Option:function(text,value){this.text=text;this.value=value;},
  active:false,transfer:null,layoutPending:false,fieldEdits:false,showingLayers:false,
  tableTools:{dragging:()=>false},viewer:{token:'token',refreshView(){}},
  window:{addEventListener(){}},edit(){},status(){}};
vm.runInNewContext(source,ctx);
ctx.window.solidTools.sync();
assert.equal(get('booleanBase').value,'body');
assert.equal(get('booleanOperation').value,'difference');
get('booleanBase').value='cut'; get('booleanOperation').value='union';
ctx.window.solidTools.sync();
assert.equal(get('booleanBase').value,'cut');
assert.equal(get('booleanOperation').value,'union');
parts[0].name='Renamed'; ctx.window.solidTools.sync();
assert.equal(get('booleanBase').value,'cut');
assert.equal(get('booleanOperation').value,'union');
selectedParts.add('cut2'); ctx.window.solidTools.sync();
assert.equal(get('booleanBase').value,'body');
assert.equal(get('booleanOperation').value,'difference');

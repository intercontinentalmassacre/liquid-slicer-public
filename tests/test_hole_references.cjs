const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const nodes = new Map(), events = {};
function get(key) {
  if (!nodes.has(key)) nodes.set(key, {
    value:'0', hidden:false, disabled:false, attributes:{}, focus(){},
    getAttribute(k){return this.attributes[k];}, setAttribute(k,v){this.attributes[k]=v;},
  });
  return nodes.get(key);
}
const base = {id:'body', first:9, xy:[0,0], bottom:2, size:[20,10,4]};
const cutter = {id:'cutter',xy:[2,4]}, window = {addEventListener(k,f){events[k]=f;}};
const viewer = {token:'a',refreshView(){},sourceEdge(p,face,edge){return edges[face] ?? null;}};
const edges = [
  {face:9,edge:1,points:[[0,0,6],[12,0,6]]},
  {face:10,edge:0,points:[[0,0,6],[0,9,6]]},
];
const context = {window,viewer,get,tableTools:{orbit(){}}};
const code = fs.readFileSync(path.join(__dirname,'../desktop/hole-edge-refs.js'),'utf8');
const refs = vm.runInNewContext(code+'\ncreateHoleEdgeReferences()',context);
const values = v => JSON.parse(JSON.stringify(v));
refs.sync(base,cutter,true);
get('pickHoleEdgeX').onclick();window.holeEdgePicker.pick(edges[0]);
get('pickHoleEdgeY').onclick();window.holeEdgePicker.pick(edges[0]);
assert.equal(refs.payload(),null);
assert.match(get('holeEdgeGuide').textContent,/параллельны/);
window.holeEdgePicker.pick(edges[1]);
assert.deepEqual(values(refs.current()),[4,2]);
assert.deepEqual(values(refs.payload()),[[0,1],[1,0]]);
viewer.token='b';cutter.xy=[7,3];refs.sync(base,cutter,true);
assert.deepEqual(values(refs.current()),[3,7]);
assert.equal(window.holeEdgePicker.marks[0].token,'b');
viewer.token='c';edges[0]={...edges[0],points:[[0,1,6],[12,1,6]]};
refs.sync(base,cutter,true);
assert.equal(refs.payload(),null);
get('pickHoleEdgeX').onclick();
events.keydown({key:'Escape',preventDefault(){},stopImmediatePropagation(){}});
assert.equal(window.holeEdgePicker.picking,false);
refs.sync(base,cutter,false);
assert.equal(window.holeEdgePicker.center,null);

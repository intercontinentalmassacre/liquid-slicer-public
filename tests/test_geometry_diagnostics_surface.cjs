const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const nodes=new Map();
function get(id){
  if(!nodes.has(id))nodes.set(id,{value:id==='facePickMode'?'click':'',hidden:false,open:false,disabled:false,
    classList:{toggle(){}},setAttribute(){},addEventListener(){},replaceChildren(){},add(){}});
  return nodes.get(id);
}
const calls=[], queries=[], part={id:1,first:10,end:18}, parts=[part,{id:2,first:18,end:20}], selectedParts=new Set([1]);
const viewer={token:'scene',refreshView(){},setSection(){},discardSupports(){},centerSupportFace(){return 11;},
  surfaceFaces(seed,p){queries.push([seed,p]);return seed<14 ? [10,11,12,13,18] : [14,15,16,17];}};
const state={get,parts,selectedParts,viewer,window:{},tableTools:{name:'orbit',orbit(){}},
  host:{onMessage(){}},edit:(cmd,args)=>calls.push({cmd,args}),Option:function(){}};
vm.createContext(state);
vm.runInContext(fs.readFileSync(require.resolve('../desktop/geometry-diagnostics.js'),'utf8'),state);
const diag=state.window.geometryDiagnostics;
get('inspectFaces').onclick();
diag.pickFace(10);
assert.equal(get('faceSelectionCount').textContent,'Выбрано граней: 4');
assert.deepEqual([...diag.brushSelection.faces],[10,11,12,13]);
assert.equal(diag.groups.some(group=>group.color==='#bd83ff'),false);
get('flipFaces').onclick();
assert.deepEqual([...calls.at(-1).args.faces],[10,11,12,13]);
get('pickCenterFace').onclick();
assert.equal(get('faceSelectionCount').textContent,'Выбрано граней: 0');
diag.pickFace(18);
assert.equal(queries.length,2);
get('facePickMode').value='triangle';get('facePickMode').onchange();
assert.equal(diag.brush,null);
diag.pickFace(14);
assert.deepEqual([...diag.groups.at(-1).faces],[14]);
get('facePickMode').value='add';get('facePickMode').onchange();
diag.brushFaces([15,18],'add');
assert.deepEqual([...diag.brushSelection.faces],[14,15]);
get('removeFaces').onclick();
assert.deepEqual([...calls.at(-1).args.faces],[14,15]);

// Large connected selections use the full raster mask rather than capped paths.
diag.clearFaces();
part.end=1515;
viewer.surfaceFaces=()=>Array.from({length:1301},(_,i)=>10+i);
get('inspectFaces').onclick();
diag.pickFace(10);
assert.equal(get('faceSelectionCount').textContent,'Выбрано граней: 1301');
assert.equal(diag.brushSelection.faces.size,1301);
assert.equal(diag.groups.some(group=>group.color==='#bd83ff'),false);
get('flipFaces').onclick();
assert.equal(calls.at(-1).args.faces.length,1301);
assert.equal(calls.at(-1).args.faces.at(-1),1310);
diag.pickFace(10);
assert.equal(diag.brushSelection,null);
assert.equal(get('faceSelectionCount').textContent,'Выбрано граней: 0');

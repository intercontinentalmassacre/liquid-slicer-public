const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const viewerSource=fs.readFileSync(require.resolve('../desktop/viewer.js'),'utf8');
const nearest=vm.runInNewContext(viewerSource+'\nnearestModelEdge');
// Two coplanar triangles have an internal diagonal (edge 2); the other edges
// have adjacent faces at right angles.
const faces=[0,1,2, 0,2,3], projected=[0,0,0,100,0,0,100,100,0,0,100,0];
const topology={normals:[0,0,1, 0,0,1, 0,1,0],twins:[6,6,3,2,6,6,0]};
assert.equal(nearest(0,50,2,projected,faces,topology),0);
assert.equal(nearest(0,50,50,projected,faces,topology),null);
assert.equal(nearest(0,90,50,projected,faces,topology),1);
assert.equal(nearest(0,35,25,projected,faces,topology),null);
const source=fs.readFileSync(require.resolve('../desktop/modeling-edge.js'),'utf8');
const nodes=new Map();
const get=id=>{
 if(!nodes.has(id)){
  const attributes=new Map();
  nodes.set(id,{value:'',valueAsNumber:1,validity:{valid:true},open:true,disabled:false,textContent:'',
    setAttribute:(name,value)=>attributes.set(name,value),getAttribute:name=>attributes.get(name),
    replaceChildren(...options){this.options=options;this.value=options[0]?.value || '';},
    addEventListener(){},matches(){return this.disabled},focus(){}});
 }
 return nodes.get(id);
};
get('edgeOperation').value='chamfer';
const selectedParts=new Set(['model']);const parts=[{id:'model',first:10,end:20}];
let calls=[],keyHandler,preview,hit={face:12,edge:1,key:'first'};
const viewer={token:'token',refreshView(){},pickModelEdge:()=>hit};
const ctx={get,parts,selectedParts,viewer,showingLayers:false,tableTools:{orbit(){},preserveCamera(){}},
 Option:function(text,value){this.text=text;this.value=value;},
 edit:(cmd,payload)=>calls.push(JSON.parse(JSON.stringify([cmd,payload]))),
 window:{addEventListener:(type,fn)=>{if(type==='keydown')keyHandler=fn},cadPreview:{
   request(owner,data){assert.equal(owner,'modeling-edge');preview=JSON.parse(JSON.stringify(data));},
   clear(owner){assert.equal(owner,'modeling-edge');preview=null;}
 }}};

const factory=vm.runInNewContext(source+'\nmodelingEdgeEditor',ctx);
const editor=factory();editor.sync(true);get('pickModelEdge').onclick();assert.equal(editor.picking,true);
editor.pick(1,1);assert.equal(editor.picking,true);assert.equal(editor.mark.face,12);
assert.equal(get('applyModelEdge').disabled,false);
hit={face:13,edge:0,key:'first'};editor.pick(1,1);assert.equal(editor.marks.length,0);
hit={face:12,edge:1,key:'first'};editor.pick(1,1);
hit={face:15,edge:2,key:'second'};editor.pick(1,1);
assert.equal(editor.marks.length,2);
assert.match(get('modelingEdgeCount').textContent,/2/);
assert.equal(preview,null);
get('pickModelEdge').onclick();
assert.equal(editor.picking,false);
const edgePreview=preview;
get('edgeSize').valueAsNumber=0;get('edgeSize').oninput();
assert.equal(preview,null);
get('edgeSize').valueAsNumber=1;get('edgeSize').oninput();
assert.deepEqual(preview,edgePreview);
get('applyModelEdge').onclick();assert.equal(calls[0][0],'finish_edge');
assert.deepEqual(edgePreview,{action:calls[0][0],...calls[0][1]});
assert.deepEqual(calls[0][1].picks,[{face:2,edge:1},{face:5,edge:2}]);
assert.equal(calls[0][1].operation,'chamfer');assert.equal(editor.picking,false);
get('pickModelEdge').onclick();keyHandler({key:'Escape',preventDefault(){},stopImmediatePropagation(){}});
assert.equal(editor.picking,false);assert.equal(editor.marks.length,2);
get('clearModelEdges').onclick();assert.equal(editor.marks.length,0);
get('pickModelEdge').onclick();editor.pick(1,1);selectedParts.clear();editor.sync(true);
assert.equal(editor.picking,false);assert.equal(editor.marks.length,0);

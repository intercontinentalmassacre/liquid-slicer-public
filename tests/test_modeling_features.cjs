const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const nodes=new Map();
function makeNode(){
  const attributes=new Map(), listeners=new Map();
  let text='';
  return {
    value:'',options:[],children:[],disabled:false,open:true,hidden:false,dataset:{},
    classList:{add(){}},
    get textContent(){return this.children.length ? this.children.map(child=>child.textContent).join('') : text;},
    set textContent(value){text=value;this.children=[];},
    get valueAsNumber(){return this.value==='' ? NaN : Number(this.value);},
    replaceChildren(...children){text='';this.options=children;this.children=children;this.value=children[0]?.value || '';},
    append(...children){this.children.push(...children);},
    setAttribute(name,value){attributes.set(name,value);},
    getAttribute(name){return attributes.get(name);},
    addEventListener(name,fn){listeners.set(name,fn);},
    dispatchEvent(name){listeners.get(name)?.();},
    matches(selector){return selector===':disabled' && this.disabled;}, focus(){}
  };
}
function get(id){
  if(!nodes.has(id))nodes.set(id,makeNode());
  return nodes.get(id);
}
const read=id=>get(id).value;
const change=(id,value)=>{const field=get(id);field.value=String(value);field.oninput();};
const click=id=>get(id).onclick();
const parts=[],selectedParts=new Set(),calls=[],previews=[],edgeRequests=[],edgeFrames=[],edgeMarks=[];
let edgeHit;
let cancelledEdgePick=0, squareViews=0, orbitCalls=0, gridStep=0;
let receive, solidPreview;
const state={
  get,parts,selectedParts,viewer:{token:null,setFeaturePreview: profile=>previews.push(profile),
    setEdgeFeaturePreview:frame=>edgeFrames.push(frame),setEdgeFeaturePreviewMarks:marks=>edgeMarks.push(marks),
    pickEdgeFeaturePreview:()=>edgeHit,edgeFeaturePickKey:pick=>pick.face+':'+pick.edge,faceSketchPlane(){squareViews++;}},
  tableTools:{orbit(){orbitCalls++;}},post: data=>edgeRequests.push(JSON.parse(JSON.stringify(data))),
  queueMicrotask,
  window:{modelingEdge:{cancel(){cancelledEdgePick++;}},sketchGridStep:()=>gridStep,
    cadPreview:{
      request(owner,data){assert.equal(owner,'modeling-feature');solidPreview=JSON.parse(JSON.stringify(data));},
      clear(owner){assert.equal(owner,'modeling-feature');solidPreview=null;}
    }},
  document:{createElement:makeNode,createElementNS:makeNode},
  host:{onMessage(fn){receive=fn;}},
  Option:function(text,value){this.text=text;this.value=value;},fieldNumber:value=>value,
  edit:(command,data)=>calls.push(JSON.parse(JSON.stringify({command,data})))
};
vm.createContext(state);
vm.runInContext(fs.readFileSync(require.resolve('../desktop/modeling-edge.js'),'utf8'),state);
vm.runInContext(fs.readFileSync(require.resolve('../desktop/sketch-curves.js'),'utf8'),state);
vm.runInContext(fs.readFileSync(require.resolve('../desktop/sketch-constraints.js'),'utf8'),state);
vm.runInContext(fs.readFileSync(require.resolve('../desktop/modeling-features.js'),'utf8'),state);
const editor=state.modelingFeatureEditor();
const layout=fs.readFileSync(require.resolve('../desktop/layout.html'),'utf8');
const planeMarkup=layout.match(/<select id="modelingSketchPlane">([\s\S]*?)<\/select>/)[1];
assert.deepEqual([...planeMarkup.matchAll(/value="([A-Z]+)"/g)].map(match=>match[1]),['XY','XZ','YZ']);

editor.sync(true);
assert.equal(get('modelingStartSketch').disabled,false);
click('modelingStartSketch');
assert.equal(read('modelingSketchPlane'),'XY');
assert.equal(get('modelingExtrudeFields').hidden,true);
assert.equal(state.window.sketchProfileState().plane,'XY');
assert.equal(state.window.sketchProfileState().shape,'polygon');
assert.equal(state.window.sketchProfileState().points.length,0);
assert.equal(state.window.sketchProfileState().selected,null);
assert.equal(previews.at(-1).feature.points.length,0);
assert.equal(previews.at(-1).stage,'sketch');
assert.equal(orbitCalls,1);
assert.equal(squareViews,1);
click('modelingSketchView');
assert.equal(squareViews,2);
const polygonAction=state.window.sketchPolygonAction;
for(const point of [[0,0],[4,4],[0,4],[4,0]])
  assert.equal(polygonAction({type:'append',point}),true);
assert.equal(polygonAction({type:'close'}),false);
assert.match(get('modelingPolygonHint').textContent,/пересекаются/);
assert.equal(get('modelingContinueExtrusion').disabled,true);
let vertexEnterPrevented=false;
get('modelingPolygonU').onkeydown({key:'Enter',preventDefault(){vertexEnterPrevented=true;},stopPropagation(){}});
assert.equal(vertexEnterPrevented,true);
click('modelingApplyExtrusion');
assert.equal(calls.length,0);
assert.equal(state.window.sketchProfileState().closed,false);
click('modelingCancelFeature');
assert.equal(state.window.sketchProfileState(),null);

click('modelingStartSketch');
change('modelingSketchShape','rectangle');
change('modelingSketchWidth','');
assert.equal(get('modelingContinueExtrusion').disabled,true);
assert.equal(state.window.sketchProfileState(),null);
change('modelingSketchShape','circle');
state.window.sketchProfileSet({center:[2,4],radius:7});
assert.equal(read('modelingSketchWidth'),'14');
assert.equal(get('modelingSketchHeightRow').hidden,true);
click('modelingContinueExtrusion');
assert.equal(get('modelingSketchFields').hidden,true);
assert.equal(get('modelingExtrudeFields').hidden,false);
assert.equal(state.window.sketchProfileState(),null);
assert.match(get('modelingExtrudeHint').textContent,/вверх/);
change('modelingExtrudeDepth',0);
assert.equal(solidPreview,null);
assert.equal(get('modelingApplyExtrusion').disabled,true);
change('modelingExtrudeDepth',-8);
assert.equal(solidPreview.feature.depth,-8);
assert.equal(solidPreview.part,null);
const newPreview=solidPreview;
click('modelingApplyExtrusion');
assert.equal(solidPreview,null);
const newExtrusion=calls.pop();
assert.deepEqual(newPreview,{action:newExtrusion.command,...newExtrusion.data});
assert.deepEqual(newExtrusion,{command:'cad_extrude',data:{index:null,part:null,token:null,feature:{
  plane:'XY',shape:'circle',width:14,height:14,u:2,v:4,offset:0,depth:-8,operation:'new'
}}});
receive({parts:[]});editor.sync(true);
assert.equal(get('modelingFeatureStart').hidden,false);

const first={plane:'XY',shape:'rectangle',width:30,height:20,u:1,v:2,offset:0,depth:10,operation:'new'};
const second={plane:'XZ',shape:'circle',width:5,height:5,u:2,v:4,offset:5,depth:-8,operation:'difference'};
parts.push({id:'model',name:'Деталь 1',features:[first,second],featureTip:0,cadOrigin:[0,0,0]});
selectedParts.add('model');
state.viewer.token='scene';
editor.sync(true);
assert.equal(get('modelingFeatureList').hidden,false);
assert.equal(get('modelingFeatureTitle').textContent,'Построение · Деталь 1');
const operation=(index)=>get('modelingFeatureHistory').children[index].children[0].children[1];
const toggle=(index)=>get('modelingFeatureHistory').children[index].children[0].children[0];
const sketch=(index)=>get('modelingFeatureHistory').children[index].children[1];
assert.equal(operation(0).getAttribute('aria-current'),'step');
assert.match(operation(1).textContent,/После конечной/);
toggle(0).onclick();
assert.equal(sketch(0).hidden,true);
toggle(0).onclick();
assert.equal(sketch(0).hidden,false);
get('modelingFeatures').open=false;
editor.sync(true);
sketch(0).onclick();
assert.equal(get('modelingFeatures').open,true);
assert.equal(read('modelingSketchPlane'),'XY');
assert.equal(read('modelingSketchWidth'),'30');
assert.equal(sketch(0).getAttribute('aria-pressed'),'true');
assert.equal(previews.at(-1).stage,'sketch');
assert.equal(previews.at(-1).part.id,'model');
operation(0).onclick();
assert.equal(operation(0).getAttribute('aria-pressed'),'true');
assert.equal(previews.at(-1).stage,'extrude');
assert.equal(read('modelingExtrudeOperation'),'new');
assert.equal(get('modelingExtrudeOperation').disabled,true);
assert.equal(get('modelingRemoveFeature').hidden,true);
assert.match(get('modelingExtrudeHint').textContent,/локальны/);
change('modelingExtrudeDepth',12);
selectedParts.clear();editor.sync(true);
assert.equal(get('modelingApplyExtrusion').disabled,true);
selectedParts.add('model');editor.sync(true);
assert.equal(read('modelingExtrudeDepth'),'12');
parts[0].features=[{...first,width:99},second];editor.sync(true);
assert.equal(get('modelingApplyExtrusion').disabled,true);
assert.match(get('modelingExtrudeHint').textContent,/История детали изменилась/);
click('modelingApplyExtrusion');
assert.equal(calls.length,0);
parts[0].features=[first,second];editor.sync(true);
assert.equal(read('modelingExtrudeDepth'),'12');
click('modelingApplyExtrusion');
assert.deepEqual(calls.pop(),{command:'cad_extrude',data:{index:0,part:'model',token:'scene',feature:{...first,depth:12}}});
receive({plateIdle:true});editor.sync(true);
assert.equal(get('modelingExtrudeFields').hidden,false);
click('modelingCancelFeature');
assert.equal(calls.length,0);
assert.deepEqual([...selectedParts],['model']);

operation(1).onclick();
assert.equal(read('modelingSketchPlane'),'XZ');
assert.equal(read('modelingSketchWidth'),'5');
change('modelingExtrudeOperation','union');
assert.equal(solidPreview.feature.operation,'union');
editor.sync(false);assert.equal(solidPreview,null);
editor.sync(true);assert.equal(solidPreview.feature.operation,'union');
click('modelingApplyExtrusion');
assert.deepEqual(calls.pop(),{command:'cad_extrude',data:{index:1,part:'model',token:'scene',feature:{...second,operation:'union'}}});
receive({parts});editor.sync(true);
click('modelingStartSketch');
change('modelingSketchShape','rectangle');
change('modelingSketchPlane','YZ');click('modelingContinueExtrusion');
change('modelingExtrudeOperation','intersection');
assert.match(get('modelingExtrudeHint').textContent,/после конечной/);
click('modelingApplyExtrusion');
const append=calls.pop();
assert.equal(append.data.index,null);
assert.equal(append.data.part,'model');
assert.equal(append.data.feature.plane,'YZ');
assert.equal(append.data.feature.operation,'intersection');

receive({parts});editor.sync(true);
operation(1).onclick();
assert.equal(get('modelingRemoveFeature').hidden,false);
assert.equal(get('modelingRemoveFeature').disabled,false);
parts[0].featureTip=1;editor.sync(true);
assert.equal(get('modelingRemoveFeature').disabled,true);
click('modelingRemoveFeature');
assert.equal(calls.length,0);
parts[0].featureTip=0;editor.sync(true);
click('modelingRemoveFeature');
assert.deepEqual(calls.pop(),{command:'remove_feature',data:{part:'model',index:1,token:'scene'}});
assert.equal(get('modelingRemoveFeature').disabled,true);
receive({done:true,job:'remove_feature'});editor.sync(true);
assert.equal(get('modelingExtrudeFields').hidden,false);
assert.equal(get('modelingRemoveFeature').disabled,false);
click('modelingRemoveFeature');
assert.equal(calls.pop().command,'remove_feature');
parts[0].features=[first];
receive({parts});editor.sync(true);
assert.equal(get('modelingFeatureHistory').children.length,1);
assert.equal(get('modelingRemoveFeature').hidden,true);

const mesh={operation:'mesh'};
const chamfer={operation:'chamfer',size:1.5};
const fillet={operation:'fillet',size:2};
parts[0].features=[mesh,chamfer,fillet];
parts[0].featureTip=2;
editor.sync(true);
const tree=get('modelingFeatureHistory');
const meshRow=tree.children[0].children[0];
assert.equal(meshRow.id,'modelingEditFeature-0');
assert.match(meshRow.textContent,/Исходная сетка/);
assert.equal(typeof meshRow.onclick,'undefined');
assert.equal(tree.children[0].children.length,1);
const edgeButton=index=>tree.children[index].children[0];
assert.match(edgeButton(1).textContent,/Фаска/);
assert.match(edgeButton(2).textContent,/Скругление/);
assert.equal(tree.children[1].children.length,1);
assert.equal(tree.children[2].children.length,1);

edgeButton(1).onclick();
assert.equal(get('modelingEdgeFeatureFields').hidden,false);
assert.equal(get('modelingEdge').hidden,true);
assert.equal(cancelledEdgePick,1);
assert.equal(get('modelingCancelFeature').textContent,'Закрыть');
assert.equal(get('modelingSketchFields').hidden,true);
assert.equal(get('modelingExtrudeFields').hidden,true);
assert.equal(get('modelingEdgeFeatureLabel').textContent,'Ширина, мм');
assert.equal(read('modelingEdgeFeatureSize'),'1.5');
assert.equal(get('modelingApplyEdgeFeature').disabled,true);
assert.equal(edgeButton(1).getAttribute('aria-pressed'),'true');
assert.equal(previews.at(-1),null);
change('modelingEdgeFeatureSize',0);
assert.equal(get('modelingApplyEdgeFeature').disabled,true);
change('modelingEdgeFeatureSize',1.25);
assert.equal(get('modelingCancelFeature').textContent,'Отменить правку');
get('modelingToggle').disabled=true;editor.sync(true);
click('modelingApplyEdgeFeature');
assert.equal(calls.length,0);
get('modelingToggle').disabled=false;
parts[0].features=[mesh,{...chamfer,size:1},fillet];editor.sync(true);
assert.match(get('modelingEdgeFeatureHint').textContent,/История детали изменилась/);
click('modelingApplyEdgeFeature');
click('modelingRemoveFeature');
assert.equal(calls.length,0);
parts[0].features=[mesh,chamfer,fillet];editor.sync(true);
assert.equal(read('modelingEdgeFeatureSize'),'1.25');
click('modelingApplyEdgeFeature');
assert.deepEqual(calls.pop(),{command:'edit_edge_feature',data:{part:'model',index:1,size:1.25,token:'scene'}});
receive({done:true,job:'edit_edge_feature'});editor.sync(true);
assert.equal(get('modelingEdgeFeatureFields').hidden,false);
click('modelingCancelFeature');
assert.equal(get('modelingEdgeFeatureFields').hidden,true);
assert.equal(get('modelingEdge').hidden,false);
assert.equal(calls.length,0);

edgeButton(2).onclick();
assert.equal(get('modelingEdgeFeatureLabel').textContent,'Радиус, мм');
assert.equal(read('modelingEdgeFeatureSize'),'2');
change('modelingEdgeFeatureSize',3);
click('modelingApplyEdgeFeature');
assert.deepEqual(calls.pop(),{command:'edit_edge_feature',data:{part:'model',index:2,size:3,token:'scene'}});
parts[0].features=[mesh,chamfer,{...fillet,size:3}];
receive({parts});editor.sync(true);
assert.equal(get('modelingEdgeFeatureFields').hidden,true);
assert.equal(get('modelingEdge').hidden,false);
edgeButton(2).onclick();
assert.equal(read('modelingEdgeFeatureSize'),'3');
click('modelingRemoveFeature');
assert.deepEqual(calls.pop(),{command:'remove_feature',data:{part:'model',index:2,token:'scene'}});

receive({done:true,job:'remove_feature'});editor.sync(true);
click('modelingCancelFeature');
parts[0].features=[mesh,{...chamfer,edges:[{},{}]},fillet];editor.sync(true);
edgeButton(1).onclick();
assert.match(edgeButton(1).textContent,/2 ребра/);
click('pickEdgeFeatureSet');
const firstRequest=edgeRequests.pop();
assert.equal(firstRequest.cmd,'edge_feature_input');
assert.equal(firstRequest.token,'scene');
assert.equal(firstRequest.index,1);
click('pickEdgeFeatureSet');
assert.equal(edgeRequests.pop().cmd,'release_edge_input');
receive({edgeFeatureInput:{...firstRequest,picks:[{face:5,edge:0}]}});
assert.equal(edgeFrames.length,0);
assert.equal(edgeRequests.pop().cmd,'release_edge_input');
click('pickEdgeFeatureSet');
const request=edgeRequests.pop();
receive({edgeFeatureInput:{...request,picks:[{face:5,edge:0},{face:7,edge:2}]}});
assert.equal(edgeFrames.length,1);
assert.equal(state.window.modelingEdgeFeaturePick.picking,true);
assert.equal(solidPreview,null);
edgeHit={face:8,edge:1};state.window.modelingEdgeFeaturePick.pick(1,1);
assert.equal(edgeMarks.at(-1).length,3);
edgeHit={face:7,edge:2};state.window.modelingEdgeFeaturePick.pick(1,1);
assert.equal(edgeMarks.at(-1).length,2);
click('pickEdgeFeatureSet');
assert.equal(edgeFrames.at(-1),null);
assert.equal(state.window.modelingEdgeFeaturePick.picking,false);
assert.equal(get('modelingCancelFeature').textContent,'Отменить правку');
const editedEdgePreview=solidPreview;
click('modelingApplyEdgeFeature');
assert.equal(solidPreview,null);
const editedEdge=calls.pop();
assert.deepEqual(editedEdge,{command:'edit_edge_feature',data:{part:'model',index:1,size:1.5,token:'scene',
  picks:[{face:5,edge:0},{face:8,edge:1}],inputRequest:request.request}});
assert.deepEqual(editedEdgePreview,{action:editedEdge.command,...editedEdge.data});
receive({parts});editor.sync(true);
assert.equal(edgeRequests.pop().cmd,'release_edge_input');

edgeButton(1).onclick();click('pickEdgeFeatureSet');
const staleRequest=edgeRequests.pop();
receive({edgeFeatureInput:{...staleRequest,picks:[{face:5,edge:0}],missing:1}});
assert.match(get('modelingEdgeFeatureHint').textContent,/Не найдено исходных рёбер: 1/);
edgeHit={face:8,edge:1};state.window.modelingEdgeFeaturePick.pick(1,1);
state.viewer.token='new-scene';editor.sync(true);
assert.equal(edgeRequests.pop().cmd,'release_edge_input');
assert.equal(edgeFrames.at(-1),null);
change('modelingEdgeFeatureSize',2);
assert.equal(get('modelingApplyEdgeFeature').disabled,true);
editor.sync(false);
assert.equal(state.window.modelingEdgeFeaturePick.picking,false);

editor.sync(true);
click('modelingCancelFeature');
edgeButton(1).onclick();click('pickEdgeFeatureSet');
const unchangedRequest=edgeRequests.pop();
receive({edgeFeatureInput:{...unchangedRequest,picks:[{face:5,edge:0},{face:7,edge:2}]}});
change('modelingEdgeFeatureSize',2);
click('modelingApplyEdgeFeature');
assert.deepEqual(calls.pop(),{command:'edit_edge_feature',data:{part:'model',index:1,size:2,token:'new-scene'}});

receive({parts});editor.sync(true);
click('modelingStartSketch');
change('modelingSketchPlane','XZ');
change('modelingSketchOffset',3);
assert.equal(state.window.setFeatureCenter(-2,-1),true);
change('modelingPolygonU',8);change('modelingPolygonV',-1);click('modelingPolygonAdd');
assert.equal(polygonAction({type:'append',point:[8,5]}),true);
assert.equal(polygonAction({type:'append',point:[3,2]}),true);
assert.equal(polygonAction({type:'append',point:[-2,5]}),true);
assert.equal(polygonAction({type:'append',point:[-2,-1]}),false);
assert.equal(get('modelingContinueExtrusion').disabled,true);
click('modelingPolygonClose');
assert.equal(state.window.sketchProfileState().closed,true);
assert.equal(get('modelingContinueExtrusion').disabled,false);
assert.equal(get('modelingPolygonAdd').disabled,true);
change('modelingPolygonVertex','3');
assert.equal(read('modelingPolygonU'),'3');
change('modelingPolygonU',2);click('modelingPolygonMove');
assert.equal(state.window.sketchProfileState().points[3][0],2);
assert.equal(polygonAction({type:'move',index:0,point:[0,-1]}),true);
assert.equal(state.window.sketchProfileState().selected,0);
click('modelingContinueExtrusion');
assert.equal(previews.at(-1).feature.closed,true);
click('modelingSketchBack');
assert.equal(state.window.sketchProfileState().selected,0);
click('modelingContinueExtrusion');
click('modelingApplyExtrusion');
const polygonCreation=calls.pop();
assert.equal(polygonCreation.command,'cad_extrude');
assert.deepEqual(polygonCreation.data.feature,{
  shape:'polygon',plane:'XZ',offset:3,depth:10,operation:'new',
  points:[[0,-1],[8,-1],[8,5],[2,2],[-2,5]]
});
parts[0].features=[polygonCreation.data.feature];
parts[0].featureTip=0;
receive({parts});editor.sync(true);
assert.match(sketch(0).textContent,/Ломаная/);
sketch(0).onclick();
assert.equal(state.window.sketchProfileState().closed,true);
assert.equal(state.window.sketchProfileState().points.length,5);
change('modelingPolygonVertex','3');click('modelingPolygonRemove');
assert.equal(state.window.sketchProfileState().points.length,4);
assert.equal(state.window.sketchProfileState().closed,true);
click('modelingPolygonClose');
assert.equal(state.window.sketchProfileState().closed,false);
assert.equal(get('modelingContinueExtrusion').disabled,true);
click('modelingCancelFeature');
assert.equal(parts[0].features[0].points.length,5);

// Both preview contracts point at the active contour while retaining all draft rings.
click('modelingStartSketch');
const outer=[[0,0],[12,0],[12,12],[0,12]];
for(const point of outer)assert.equal(polygonAction({type:'append',point}),true);
click('modelingPolygonClose');
click('modelingPolygonNewContour');
assert.equal(state.window.sketchProfileState().activeContour,1);
assert.deepEqual(Array.from(state.window.sketchProfileState().closedContours),[true,false]);
assert.equal(state.window.sketchProfileState().points.length,0);
assert.equal(previews.at(-1).feature.activeContour,1);
assert.equal(previews.at(-1).feature.contours.length,2);
assert.equal(get('modelingContinueExtrusion').disabled,true);

// A boundary touch blocks closing, then a canvas move can correct it.
for(const point of [[0,3],[6,3],[6,6],[3,6]])polygonAction({type:'append',point});
assert.equal(polygonAction({type:'close',contour:1}),false);
assert.match(get('modelingPolygonHint').textContent,/пересекаются или касаются/);
assert.equal(polygonAction({type:'move',contour:1,index:0,point:[3,3]}),true);
assert.equal(polygonAction({type:'close',contour:1}),true);
assert.equal(get('modelingContinueExtrusion').disabled,false);

// Selection can cross contour boundaries without mutating either ring.
assert.equal(polygonAction({type:'select',contour:0,index:2}),true);
assert.equal(state.window.sketchProfileState().activeContour,0);
assert.equal(state.window.sketchProfileState().selected,2);
assert.equal(read('modelingPolygonU'),'12');
assert.equal(polygonAction({type:'move',contour:1,index:0,point:[2,3]}),true);
assert.equal(state.window.sketchProfileState().activeContour,1);
assert.equal(read('modelingPolygonU'),'2');
assert.equal(polygonAction({type:'move',contour:1,index:0,point:[-2,3]}),true);
assert.equal(get('modelingContinueExtrusion').disabled,true);
assert.match(get('modelingPolygonHint').textContent,/пересекаются или касаются/);
assert.equal(polygonAction({type:'move',contour:1,index:0,point:[3,3]}),true);

// A disjoint closed contour is valid. An unfinished contour blocks application.
click('modelingPolygonNewContour');
for(const point of [[18,2],[20,2],[20,4]])polygonAction({type:'append',point});
change('modelingPolygonContour','0');
assert.equal(state.window.sketchProfileState().closed,true);
assert.equal(get('modelingContinueExtrusion').disabled,true);
assert.equal(polygonAction({type:'close',contour:2}),true);
click('modelingContinueExtrusion');
click('modelingApplyExtrusion');
const multi=calls.pop().data.feature;
assert.deepEqual(multi,{plane:'XY',shape:'polygon',offset:0,depth:10,operation:'new',
  contours:[outer,[[3,3],[6,3],[6,6],[3,6]],[[18,2],[20,2],[20,4]]]});

parts[0].features=[multi];
receive({parts});editor.sync(true);
assert.match(sketch(0).textContent,/3 конт/);
sketch(0).onclick();
assert.deepEqual(Array.from(state.window.sketchProfileState().closedContours),[true,true,true]);
change('modelingPolygonContour','2');click('modelingPolygonRemoveContour');
assert.equal(state.window.sketchProfileState().contours.length,2);
change('modelingPolygonContour','1');click('modelingPolygonRemoveContour');
assert.equal(state.window.sketchProfileState().contours.length,1);
click('modelingContinueExtrusion');
click('modelingApplyExtrusion');
assert.deepEqual(calls.pop().data.feature,{plane:'XY',shape:'polygon',offset:0,depth:10,operation:'new',points:outer});
receive({parts});editor.sync(true);

// Limits are enforced even when actions originate on the canvas.
click('modelingStartSketch');
for(let ring=0;ring<32;ring++){
  assert.equal(polygonAction({type:'append',point:[ring,0]}),true);
  assert.equal(polygonAction({type:'newContour'}),ring!==31);
}
assert.equal(state.window.sketchProfileState().contours.length,32);
assert.equal(get('modelingPolygonNewContour').disabled,true);
click('modelingCancelFeature');
click('modelingStartSketch');
for(let ring=0;ring<4;ring++){
  for(let vertex=0;vertex<256;vertex++)
    assert.equal(polygonAction({type:'append',point:[vertex,ring]}),true);
  assert.equal(polygonAction({type:'append',point:[256,ring]}),false);
  if(ring<3)assert.equal(polygonAction({type:'newContour'}),true);
}
assert.equal(state.window.sketchProfileState().contours.reduce((n,points)=>n+points.length,0),1024);
assert.equal(polygonAction({type:'newContour'}),false);
assert.equal(get('modelingContinueExtrusion').disabled,true);
click('modelingCancelFeature');

// The curved profile can close a path of two vertices and retain exact definitions.
click('modelingStartSketch');
assert.equal(polygonAction({type:'append',point:[0,0]}),true);
assert.equal(polygonAction({type:'append',point:[4,0]}),true);
click('modelingPolygonArc');
assert.equal(state.window.sketchProfileState().drawingCurve,'arc');
assert.match(get('modelingPolygonHint').textContent,/промежуточную/);
assert.equal(polygonAction({type:'append',point:[2,2]}),true);
assert.deepEqual(Array.from(state.window.sketchProfileState().pendingPoint),[2,2]);
assert.equal(polygonAction({type:'append',point:[0,0]}),true);
let curved=state.window.sketchProfileState();
assert.equal(curved.closed,true);
assert.equal(curved.drawingCurve,null);
assert.equal(curved.handles[0].length,2);
assert.ok(curved.contours[0].length>2);
assert.ok(curved.curves[0].bulges[1]>.99);
assert.equal(get('modelingContinueExtrusion').disabled,false);

// Clicking a center and radius point places a separate closed circle.
click('modelingPolygonCircle');
assert.equal(state.window.sketchProfileState().drawingCurve,'circle');
assert.equal(polygonAction({type:'append',point:[2,0.6]}),true);
assert.deepEqual(Array.from(state.window.sketchProfileState().pendingPoint),[2,0.6]);
assert.equal(polygonAction({type:'append',point:[2.25,0.6]}),true);
curved=state.window.sketchProfileState();
assert.equal(curved.activeContour,1);
assert.deepEqual(Array.from(curved.closedContours),[true,true]);
assert.equal(curved.handles[1].length,2);
assert.equal(curved.curves[1].radius,0.25);
assert.equal(read('modelingCircleRadius'),'0.25');

// Precise numeric editing changes the circle without changing its center.
change('modelingCircleRadius',0.3);
click('modelingCircleApply');
assert.equal(state.window.sketchProfileState().curves[1].radius,0.3);
assert.equal(polygonAction({type:'move',contour:1,index:0,point:[2.2,0.6]}),true);
assert.equal(state.window.sketchProfileState().curves[1].center[0],2.2);

click('modelingPolygonCircle');
change('modelingCircleU',8);change('modelingCircleV',0);change('modelingCircleRadius',1);
click('modelingCircleApply');
assert.equal(state.window.sketchProfileState().curves.length,3);
assert.equal(state.window.sketchProfileState().curves[2].radius,1);
click('modelingPolygonCircle');
assert.equal(state.window.sketchProfileState().drawingCurve,'circle');
click('modelingPolygonCancelCurve');
assert.equal(state.window.sketchProfileState().drawingCurve,null);
assert.equal(state.window.sketchProfileState().curves.length,3);
click('modelingContinueExtrusion');
click('modelingApplyExtrusion');
const curvedFeature=calls.pop().data.feature;
assert.equal(curvedFeature.points,undefined);
assert.equal(curvedFeature.contours,undefined);
assert.deepEqual(curvedFeature.curves.map(ring=>ring.kind),['path','circle','circle']);

parts[0].features=[curvedFeature];
receive({parts});editor.sync(true);
assert.match(sketch(0).textContent,/окр\.: 2 · дуг: 1/);
sketch(0).onclick();
assert.equal(get('modelingPolygonArcFields').hidden,false);
assert.ok(Math.abs(Number(read('modelingPolygonArcSweep'))-180)<1e-8);
change('modelingPolygonArcSweep',135);
click('modelingPolygonApplyArc');
assert.ok(Math.abs(state.window.sketchProfileState().curves[0].bulges[1]-Math.tan(135*Math.PI/720))<1e-8);
click('modelingPolygonLine');
assert.equal(state.window.sketchProfileState().activeContour,3);
assert.equal(state.window.sketchProfileState().closed,false);
assert.equal(get('modelingContinueExtrusion').disabled,true);
click('modelingPolygonRemoveContour');
assert.equal(get('modelingContinueExtrusion').disabled,false);
click('modelingCancelFeature');

// The lower sketch tools can preserve standalone profiles in a mixed sketch.
parts[0].features=[{plane:'YZ',shape:'rectangle',width:10,height:6,u:5,v:3,offset:2,depth:8,operation:'new'}];
editor.sync(true);sketch(0).onclick();
assert.equal(state.window.convertSketchToPolygon(),true);
assert.equal(parts[0].features[0].shape,'rectangle');
let converted=state.window.sketchProfileState();
assert.equal(converted.plane,'YZ');
assert.equal(converted.offset,2);
assert.deepEqual(JSON.parse(JSON.stringify(converted.curves[0].points)),[[0,0],[10,0],[10,6],[0,6]]);
click('modelingPolygonCircle');
change('modelingCircleU',3.2);change('modelingCircleV',2.4);change('modelingCircleRadius',1.25);
gridStep=5;get('sketchGridSize').dispatchEvent('change');
assert.equal(state.window.sketchProfileState().gridStep,5);
assert.equal(previews.at(-1).feature.gridStep,5);
click('modelingCircleApply');
assert.deepEqual(JSON.parse(JSON.stringify(state.window.sketchProfileState().curves[1].center)),[3.2,2.4]);
assert.equal(state.window.sketchProfileState().curves[1].radius,1.25);
click('modelingContinueExtrusion');click('modelingApplyExtrusion');
const mixed=calls.pop().data.feature;
assert.equal(mixed.curves.length,2);
assert.equal(mixed.gridStep,undefined);
receive({parts});editor.sync(true);

parts[0].features=[{plane:'XZ',shape:'circle',width:10,height:10,u:5,v:3,offset:2,depth:8,operation:'new'}];
editor.sync(true);sketch(0).onclick();
assert.equal(state.window.convertSketchToPolygon(),true);
converted=state.window.sketchProfileState();
assert.equal(converted.plane,'XZ');
assert.equal(converted.offset,2);
assert.deepEqual(JSON.parse(JSON.stringify(converted.curves)),[{kind:'circle',center:[5,3],radius:5}]);
click('modelingPolygonArc');
assert.equal(state.window.sketchProfileState().activeContour,1);
assert.match(get('modelingPolygonHint').textContent,/Укажите начало дуги/);
assert.equal(polygonAction({type:'append',point:[12,0]}),true);
assert.match(get('modelingPolygonHint').textContent,/промежуточную/);
click('modelingPolygonCancelCurve');
assert.equal(state.window.sketchProfileState().curves.length,1);
click('modelingPolygonArc');
assert.equal(polygonAction({type:'append',point:[12,0]}),true);
assert.equal(polygonAction({type:'append',point:[14,2]}),true);
assert.equal(polygonAction({type:'append',point:[16,0]}),true);
converted=state.window.sketchProfileState();
assert.equal(converted.drawingCurve,null);
assert.equal(converted.closed,false);
assert.equal(converted.curves[1].points.length,2);
assert.ok(Math.abs(converted.curves[1].bulges[0])>.99);
click('modelingPolygonClose');
assert.equal(state.window.sketchProfileState().closed,true);
click('modelingCancelFeature');

// Keep constraints exact in preview and history, and reject incompatible drags.
const plain=profile=>JSON.parse(JSON.stringify(profile));
function constrain(kind,value){
  change('modelingConstraintList','');
  change('modelingConstraintKind',kind);
  if(Array.isArray(value)){
    change('modelingConstraintU',value[0]);change('modelingConstraintV',value[1]);
  }else if(Number.isFinite(value))change('modelingConstraintValue',value);
  assert.equal(get('modelingConstraintApply').disabled,false);
  click('modelingConstraintApply');
}
click('modelingStartSketch');
for(const point of [[0,0],[8,0],[8,6],[0,6]])polygonAction({type:'append',point});
click('modelingPolygonClose');
polygonAction({type:'select',index:0});
assert.match(get('modelingConstraintTarget').textContent,/сторона 1 → 2/);
constrain('horizontal');
constrain('distanceU',8);
constrain('fixed',[0,0]);
let constrained=plain(state.window.sketchProfileState());
assert.equal(constrained.constraints.length,3);
assert.deepEqual(plain(previews.at(-1).feature.constraints),constrained.constraints);
change('modelingSketchShape','rectangle');
assert.equal(previews.at(-1).feature.constraints,undefined);
change('modelingSketchShape','polygon');
assert.deepEqual(plain(state.window.sketchProfileState().constraints),constrained.constraints);
assert.equal(polygonAction({type:'move',index:1,point:[10,3]}),false);
assert.deepEqual(plain(state.window.sketchProfileState()).handles[0],constrained.handles[0]);
assert.match(get('modelingConstraintHint').textContent,/из-за ограничений/);
change('modelingConstraintList','1');
change('modelingConstraintValue',9);
click('modelingConstraintApply');
constrained=plain(state.window.sketchProfileState());
assert.deepEqual(constrained.handles[0][1],[9,0]);
assert.deepEqual(constrained.constraints[1],{kind:'distanceU',contour:0,vertex:0,value:9});
change('modelingConstraintValue',-1);
click('modelingConstraintApply');
assert.deepEqual(plain(state.window.sketchProfileState()).handles[0][1],[9,0]);
assert.ok(get('modelingConstraintHint').textContent);
click('modelingContinueExtrusion');click('modelingApplyExtrusion');
const constrainedFeature=calls.pop().data.feature;
assert.ok(constrainedFeature.points && !constrainedFeature.curves);
assert.deepEqual(constrainedFeature.constraints,constrained.constraints);
parts[0].features=[constrainedFeature];
receive({parts});editor.sync(true);
sketch(0).onclick();
assert.equal(state.window.sketchProfileState().constraints.length,3);
change('modelingConstraintList','1');click('modelingConstraintRemove');
assert.deepEqual(plain(state.window.sketchProfileState().constraints).map(c=>c.kind),['horizontal','fixed']);
polygonAction({type:'select',index:3});constrain('fixed',[0,6]);
polygonAction({type:'select',index:1});click('modelingPolygonRemove');
assert.deepEqual(plain(state.window.sketchProfileState().constraints),[
  {kind:'fixed',contour:0,vertex:0,value:[0,0]},
  {kind:'fixed',contour:0,vertex:2,value:[0,6]}
]);
click('modelingPolygonCircle');
change('modelingCircleU',15);change('modelingCircleV',4);change('modelingCircleRadius',2);
click('modelingCircleApply');
polygonAction({type:'select',contour:1,index:0});constrain('fixed',[15,4]);
assert.equal(polygonAction({type:'move',contour:1,index:0,point:[16,4]}),false);
assert.match(get('modelingConstraintHint').textContent,/из-за ограничений/);
polygonAction({type:'select',contour:0,index:null});click('modelingPolygonRemoveContour');
assert.deepEqual(plain(state.window.sketchProfileState().constraints),[{kind:'fixed',contour:0,vertex:0,value:[15,4]}]);
click('modelingCancelFeature');

click('modelingStartSketch');
for(const point of [[0,0],[4,0],[4,3],[0,3]])polygonAction({type:'append',point});
polygonAction({type:'select',index:3});
change('modelingConstraintKind','distanceV');
assert.equal(get('modelingConstraintApply').disabled,true);
assert.match(get('modelingConstraintHint').textContent,/существующей прямой стороны/);
click('modelingPolygonClose');
constrain('distanceV',-3);
assert.deepEqual(plain(state.window.sketchProfileState().constraints),[{kind:'distanceV',contour:0,vertex:3,value:-3}]);
click('modelingPolygonClose');
assert.equal(state.window.sketchProfileState().constraints.length,0);
click('modelingCancelFeature');

// Escape pauses a line without touching committed points; selecting the tool resumes input.
click('modelingStartSketch');
assert.equal(polygonAction({type:'append',point:[0,0]}),true);
assert.equal(polygonAction({type:'append',point:[5,0]}),true);
const beforePause=plain(state.window.sketchProfileState().handles);
assert.equal(state.window.stopSketchDrawing(),true);
assert.equal(state.window.sketchProfileState().linePaused,true);
assert.deepEqual(plain(state.window.sketchProfileState().handles),beforePause);
assert.equal(polygonAction({type:'append',point:[5,4]}),false);
assert.equal(state.window.stopSketchDrawing(),false);
click('modelingPolygonLine');
assert.equal(state.window.sketchProfileState().linePaused,false);
assert.equal(polygonAction({type:'append',point:[5,4]}),true);
click('modelingPolygonArc');
assert.equal(polygonAction({type:'append',point:[2,5]}),true);
assert.equal(state.window.stopSketchDrawing(),true);
assert.equal(state.window.sketchProfileState().pendingPoint,null);
assert.equal(state.window.sketchProfileState().linePaused,true);
assert.deepEqual(plain(state.window.sketchProfileState().handles),[[[0,0],[5,0],[5,4]]]);
click('modelingCancelFeature');

// Linear arrays take an earlier active cut as their source and use local directions.
click('modelingCancelFeature');
const roundCut={plane:'XY',shape:'circle',width:4,height:4,u:2,v:1,offset:0,depth:10,operation:'difference'};
const futureCut={...roundCut,u:10};
parts[0].features=[first,roundCut,futureCut];
parts[0].featureTip=0;
editor.sync(true);
assert.equal(get('modelingStartPattern').disabled,true);
parts[0].featureTip=1;
editor.sync(true);
assert.equal(get('modelingStartPattern').disabled,false);
click('modelingStartPattern');
assert.equal(get('modelingPatternFields').hidden,false);
assert.deepEqual(get('modelingPatternSource').options.map(item=>item.value),['1']);
assert.deepEqual(get('modelingPatternSource').options.map(item=>item.text),['2. Отверстие Ø4 · XY']);
assert.equal(previews.at(-1).stage,'pattern');
assert.equal(previews.at(-1).feature,roundCut);
change('modelingPatternDirection','-Y');
change('modelingPatternSpacing',0);
assert.equal(get('modelingApplyPattern').disabled,true);
assert.equal(previews.at(-1),null);
change('modelingPatternSpacing',7);
change('modelingPatternCount',129);
assert.equal(get('modelingApplyPattern').disabled,true);
change('modelingPatternCount',2.5);
assert.equal(get('modelingApplyPattern').disabled,true);
change('modelingPatternCount',128);
assert.equal(previews.at(-1).pattern.count,128);
assert.deepEqual(plain(previews.at(-1).pattern.direction),[0,-1,0]);
const linearPreview=solidPreview;
click('modelingApplyPattern');
const pattern=calls.pop();
assert.deepEqual(linearPreview,{action:pattern.command,...pattern.data});
assert.deepEqual(pattern,{command:'cad_linear_pattern',data:{part:'model',index:null,token:'new-scene',
  feature:{operation:'linearPattern',sourceFeature:1,direction:[0,-1,0],spacing:7,count:128}}});
assert.equal(get('modelingApplyPattern').disabled,true);
assert.equal(previews.at(-1),null);
receive({done:true,job:'cad_linear_pattern'});editor.sync(true);
assert.equal(get('modelingPatternFields').hidden,false);
assert.equal(read('modelingPatternSpacing'),'7');
assert.equal(get('modelingApplyPattern').disabled,false);

// Retain input on selection/history changes, and disallow a stale application.
selectedParts.clear();editor.sync(true);
assert.equal(get('modelingApplyPattern').disabled,true);
selectedParts.add('model');editor.sync(true);
assert.equal(read('modelingPatternSpacing'),'7');
parts[0].featureTip=2;editor.sync(true);
assert.equal(get('modelingApplyPattern').disabled,true);
assert.equal(previews.at(-1),null);
click('modelingApplyPattern');
assert.equal(calls.length,0);
click('modelingCancelFeature');
parts[0].featureTip=1;editor.sync(true);

// An unchanged saved cut can launch the array directly from its operation editor.
operation(1).onclick();
assert.equal(get('modelingPatternFromSource').hidden,false);
change('modelingExtrudeDepth',11);
assert.equal(get('modelingPatternFromSource').hidden,true);
change('modelingExtrudeDepth',10);
click('modelingPatternFromSource');
assert.equal(get('modelingPatternFields').hidden,false);
assert.equal(read('modelingPatternSource'),'1');
change('modelingPatternDirection','custom');
assert.equal(get('modelingPatternVector').hidden,false);
change('modelingPatternX',0);change('modelingPatternY',0);change('modelingPatternZ',0);
assert.equal(get('modelingApplyPattern').disabled,true);
change('modelingPatternX',3);change('modelingPatternY',4);
assert.deepEqual(plain(previews.at(-1).pattern.direction),[3,4,0]);
click('modelingApplyPattern');
const custom=calls.pop().data.feature;
assert.deepEqual(custom.direction,[3,4,0]);

parts[0].features=[first,roundCut,custom,futureCut];
parts[0].featureTip=2;
receive({parts});editor.sync(true);
assert.equal(get('modelingPatternFields').hidden,true);
const patternRow=get('modelingFeatureHistory').children[2];
assert.equal(patternRow.children.length,1);
assert.match(patternRow.children[0].textContent,/Линейный массив/);
patternRow.children[0].onclick();
assert.equal(get('modelingPatternFields').hidden,false);
assert.equal(read('modelingPatternDirection'),'custom');
assert.deepEqual(get('modelingPatternSource').options.map(item=>item.value),['1']);
assert.equal(get('modelingApplyPattern').disabled,true);
change('modelingPatternSpacing',15);
click('modelingApplyPattern');
assert.deepEqual(calls.pop(),{command:'cad_linear_pattern',data:{part:'model',index:2,token:'new-scene',
  feature:{...custom,spacing:15}}});
receive({plateIdle:true});editor.sync(true);
assert.equal(read('modelingPatternSpacing'),'15');
click('modelingRemoveFeature');
assert.deepEqual(calls.pop(),{command:'remove_feature',data:{part:'model',index:2,token:'new-scene'}});

// Circular arrays share the form but retain their axis, origin and total angle.
parts[0].features=[first,roundCut,futureCut];
parts[0].featureTip=2;
receive({parts});editor.sync(true);
assert.equal(get('modelingStartCircularPattern').disabled,false);
click('modelingStartCircularPattern');
assert.equal(get('modelingPatternFields').dataset.kind,'circularPattern');
assert.equal(get('modelingPatternAxisOrigin').hidden,false);
assert.equal(get('modelingPatternAngleRow').hidden,false);
assert.equal(get('modelingPatternSpacingRow').hidden,true);
assert.equal(read('modelingPatternDirection'),'+Z');
assert.equal(read('modelingPatternAngle'),'360');
assert.equal(read('modelingPatternSource'),'2');
assert.equal(read('modelingPatternOriginZ'),'0');
assert.equal(previews.at(-1).feature,futureCut);
assert.deepEqual(plain(previews.at(-1).pattern),{
  operation:'circularPattern',sourceFeature:2,axisOrigin:[0,0,0],axisDirection:[0,0,1],angleDegrees:360,count:2
});
assert.match(get('modelingPatternHint').textContent,/180°/);
change('modelingPatternSource','1');
assert.equal(previews.at(-1).feature,roundCut);
change('modelingPatternDirection','-Y');
assert.deepEqual(plain(previews.at(-1).pattern.axisDirection),[0,-1,0]);
change('modelingPatternDirection','custom');
change('modelingPatternX',0);change('modelingPatternY',0);change('modelingPatternZ',0);
assert.equal(get('modelingApplyPattern').disabled,true);
assert.equal(previews.at(-1),null);
change('modelingPatternX',1);change('modelingPatternY',2);change('modelingPatternZ',-3);
change('modelingPatternOriginX',10001);
assert.equal(get('modelingApplyPattern').disabled,true);
change('modelingPatternOriginX',4.5);change('modelingPatternOriginY',17);change('modelingPatternOriginZ',-2);
change('modelingPatternAngle',0);
assert.equal(get('modelingApplyPattern').disabled,true);
change('modelingPatternAngle',361);
assert.equal(get('modelingApplyPattern').disabled,true);
change('modelingPatternAngle',-90);
change('modelingPatternCount',129);
assert.equal(get('modelingApplyPattern').disabled,true);
change('modelingPatternCount',4);
assert.match(get('modelingPatternHint').textContent,/-30°/);
change('modelingPatternAngle',-360);
assert.match(get('modelingPatternHint').textContent,/-90°/);
change('modelingPatternAngle',-90);
const circularPreview=solidPreview;
click('modelingApplyPattern');
assert.equal(solidPreview,null);
const circularFeature={
  operation:'circularPattern',sourceFeature:1,axisOrigin:[4.5,17,-2],axisDirection:[1,2,-3],angleDegrees:-90,count:4
};
const newCircular=calls.pop();
assert.deepEqual(newCircular,{command:'cad_circular_pattern',data:{part:'model',index:null,token:'new-scene',feature:circularFeature}});
assert.deepEqual(circularPreview,{action:newCircular.command,...newCircular.data});
assert.equal(get('modelingApplyPattern').disabled,true);
assert.equal(previews.at(-1),null);

parts[0].features=[first,roundCut,futureCut,circularFeature,futureCut];
parts[0].featureTip=3;
receive({parts});editor.sync(true);
const circularRow=get('modelingFeatureHistory').children[3];
assert.equal(circularRow.children.length,1);
assert.match(circularRow.children[0].textContent,/Круговой массив/);
assert.match(circularRow.children[0].textContent,/угол -90°/);
circularRow.children[0].onclick();
assert.equal(get('modelingApplyPattern').disabled,true);
assert.deepEqual(get('modelingPatternSource').options.map(item=>item.value),['1','2']);
assert.equal(read('modelingPatternAngle'),'-90');
assert.equal(read('modelingPatternOriginX'),'4.5');
assert.equal(read('modelingPatternDirection'),'custom');
change('modelingPatternSource','2');change('modelingPatternDirection','+Y');
change('modelingPatternOriginX',-25);change('modelingPatternOriginY',9);change('modelingPatternOriginZ',5);
change('modelingPatternAngle',180);change('modelingPatternCount',3);
parts[0].featureTip=4;editor.sync(true);
assert.equal(get('modelingApplyPattern').disabled,true);
assert.equal(previews.at(-1),null);
parts[0].featureTip=3;editor.sync(true);
click('modelingApplyPattern');
const editedCircular={
  operation:'circularPattern',sourceFeature:2,axisOrigin:[-25,9,5],axisDirection:[0,1,0],angleDegrees:180,count:3
};
assert.deepEqual(calls.pop(),{command:'cad_circular_pattern',data:{part:'model',index:3,token:'new-scene',feature:editedCircular}});
receive({done:true,job:'cad_circular_pattern'});editor.sync(true);
assert.equal(get('modelingPatternFields').hidden,false);
assert.equal(read('modelingPatternAngle'),'180');
click('modelingApplyPattern');
assert.equal(calls.pop().command,'cad_circular_pattern');
parts[0].features[3]=editedCircular;
receive({parts});editor.sync(true);
assert.equal(get('modelingPatternFields').hidden,true);

// The restored part after undo reopens with its previous circular settings.
parts[0].features[3]=circularFeature;
receive({parts});editor.sync(true);
get('modelingFeatureHistory').children[3].children[0].onclick();
assert.equal(read('modelingPatternAngle'),'-90');
assert.equal(read('modelingPatternSource'),'1');
assert.equal(read('modelingPatternOriginZ'),'-2');
click('modelingRemoveFeature');
assert.deepEqual(calls.pop(),{command:'remove_feature',data:{part:'model',index:3,token:'new-scene'}});

// On-scene dimensions edit a draft without sending a command or replacing history.
receive({parts});editor.sync(true);
const dimensions=state.window.sketchDimensionEditor;
let dimensionClosed=0;
state.window.closeSketchDimension=()=>{dimensionClosed++;dimensions.finish(false);};
click('modelingStartSketch');
change('modelingSketchShape','rectangle');
assert.equal(dimensions.begin({kind:'width'}),20);
assert.equal(dimensions.input(37.25),null);
assert.equal(state.window.sketchProfileState().size[0],37.25);
assert.match(dimensions.input(-1),/неотрицательный/);
assert.equal(read('modelingSketchWidth'),'37.25');
dimensions.finish(false);
assert.equal(read('modelingSketchWidth'),'20');
assert.equal(dimensions.begin({kind:'height'}),20);
assert.equal(dimensions.input(2.5),null);
dimensions.finish(true);
assert.equal(read('modelingSketchHeight'),'2.5');
change('modelingSketchShape','circle');
assert.equal(dimensions.begin({kind:'height'}),null);
assert.equal(dimensions.begin({kind:'width'}),20);
assert.equal(dimensions.input(10),null);
get('modelingToggle').disabled=true;editor.sync(true);
assert.equal(dimensionClosed,1);
assert.equal(read('modelingSketchWidth'),'20');
assert.match(dimensions.input(15),/изменился/);
get('modelingToggle').disabled=false;editor.sync(true);
click('modelingCancelFeature');

const showSketch=feature=>{
  parts[0].features=[feature];parts[0].featureTip=0;
  editor.sync(true);
  sketch(0).onclick();
};
const constrainedPlate={plane:'XY',shape:'polygon',offset:0,depth:4,operation:'new',
  points:[[-2,-3],[-2,5],[6,5],[6,-3]],constraints:[
    {kind:'fixed',contour:0,vertex:0,value:[-2,-3]},
    {kind:'distanceU',contour:0,vertex:3,value:-8}
  ]};
showSketch(constrainedPlate);
const beforeDimensions=plain(state.window.sketchProfileState());
assert.equal(dimensions.begin({kind:'constraint',index:0,axis:0}),2);
assert.equal(dimensions.input(3.75),null);
assert.equal(state.window.sketchProfileState().points[0][0],-3.75);
assert.match(dimensions.input(10001),/10 000/);
dimensions.finish(false);
assert.deepEqual(plain(state.window.sketchProfileState()),beforeDimensions);
assert.equal(dimensions.begin({kind:'constraint',index:1}),8);
assert.equal(dimensions.input(10),null);
dimensions.finish(true);
assert.equal(state.window.sketchProfileState().constraints[1].value,-10);
const moved=state.window.sketchProfileState().points;
assert.ok(Math.abs((moved[0][0]-moved[3][0])-(-10))<1e-8);
assert.equal(constrainedPlate.constraints[1].value,-8);
click('modelingCancelFeature');

showSketch({plane:'XY',shape:'polygon',offset:0,depth:3,operation:'new',
  curves:[{kind:'circle',center:[0,0],radius:7}]});
assert.equal(dimensions.begin({kind:'diameter',contour:0}),14);
assert.equal(dimensions.input(12),null);
assert.equal(state.window.sketchProfileState().curves[0].radius,6);
assert.match(dimensions.input(21000),/20 000/);
assert.equal(state.window.sketchProfileState().curves[0].radius,6);
dimensions.finish(false);
assert.equal(state.window.sketchProfileState().curves[0].radius,7);
click('modelingCancelFeature');

const major={kind:'path',points:[[0,0],[12,0]],bulges:[-2,0]};
showSketch({plane:'XY',shape:'polygon',offset:0,depth:3,operation:'new',curves:[major]});
assert.equal(dimensions.begin({kind:'radius',contour:0,vertex:0}),7.5);
assert.match(dimensions.input(5.5),/хорды/);
assert.equal(dimensions.input(6),null);
assert.equal(state.window.sketchProfileState().curves[0].bulges[0],-1);
assert.equal(dimensions.input(10),null);
assert.ok(state.window.sketchProfileState().curves[0].bulges[0]<-1);
assert.deepEqual(plain(state.window.sketchProfileState().curves[0].points),major.points);
dimensions.finish(false);
assert.equal(state.window.sketchProfileState().curves[0].bulges[0],-2);
assert.equal(dimensions.begin({kind:'radius',contour:0,vertex:0}),7.5);
assert.equal(dimensions.input(10),null);
click('modelingCancelFeature');
assert.equal(dimensionClosed,2);
assert.equal(state.window.sketchProfileState(),null);
assert.equal(calls.length,0);

showSketch({...constrainedPlate,constraints:[...constrainedPlate.constraints,
  {kind:'fixed',contour:0,vertex:3,value:[6,-3]}]});
assert.equal(dimensions.begin({kind:'constraint',index:1}),8);
const blockedGeometry=plain(state.window.sketchProfileState());
assert.match(dimensions.input(10),/несовместимо/);
assert.deepEqual(plain(state.window.sketchProfileState()),blockedGeometry);
dimensions.finish(false);
click('modelingCancelFeature');

// An angular dimension can be added to a temporary rectangle conversion.
const anglePick=state.window.sketchAnglePick;
click('modelingStartSketch');
change('modelingSketchShape','circle');
assert.equal(get('modelingAngleStart').disabled,true);
change('modelingSketchShape','rectangle');
assert.equal(get('modelingAngleStart').disabled,false);
click('modelingAngleStart');
assert.equal(anglePick.active,true);
assert.equal(state.window.sketchProfileState().shape,'polygon');
assert.equal(anglePick.pick(null),true);
assert.match(get('modelingAngleHint').textContent,/прямой стороной/);
assert.equal(anglePick.pick({contour:0,vertex:0}),true);
assert.deepEqual(plain(state.window.sketchProfileState().anglePicks),[{contour:0,vertex:0}]);
assert.equal(anglePick.pick({contour:0,vertex:0}),true);
assert.equal(anglePick.pick({contour:0,vertex:2}),true); // Parallel.
assert.equal(anglePick.active,false);
assert.equal(anglePick.ready,false);
assert.equal(read('modelingAngleValue'),'');
assert.match(get('modelingAngleHint').textContent,/Введите угол/);
change('modelingAngleValue',80);
assert.equal(anglePick.ready,true);
anglePick.cancel();
click('modelingAngleStart');
anglePick.pick({contour:0,vertex:0});
assert.equal(anglePick.pick({contour:0,vertex:1}),true);
assert.equal(anglePick.active,false);
assert.equal(anglePick.ready,true);
assert.equal(read('modelingAngleValue'),'90');
assert.equal(state.window.stopSketchDrawing(),true);
assert.equal(anglePick.open,false);
assert.equal(state.window.sketchProfileState().shape,'rectangle');

click('modelingAngleStart');
anglePick.pick({contour:0,vertex:0});anglePick.pick({contour:0,vertex:1});
change('modelingAngleValue',180);
assert.equal(anglePick.ready,false);
change('modelingAngleValue',67);
click('modelingAngleApply');
let angleProfile=plain(state.window.sketchProfileState());
assert.equal(angleProfile.shape,'polygon');
assert.equal(angleProfile.anglePicks.length,0);
assert.deepEqual(angleProfile.constraints,[{kind:'angle',contour:0,vertex:0,otherContour:0,otherVertex:1,side:-1,value:67}]);
assert.equal(dimensions.begin({kind:'angle',index:0}),67);
assert.equal(dimensions.input(72),null);
assert.equal(state.window.sketchProfileState().constraints[0].value,72);
dimensions.finish(false);
assert.deepEqual(plain(state.window.sketchProfileState()),angleProfile);
change('modelingConstraintList',0);
assert.equal(read('modelingAngleValue'),'67');
change('modelingAngleValue',55);click('modelingAngleApply');
assert.equal(state.window.sketchProfileState().constraints[0].value,55);
click('modelingCancelFeature');

// Both angle refs are reindexed when deleting an unrelated contour or vertex.
const ringA=[[0,0],[4,0],[4,4],[0,4]];
const ringB=[[10,0],[15,0],[16,5],[10,5]];
const ringC=[[20,0],[25,0],[25,5],[20,5]];
const angleData={kind:'angle',contour:1,vertex:2,otherContour:2,otherVertex:1,value:90,side:-1};
showSketch({plane:'XY',shape:'polygon',offset:0,depth:3,operation:'new',
  contours:[ringA,ringB,ringC],constraints:[angleData]});
polygonAction({type:'removeContour'});
let angular=plain(state.window.sketchProfileState().constraints[0]);
assert.deepEqual(angular,{...angleData,contour:0,otherContour:1});
polygonAction({type:'remove',contour:0,index:0});
angular=plain(state.window.sketchProfileState().constraints[0]);
assert.deepEqual(angular,{...angleData,contour:0,vertex:1,otherContour:1});
polygonAction({type:'remove',contour:1,index:2}); // The end of the second edge.
assert.equal(state.window.sketchProfileState().constraints.length,0);
click('modelingCancelFeature');

click('modelingStartSketch');
for(const point of [[0,0],[8,0],[9,9]])polygonAction({type:'append',point});
click('modelingAngleStart');
anglePick.pick({contour:0,vertex:2}); // No closing edge yet.
assert.equal(state.window.sketchProfileState().anglePicks.length,0);
anglePick.pick({contour:0,vertex:0});anglePick.pick({contour:0,vertex:1});
assert.equal(anglePick.ready,true);
get('modelingToggle').disabled=true;editor.sync(true);
assert.equal(anglePick.open,false);
assert.equal(state.window.sketchProfileState().closed,false);
assert.equal(state.window.sketchProfileState().constraints.length,0);
get('modelingToggle').disabled=false;
editor.sync(true);
click('modelingAngleStart');
anglePick.pick({contour:0,vertex:0});anglePick.pick({contour:0,vertex:1});
change('modelingAngleValue',80);
click('modelingAngleApply');
assert.equal(state.window.sketchProfileState().constraints[0].value,80);
assert.equal(state.window.sketchProfileState().closed,false);
click('modelingCancelFeature');

// A parallel starting pair can be constrained when geometry has free degrees of freedom.
function parallelOpenSides(withHorizontal){
  click('modelingStartSketch');
  for(const point of [[0,0],[12,0]])polygonAction({type:'append',point});
  if(withHorizontal){polygonAction({type:'select',index:0});constrain('horizontal');}
  polygonAction({type:'newContour'});
  for(const point of [[0,15],[12,15]])polygonAction({type:'append',point});
  if(withHorizontal){polygonAction({type:'select',index:0});constrain('horizontal');}
  click('modelingAngleStart');
  anglePick.pick({contour:0,vertex:0});anglePick.pick({contour:1,vertex:0});
  assert.equal(read('modelingAngleValue'),'');
  change('modelingAngleValue',40);
  click('modelingAngleApply');
}
parallelOpenSides(false);
assert.equal(state.window.sketchProfileState().constraints[0].value,40);
assert.equal(anglePick.open,false);
click('modelingCancelFeature');
parallelOpenSides(true);
assert.match(get('modelingAngleHint').textContent,/другими связями/);
assert.equal(state.window.sketchProfileState().constraints.length,2);
assert.equal(anglePick.open,true);
anglePick.cancel();
click('modelingCancelFeature');

// Point distances convert rectangles, preview edits, and roll back on cancel.
const distancePick=state.window.sketchDistancePick;
click('modelingStartSketch');
change('modelingSketchShape','rectangle');
click('modelingDistanceStart');
assert.equal(distancePick.active,true);
distancePick.pick({contour:0,vertex:0});
distancePick.pick({contour:0,vertex:1});
assert.equal(distancePick.ready,true);
const beforeDistance=plain(state.window.sketchProfileState());
change('modelingDistanceValue',0);
assert.equal(distancePick.ready,false);
change('modelingDistanceValue',12);
assert.equal(state.window.sketchProfileState().constraints[0].value,12);
assert.notDeepEqual(plain(state.window.sketchProfileState().curves),beforeDistance.curves);
distancePick.cancel();
assert.equal(state.window.sketchProfileState().shape,'rectangle');
click('modelingDistanceStart');
distancePick.pick({contour:0,vertex:0});distancePick.pick({contour:0,vertex:1});
change('modelingDistanceValue',12);click('modelingDistanceApply');
assert.equal(state.window.sketchProfileState().constraints[0].kind,'pointDistance');
assert.equal(dimensions.begin({kind:'pointDistance',index:0}),12);
assert.equal(dimensions.input(14),null);
dimensions.finish(false);
assert.equal(state.window.sketchProfileState().constraints[0].value,12);
click('modelingCancelFeature');

// Search the full history without losing operation indexes or rollback position.
const search=get('modelingHistorySearch');
const emptyHistory=get('modelingHistoryEmpty');
const visibleHistory=()=>tree.children.filter(row=>!row.hidden);
const searchHistory=query=>change('modelingHistorySearch',query);
const namedCut={...futureCut,plane:'XZ',name:'Посадочное место',sketchName:'Паз под опору'};
parts[0].features=[first,roundCut,...Array(8).fill({...roundCut,plane:'XY'}),namedCut];
parts[0].featureTip=9;
editor.sync(true);
assert.equal(visibleHistory().length,11);
assert.equal(sketch(10).hidden,true);
assert.equal(operation(9).getAttribute('aria-current'),'step');
assert.equal(operation(10).dataset.featureIcon,'cut');
assert.equal(sketch(10).dataset.featureIcon,'edit');
assert.equal(editor.featureTitle(namedCut),'Вырез · Посадочное место');

const outline=get('modelingOutline');
outline.scrollTop=40;
searchHistory('#11');
assert.deepEqual(visibleHistory(),[tree.children[10]]);
assert.match(operation(10).textContent,/^11\. Вырез · Посадочное место/);
assert.match(operation(10).textContent,/После конечной/);
searchHistory('  ПОСАДОЧНОЕ  МЕСТО  ');
assert.deepEqual(visibleHistory(),[tree.children[10]]);
assert.equal(sketch(10).hidden,true);
searchHistory('difference');
assert.equal(visibleHistory().length,10);
searchHistory('№11 ЭСКИЗ XZ опору');
assert.deepEqual(visibleHistory(),[tree.children[10]]);
assert.equal(sketch(10).hidden,false);
assert.equal(toggle(10).getAttribute('aria-expanded'),'true');
sketch(10).onclick();
assert.equal(read('modelingSketchPlane'),'XZ');
assert.equal(editor.draftContext(),['Шаг 11',parts[0].name].filter(Boolean).join(' · '));
assert.equal(sketch(10).getAttribute('aria-pressed'),'true');
operation(10).onclick();
assert.equal(get('modelingExtrudeFields').hidden,false);

searchHistory('несуществующая операция');
assert.equal(visibleHistory().length,0);
assert.equal(emptyHistory.hidden,false);
assert.equal(get('modelingExtrudeFields').hidden,false);
let searchEscapeStopped=false, searchEscapePrevented=false;
search.onkeydown({key:'Escape',
  stopPropagation(){searchEscapeStopped=true;},preventDefault(){searchEscapePrevented=true;}});
assert.equal(searchEscapeStopped && searchEscapePrevented,true);
assert.equal(search.value,'');
assert.equal(emptyHistory.hidden,true);
assert.equal(visibleHistory().length,11);
assert.equal(sketch(10).hidden,false);
assert.equal(outline.scrollTop,40);

parts[0].featureTip=10;
editor.sync(true);
assert.equal(get('modelingApplyExtrusion').disabled,true);
assert.equal(operation(10).getAttribute('aria-pressed'),'false');
click('modelingCancelFeature');
assert.equal(sketch(10).hidden,true);
const obsoleteOperation=operation(10);
parts[0].features[10]={...namedCut,depth:4};
obsoleteOperation.onclick();
assert.equal(get('modelingExtrudeFields').hidden,true);
editor.sync(true);
searchHistory('11');
operation(10).onclick();
change('modelingExtrudeDepth',6);
click('modelingApplyExtrusion');
assert.equal(calls.pop().data.index,10);
receive({parts});editor.sync(true);

const originalOperation=operation(10);
parts.push({id:'another-model',name:'Деталь 2',features:[first]});
selectedParts.delete('model');
selectedParts.add('another-model');
originalOperation.onclick();
assert.equal(get('modelingExtrudeFields').hidden,true);
editor.sync(true);
assert.equal(search.value,'');
assert.equal(outline.scrollTop,0);
assert.equal(visibleHistory().length,1);
assert.equal(emptyHistory.hidden,true);

vm.runInContext(fs.readFileSync(require.resolve('../desktop/modeling-history-tip.js'),'utf8'),state);
const historyTip=state.modelingHistoryTip(editor.featureTitle);
const tipSelect=get('modelingTip');
selectedParts.clear();
selectedParts.add('model');
historyTip.sync(true);
assert.match(tipSelect.options[10].text,/^11\. Вырез · Посадочное место$/);
parts[1].features=[...parts[0].features];
parts[1].features[10]={operation:'fillet',size:1};
selectedParts.clear();
selectedParts.add('another-model');
historyTip.sync(true);
assert.equal(tipSelect.options[10].text,'11. Скругление');
tipSelect.value='4';
tipSelect.onchange();
assert.deepEqual(calls.pop().data,{part:'another-model',tip:4,token:state.viewer.token});

// Each extrusion extent must round-trip through the draft, exact preview and history editor.
parts[1].features=[first];
delete parts[1].featureTip;
editor.sync(true);
click('modelingStartSketch');
change('modelingSketchShape','circle');
click('modelingContinueExtrusion');
const extent=get('modelingExtrudeExtent');
const extentOptions=()=>extent.options.map(option=>option.value);
assert.deepEqual(extentOptions(),['blind','symmetric','twoSided']);
assert.equal(read('modelingExtrudeExtent'),'blind');
change('modelingExtrudeDepth',-8);
change('modelingExtrudeExtent','symmetric');
assert.equal(read('modelingExtrudeDepth'),'8');
assert.equal(get('modelingExtrudeReverseDepthRow').hidden,true);
assert.equal(get('modelingExtrudeReverseDepth').disabled,true);
assert.equal(solidPreview.feature.extent,'symmetric');
assert.equal(previews.at(-1).feature.extent,'symmetric');
assert.equal(previews.at(-1).feature.depth,8);
change('modelingExtrudeDepth',-1);
assert.equal(get('modelingApplyExtrusion').disabled,true);
assert.equal(solidPreview,null);
change('modelingExtrudeDepth',6);
change('modelingExtrudeExtent','twoSided');
assert.equal(get('modelingExtrudeReverseDepthRow').hidden,false);
assert.equal(get('modelingExtrudeReverseDepth').disabled,false);
for(const badDepth of [0,-5,10001,'']){
  change('modelingExtrudeReverseDepth',badDepth);
  assert.equal(get('modelingApplyExtrusion').disabled,true);
  assert.equal(solidPreview,null);
}
change('modelingExtrudeReverseDepth',3);
assert.equal(previews.at(-1).feature.reverseDepth,3);
const twoSidedPreview=solidPreview;
click('modelingApplyExtrusion');
const twoSidedResult=calls.pop();
assert.deepEqual(twoSidedPreview,{action:twoSidedResult.command,...twoSidedResult.data});
assert.equal(twoSidedResult.data.feature.depth,6);
assert.equal(twoSidedResult.data.feature.reverseDepth,3);
parts[1].features=[twoSidedResult.data.feature];
receive({parts});editor.sync(true);
sketch(0).onclick();
click('modelingContinueExtrusion');
assert.equal(read('modelingExtrudeExtent'),'twoSided');
assert.equal(read('modelingExtrudeReverseDepth'),'3');
click('modelingCancelFeature');

click('modelingStartSketch');
change('modelingSketchShape','rectangle');
click('modelingContinueExtrusion');
change('modelingExtrudeOperation','difference');
assert.deepEqual(extentOptions(),['blind','symmetric','twoSided','throughAll']);
change('modelingExtrudeExtent','throughAll');
assert.equal(get('modelingExtrudeDepthRow').hidden,true);
assert.equal(get('modelingExtrudeDepth').disabled,true);
assert.equal(get('modelingExtrudeReverseDepthRow').hidden,true);
assert.equal(previews.at(-1),null);
assert.equal(solidPreview.feature.extent,'throughAll');
assert.equal(Object.hasOwn(solidPreview.feature,'depth'),false);
assert.equal(Object.hasOwn(solidPreview.feature,'reverseDepth'),false);
change('modelingExtrudeOperation','union');
assert.equal(read('modelingExtrudeExtent'),'blind');
assert.equal(get('modelingExtrudeDepthRow').hidden,false);
assert.equal(Object.hasOwn(solidPreview.feature,'extent'),false);
change('modelingExtrudeOperation','difference');
change('modelingExtrudeExtent','throughAll');
const throughPreview=solidPreview;
click('modelingApplyExtrusion');
const throughResult=calls.pop();
assert.deepEqual(throughPreview,{action:throughResult.command,...throughResult.data});
parts[1].features.push(throughResult.data.feature);
receive({parts});editor.sync(true);
operation(1).onclick();
assert.equal(read('modelingExtrudeExtent'),'throughAll');
assert.equal(get('modelingPatternFromSource').hidden,false);
assert.deepEqual(solidPreview.feature,throughResult.data.feature);
change('modelingExtrudeExtent','symmetric');
assert.equal(get('modelingPatternFromSource').hidden,true);
assert.equal(solidPreview.feature.extent,'symmetric');
click('modelingCancelFeature');

const importedMesh={id:'imported-mesh',instance:'imported-mesh-1',name:'Импортированная сетка'};
const frame={origin:[7,-4,12.5],x:[1,0,0],normal:[0,-1,0]};
const picker=state.window.sketchFacePick;
parts.push(importedMesh);
selectedParts.clear();selectedParts.add(importedMesh.id);
editor.sync(true);
assert.equal(picker.toggle(false),true);
assert.equal(picker.active,true);
assert.equal(picker.tangent,false);
assert.equal(get('modelingFaceSketchHint').hidden,false);
assert.equal(picker.reject('Выберите плоскую часть детали.'),true);
assert.match(get('modelingFaceSketchHint').textContent,/плоскую часть/);
assert.equal(picker.accept(parts[0],frame),false);
assert.equal(picker.toggle(false),false);
assert.equal(picker.active,false);
assert.equal(picker.toggle(false),true);
state.viewer.token='face-pick-scene';
assert.equal(picker.accept(importedMesh,frame),false);
editor.sync(true);
assert.equal(picker.active,false);
assert.equal(picker.toggle(false),true);
assert.equal(picker.accept(importedMesh,frame),true);
assert.equal(picker.active,false);
assert.equal(get('modelingSketchPlane').disabled,true);
assert.equal(read('modelingSketchPlane'),'face');
assert.equal(get('modelingSketchPlane').options[0].text,'Плоская грань');
assert.deepEqual(JSON.parse(JSON.stringify(state.window.sketchProfileState().frame)),frame);
assert.equal(previews.at(-1).part.id,importedMesh.id);
change('modelingSketchShape','circle');
click('modelingContinueExtrusion');
assert.equal(read('modelingExtrudeOperation'),'union');
assert.deepEqual(get('modelingExtrudeOperation').options.map(item=>item.value),['union','difference','intersection']);
assert.deepEqual(solidPreview.feature.frame,frame);
assert.equal(solidPreview.part,importedMesh.id);
importedMesh.hidden=true;editor.sync(true);
assert.equal(get('modelingApplyExtrusion').disabled,true);
assert.equal(solidPreview,null);
importedMesh.hidden=false;editor.sync(true);
const facePreview=solidPreview;
click('modelingApplyExtrusion');
const faceResult=calls.pop();
assert.deepEqual(facePreview,{action:faceResult.command,...faceResult.data});
assert.equal(faceResult.data.feature.plane,'face');
assert.equal(Object.hasOwn(faceResult.data.feature,'planeFeature'),false);
assert.deepEqual(faceResult.data.feature.frame,frame);
importedMesh.features=[{operation:'mesh'},faceResult.data.feature];
receive({parts});editor.sync(true);
sketch(1).onclick();
assert.equal(get('modelingSketchPlane').options[0].text,'Плоская грань');
assert.deepEqual(JSON.parse(JSON.stringify(state.window.sketchProfileState().frame)),frame);
click('modelingCancelFeature');

assert.equal(picker.toggle(true),true);
assert.equal(picker.tangent,true);
assert.match(get('modelingFaceSketchHint').textContent,/цилиндрической стенке/);
assert.equal(picker.accept(importedMesh,frame),true);
assert.equal(picker.active,false);
assert.equal(get('modelingSketchFields').hidden,true);
const planeResult=calls.pop();
assert.deepEqual(planeResult,{command:'cad_extrude',data:{part:importedMesh.id,index:null,token:'face-pick-scene',feature:{operation:'tangentPlane',frame}}});
importedMesh.features.push(planeResult.data.feature);
receive({parts});editor.sync(true);
const planeOperation=tree.children[2].children[0];
assert.match(planeOperation.textContent,/Касательная плоскость/);
assert.equal(sketch(2),undefined);
planeOperation.onclick();
assert.equal(get('modelingSketchPlane').options[0].text,'Касательная плоскость');
assert.equal(state.window.sketchProfileState().planeFeature,2);
change('modelingSketchShape','rectangle');
click('modelingContinueExtrusion');
assert.equal(solidPreview.feature.planeFeature,2);
assert.deepEqual(solidPreview.feature.frame,frame);
click('modelingApplyExtrusion');
const linkedResult=calls.pop();
assert.equal(linkedResult.data.feature.planeFeature,2);
importedMesh.features.push(linkedResult.data.feature);
receive({parts});editor.sync(true);
sketch(3).onclick();
assert.equal(state.window.sketchProfileState().planeFeature,2);
click('modelingCancelFeature');

// The wrap tool must not save a static tangent plane on an imported mesh.
importedMesh.features=[{operation:'mesh'},planeResult.data.feature,{...faceResult.data.feature,operation:'difference',extent:'throughAll'}];
editor.sync(true);
assert.equal(editor.startWrap(),'modelingWrapHint');
assert.match(get('modelingWrapHint').textContent,/конечной глубиной/);
assert.equal(picker.active,false);
assert.equal(get('modelingWrapContinue').hidden,true);
click('modelingCancelFeature');

const cylinder={...first,shape:'circle',width:30,height:30};
const attachedPlane={operation:'tangentPlane',frame,attachment:{cylinderFeature:0,angleDegrees:0,axialFraction:.5,axisSign:1,normalSign:1}};
const copied={operation:'union',plane:'face',planeFeature:1,frame,shape:'polygon',offset:3,depth:2,
  points:[[0,0],[4,0],[1,3]],constraints:[{kind:'horizontal',contour:0,vertex:0}]};
const cylinderPart={id:'wrap-cylinder',instance:'wrap-cylinder-0',name:'Цилиндр',features:[cylinder]};
parts.push(cylinderPart);
selectedParts.clear();selectedParts.add(cylinderPart.id);
editor.sync(true);
assert.equal(editor.startWrap(),'modelingFaceSketchHint');
assert.equal(picker.tangent,true);
assert.equal(picker.accept(cylinderPart,frame),true);
assert.equal(calls.pop().data.requireCylinderAttachment,true);

cylinderPart.features.push(attachedPlane);
cylinderPart.featureTip=1;
receive({parts});editor.sync(true);
assert.equal(get('modelingWrapSetup').hidden,true);
state.viewer.token='wrap-by-new-plane';
editor.sync(true);
assert.equal(get('modelingWrapSetup').hidden,false);
assert.equal(read('modelingWrapPlane'),'1');
click('modelingCancelFeature');
cylinderPart.features.push(copied,{...attachedPlane});
cylinderPart.featureTip=2; // The last plane is after the active tip and must not be offered.
editor.sync(true);
assert.equal(editor.startWrap(),'modelingWrapProfile');
assert.deepEqual(get('modelingWrapPlane').options.map(item=>item.value),['1']);
assert.deepEqual(get('modelingWrapProfile').options.map(item=>item.value),['','2']);
change('modelingWrapProfile','2');
click('modelingWrapContinue');
assert.equal(get('modelingSketchOffsetRow').hidden,true);
assert.equal(read('modelingSketchOffset'),'0');
assert.equal(state.window.sketchProfileState().closed,true);
assert.equal(state.window.sketchProfileState().planeFeature,1);
assert.deepEqual(JSON.parse(JSON.stringify(state.window.sketchProfileState().constraints)),copied.constraints);
click('modelingContinueExtrusion');
assert.equal(get('modelingExtrudeExtentRow').hidden,true);
assert.equal(read('modelingExtrudeOperation'),'wrapEmboss');
assert.equal(previews.at(-1),null);
change('modelingExtrudeOperation','wrapCut');
change('modelingExtrudeDepth',-1);
assert.equal(get('modelingApplyExtrusion').disabled,true);
assert.equal(solidPreview,null);
change('modelingExtrudeDepth',1.25);
const wrapPreview=solidPreview;
click('modelingApplyExtrusion');
const wrapResult=calls.pop();
assert.deepEqual(wrapPreview,{action:wrapResult.command,...wrapResult.data});
assert.deepEqual(wrapResult.data.feature,{...copied,operation:'wrapCut',offset:0,depth:1.25});
assert.equal(Object.hasOwn(wrapResult.data.feature,'extent'),false);
assert.equal(Object.hasOwn(wrapResult.data.feature,'reverseDepth'),false);
cylinderPart.features.splice(3,0,wrapResult.data.feature);
cylinderPart.featureTip=3;
receive({parts});editor.sync(true);
operation(3).onclick();
assert.equal(get('modelingExtrudeFields').hidden,false);
assert.equal(read('modelingExtrudeOperation'),'wrapCut');
assert.equal(read('modelingExtrudeDepth'),'1.25');
assert.deepEqual(solidPreview.feature,wrapResult.data.feature);
click('modelingSketchBack');
assert.equal(state.window.sketchProfileState().planeFeature,1);
click('modelingCancelFeature');

// Compound sketch tools keep point picks provisional until the new contour validates.
selectedParts.clear();
editor.sync(true);
click('modelingStartSketch');
const pick=(u,v)=>polygonAction({type:'append',point:[u,v]});
const live=()=>JSON.parse(JSON.stringify(state.window.sketchProfileState()));
click('modelingPolygonRectangle');
assert.equal(live().drawingCurve,'rectangle');
assert.deepEqual(live().toolPicks,[]);
assert.equal(pick(-10,-8),true);
assert.equal(live().closed,false);
assert.deepEqual(live().toolPicks,[[-10,-8]]);
assert.equal(pick(-10,8),false);
assert.match(get('modelingPolygonHint').textContent,/ненулевой шириной/);
assert.deepEqual(live().toolPicks,[[-10,-8]]);
assert.equal(pick(10,8),true);
assert.equal(live().closed,true);
assert.equal(live().drawingCurve,null);
assert.deepEqual(live().toolPicks,[]);
const rectangle=live().curves[0];
assert.deepEqual(rectangle.points.map(p=>p.join(',')).sort(),['-10,-8','-10,8','10,-8','10,8']);
assert.deepEqual(rectangle.bulges,[0,0,0,0]);

const savedConstraints=live().constraints;
assert.deepEqual(savedConstraints,[0,1,2,3].map(vertex=>({kind:vertex%2 ? 'vertical' : 'horizontal',contour:0,vertex})));
click('modelingPolygonSlot');
assert.equal(pick(-4,0),true);
assert.equal(pick(-4,0),false);
assert.match(get('modelingPolygonHint').textContent,/Центры закруглений/);
assert.equal(pick(4,0),true);
assert.deepEqual(live().toolPicks,[[-4,0],[4,0]]);
assert.equal(pick(0,0),false);
assert.equal(pick(0,8),false);
assert.match(get('modelingPolygonHint').textContent,/пересекаются или касаются/);
assert.deepEqual(live().curves,[rectangle]);
assert.deepEqual(live().constraints,savedConstraints);

assert.equal(state.window.stopSketchDrawing(),true);
assert.equal(live().drawingCurve,null);
assert.deepEqual(live().toolPicks,[]);
assert.deepEqual(live().curves,[rectangle]);
click('modelingPolygonSlot');
pick(-4,0);
click('modelingPolygonRectangle');
assert.deepEqual(live().toolPicks,[]);
assert.equal(live().drawingCurve,'rectangle');
assert.equal(state.window.stopSketchDrawing(),true);

click('modelingPolygonSlot');
pick(-4,0);pick(4,0);
assert.equal(pick(0,2),true);
const contour=live();
assert.deepEqual(contour.closedContours,[true,true]);
assert.deepEqual(contour.curves[0],rectangle);
assert.equal(contour.curves[1].points.length,4);
assert.equal(contour.curves[1].bulges.filter(x=>Math.abs(x)===1).length,2);
assert.deepEqual(contour.constraints,savedConstraints);
assert.equal(polygonAction({type:'move',contour:0,index:0,point:[-12,-10]}),true);
assert.deepEqual(live().curves[0].points,[[-12,-10],[10,-10],[10,8],[-12,8]]);
assert.deepEqual(live().curves[1],contour.curves[1]);
assert.equal(get('modelingContinueExtrusion').disabled,false);
const resolved=live();
click('modelingContinueExtrusion');
assert.deepEqual(solidPreview.feature.curves,resolved.curves);
assert.deepEqual(solidPreview.feature.constraints,savedConstraints);
click('modelingCancelFeature');

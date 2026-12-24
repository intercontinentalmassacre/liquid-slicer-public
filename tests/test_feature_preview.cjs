const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = ['plate-world','sketch-curves','viewer','transform'].map(name=>
  fs.readFileSync(require.resolve('../desktop/'+name+'.js'),'utf8')).join('\n');
const {featurePreviewGeometry,featurePreviewPaths,sketchAnnotations,featurePreviewPick,sketchGridPath,sketchGuidePath,sketchArcBulge,sketchCurveRing,sketchCurveHandles,sketchToolContour} = vm.runInNewContext(
  source+'\n;({featurePreviewGeometry,featurePreviewPaths,sketchAnnotations,featurePreviewPick,sketchGridPath,sketchGuidePath,sketchArcBulge,sketchCurveRing,sketchCurveHandles,sketchToolContour})');
const feature = {plane:'XY',shape:'rectangle',width:10,height:6,u:7,v:-3,offset:2,depth:-5};
const same = (actual,expected)=>assert.deepEqual(JSON.parse(JSON.stringify(actual)),expected);
const geometry = (changes,stage='extrude',part=null)=>
  featurePreviewGeometry({feature:{...feature,...changes},stage,part});
let mesh = geometry({});
same(mesh.rings[0].base[0],[2,-6,5]);
same(mesh.rings[0].top[0],[2,-6,0]);
same(geometry({plane:'XZ'}).rings[0].base[0],[2,-2,0]);
same(geometry({plane:'YZ'}).rings[0].base[0],[2,2,0]);

const rotated = {cadOrigin:[22,9,10],angles:[0,0,90],scale:[200,150,50],mirrored:[true,false,false]};
mesh = geometry({u:0,v:0,depth:4,offset:4},'extrude',rotated);
same(mesh.rings[0].base[0].map(Math.round),[27,19,12]);
same(mesh.rings[0].top[0].map(Math.round),[27,19,14]);
assert.equal(geometry({},'sketch',{...rotated,cadOrigin:null}),null);

const fixed={cadOrigin:[0,0,0],angles:[0,0,0],scale:[100,100,100]};
same(geometry({extent:'symmetric',depth:8},'extrude',fixed).rings[0].base[0],[2,-6,-2]);
same(geometry({extent:'symmetric',depth:8},'extrude',fixed).rings[0].top[0],[2,-6,6]);
const twoSided={...feature,extent:'twoSided',depth:3,reverseDepth:8};
const twoGeometry=geometry(twoSided,'extrude',fixed);
same(twoGeometry.rings[0].base[0],[2,-6,-6]);
same(twoGeometry.rings[0].top[0],[2,-6,5]);
const patterned=featurePreviewGeometry({feature:twoSided,stage:'pattern',part:fixed,
  pattern:{operation:'circularPattern',axisOrigin:[0,0,0],axisDirection:[0,0,1],angleDegrees:180,count:2}});
same(patterned.pattern.bases[0][0],twoGeometry.rings[0].base[0]);
same(patterned.pattern.outlines[0][0],twoGeometry.rings[0].top[0]);
assert.equal(geometry({extent:'throughAll',depth:undefined},'extrude',fixed),null);
assert.ok(geometry({extent:'throughAll',depth:undefined},'sketch',fixed));

const faceFrame={origin:[3,4,8],x:[Math.SQRT1_2,Math.SQRT1_2,0],normal:[0,0,1]};
const faceSketch=geometry({plane:'face',frame:faceFrame,offset:0},'sketch',rotated);
const at=faceSketch.atPlane([4,7]);
const picked=featurePreviewPick(faceSketch,[at[0],at[1],at[2]+10],[0,0,-1]);
assert.ok(Math.abs(picked[0]-4)<1e-7 && Math.abs(picked[1]-7)<1e-7);

const row=featurePreviewGeometry({feature:{...feature,plane:'XZ'},stage:'pattern',part:rotated,
  pattern:{direction:[2,0,0],spacing:5,count:4}});
same(row.pattern.step.map(Math.round),[0,-10,0]);
const rowPaths=featurePreviewPaths(row,p=>p);
assert.equal(rowPaths[1].path.split('Z').length-1,4);
assert.ok(rowPaths.every(path=>!path.path.includes('NaN')));
const circleRow=featurePreviewGeometry({feature:{...feature,shape:'polygon',curves:[{kind:'circle',center:[0,0],radius:2}]},
  stage:'pattern',part:rotated,pattern:{direction:[1,0,0],spacing:5,count:128}});
assert.equal(featurePreviewPaths(circleRow,p=>p)[0].path.match(/M/g).length,129);

const circleGuide=(angleDegrees,count,part=rotated,axisDirection=[0,0,4])=>featurePreviewGeometry({
  feature:{...feature,u:6,v:0,offset:3,depth:-2},stage:'pattern',part,
  pattern:{operation:'circularPattern',axisOrigin:[2,0,1],axisDirection,angleDegrees,count}});
const arc=circleGuide(-180,3);
same(arc.pattern.centers.map(p=>p.map(x=>+x.toFixed(5))),[[22,-3,10.5],[28,5,10.5],[22,13,10.5]]);
assert.equal(featurePreviewPaths(arc,([x,y,z])=>[x+z,y])[2].path.match(/Z/g).length,3);
assert.equal(arc.pattern.bases[1][0][2]-arc.pattern.outlines[1][0][2],1);
const full=circleGuide(360,6);
assert.equal(new Set(full.pattern.centers.map(p=>p.map(x=>x.toFixed(6)).join(','))).size,6);
const tilted=circleGuide(180,2,{cadOrigin:[0,0,0],angles:[0,0,0],scale:[100,100,100]},[1,1,0]);
same(tilted.pattern.centers[1].map(x=>+x.toFixed(5)),[2,4,1]);
assert.equal(+(tilted.pattern.bases[1][0][2]-tilted.pattern.outlines[1][0][2]).toFixed(5),-2);
assert.equal(rowPaths[2].path.match(/Z/g).length,4);

const sketch = geometry({u:0,v:0,offset:4},'sketch',rotated);
const hit = featurePreviewPick(sketch,[16,3,200],[0,0,-1]);
assert.ok(Math.abs(hit[0]-3)<1e-10);
assert.ok(Math.abs(hit[1]-4)<1e-10);
assert.equal(featurePreviewPick(sketch,[16,3,200],[1,0,0]),null);
assert.equal(featurePreviewPick(sketch,[16,3,200],[1,0,.01]),null);

const circles = featurePreviewPaths(geometry({shape:'circle'}),p=>p);
assert.equal(circles.length,3);
assert.equal(circles[0].path.match(/L/g).length,95);
assert.equal(circles[1].path.match(/M/g).length,4);
assert.ok(circles.every(path=>!path.path.includes('NaN')));

const polygon={plane:'XY',shape:'polygon',offset:0,depth:3,
  points:[[0,0],[12,0],[12,4],[4,4],[4,10],[0,10]],closed:true,selected:3};
const open=geometry({...polygon,closed:false},'sketch');
assert.ok(!featurePreviewPaths(open,p=>p)[0].path.endsWith('Z'));
assert.equal(featurePreviewPaths(open,p=>p)[0].fill,0);
const extrusion=geometry(polygon);
same(extrusion.rings[0].top,polygon.points.map(([x,y])=>[x,y,3]));
assert.equal(featurePreviewPaths(extrusion,p=>p)[1].path.match(/M/g).length,6);
assert.equal(geometry({...polygon,closed:false}),null);
const blank=geometry({...polygon,closed:false,points:[]},'sketch');
same(featurePreviewPick(blank,[3,7,10],[0,0,-1]),[3,7]);
assert.ok(featurePreviewPaths(blank,p=>p).every(path=>path.path && !path.path.includes('NaN')));

const compound={...polygon,contours:[polygon.points,[[1,1],[3,1],[3,3],[1,3]]],activeContour:1,closedContours:[true,true]};
const layers=geometry(compound);
same(layers.rings[1].top,[[1,1,3],[3,1,3],[3,3,3],[1,3,3]]);
const region=featurePreviewPaths(layers,p=>p)[0];
assert.equal(region.fillRule,'evenodd');
assert.equal((region.path.match(/Z/g)||[]).length,2);
assert.equal(geometry({...compound,closedContours:[false,true]}),null);
const upright=geometry({...compound,plane:'XZ',contours:[[[0,-5],[2,-5],[0,-3]],[[0,2],[2,2],[0,4]]]});
assert.equal(upright.rings[0].base[0][2],0);
assert.equal(upright.rings[1].base[0][2],7);

const arcPath={kind:'path',points:[[0,0],[10,0]],bulges:[1,0]};
const arcOutline=sketchCurveRing(arcPath,true);
assert.equal(arcOutline.length,49);
assert.ok(Math.abs(arcOutline[24][0]-5)<1e-12 && Math.abs(arcOutline[24][1]+5)<1e-12);
assert.ok(Math.abs(sketchArcBulge([0,0],[5,-5],[10,0])-1)<1e-12);
assert.ok(sketchArcBulge([0,0],[5,10],[10,0]) < -1);
assert.equal(sketchArcBulge([0,0],[1,0],[2,0]),null);
const circle={kind:'circle',center:[5,-2],radius:1};
const curves=[arcPath,circle];
const curvePreview={...compound,points:arcOutline,curves,contours:curves.map(c=>sketchCurveRing(c,true)),
  handles:curves.map(sketchCurveHandles),activeContour:0};
const mixed=geometry(curvePreview,'sketch');
same(mixed.rings.map(r=>r.handles.length),[2,2]);
assert.equal(mixed.rings[1].base.length,96);

const grid=sketchGridPath({...mixed,gridStep:1},([u,v])=>[30+u*12,60-v*10],180,100);
assert.ok(grid.path.includes('M30.00 100.00L30.00 0.00'));
assert.equal(sketchGridPath(mixed,p=>p,180,100),null);
const guide=sketchGuidePath({...mixed,drawingCurve:'circle',pendingUV:[0,0]},[1,0],p=>p);
assert.equal((guide.path.match(/L/g)||[]).length,96);

// Composed tools preview and commit the same editable segments in plane coordinates.
const corner=[-8,3], opposite=[7,-2];
const rectangle=sketchToolContour('rectangle',[corner],opposite);
same(rectangle.points,[[-8,3],[7,3],[7,-2],[-8,-2]]);
const rectangleGuide=sketchGuidePath({...mixed,drawingCurve:'rectangle',toolPicks:[corner]},opposite,p=>p);
assert.equal(rectangleGuide.path,'M-8.00 3.00L7.00 3.00L7.00 -2.00L-8.00 -2.00L-8.00 3.00');
const slot=sketchToolContour('slot',[[0,0],[6,0]],[32,-2]);
same(slot.points,[[0,-2],[6,-2],[6,2],[0,2]]);
same(slot.bulges,[0,1,0,1]);
const slotRing=sketchCurveRing(slot);
assert.ok(Math.abs(Math.max(...slotRing.map(p=>p[0]))-8)<1e-8);
assert.ok(Math.abs(Math.min(...slotRing.map(p=>p[0]))+2)<1e-8);
const angledSlot=sketchToolContour('slot',[[0,0],[3,4]],[-4,3]);
same(angledSlot.points,[[4,-3],[7,1],[-1,7],[-4,3]]);
assert.equal(sketchGuidePath({...mixed,drawingCurve:'slot',toolPicks:[[0,0]]},[6,0],p=>p).path,'M0.00 0.00L6.00 0.00');
const slotGuide=sketchGuidePath({...mixed,drawingCurve:'slot',toolPicks:[[0,0],[6,0]]},[3,2],p=>p);
assert.equal((slotGuide.path.match(/L/g)||[]).length,slotRing.length);
for(const [tool,picks,p] of [['slot',[[0,0],[0,0]],[2,1]],['slot',[[2,1],[5,4]],[8,7]],
                              ['slot',[[9999,0],[9998,0]],[0,4]],['rectangle',[[1,2]],[3,2]]]){
  assert.equal(sketchToolContour(tool,picks,p),null);
}

function emptyView(native){
  let pending, frame, lastProjection, capture;
  let segments=[], start;
  const scenePaths=[], stageEvents={};
  const rect={left:0,top:0,width:900,height:600};
  const viewportLabels=[], dimensionLines=[];
  const ctx={setTransform(){},clearRect(){},save(){},restore(){},translate(){},rotate(){},
    beginPath(){segments=[];start=null;},closePath(){},moveTo(x,y){start=[x,y];},
    lineTo(x,y){if(start)segments.push([start,[x,y]]);start=[x,y];},
    strokeText(){},fillText(value){viewportLabels.push(value);},
    stroke(path){
      if(path)scenePaths.push(path.data);
      if(this.strokeStyle==='#222428' && this.lineWidth===1 && segments.length>=3)dimensionLines.push(segments);
    },fill(){}};
  const overlay={getContext:()=>ctx};
  const stage={addEventListener(name,fn){stageEvents[name]=fn;}};
  const canvas={
    getContext:type=>type==='2d'?ctx:null,getBoundingClientRect:()=>rect,
    parentElement:stage,classList:{toggle(){}},addEventListener(){},closest:()=>null,focus(){},
    setPointerCapture(id){capture=id;},hasPointerCapture(id){return capture===id;},releasePointerCapture(){capture=null;},
  };
  const dom={
    plate:{getContext:()=>ctx}, repairOverlay:overlay, lowestFace:canvas, settings:{hidden:false},
    ...(native && {viewCube:canvas}),
  };
  const centers=[];
  const window={addEventListener(){},devicePixelRatio:1,setFeatureCenter:(u,v)=>centers.push([u,v]),
    ...(native && {webkit:{messageHandlers:{liquidInput:{postMessage:value=>{frame=JSON.parse(value);}}}}})};
  const document={getElementById:id=>dom[id]??null,
    body:{classList:{contains:()=>true}},documentElement:{dataset:{},classList:{add(){}}}};
  const sandbox={document,window,requestAnimationFrame:fn=>{pending=fn;return 1;},drawLiquidBed(){},screenScaleMm:()=>10,
    innerWidth:900,innerHeight:600,matchMedia:()=>({addEventListener(){}}),ResizeObserver:class{observe(){}},
    Path2D:class{constructor(path){this.data=path;}}};
  const engine=vm.runInNewContext(source+'\nmeshEditor',sandbox)(canvas);
  const tool={name:'orbit',draw(){return [];},pointer(){},dragging(){return false;}};
  engine.attachTableTools(api=>{lastProjection=api.project;return tool;});
  const render=()=>{const callback=pending;pending=null;callback();};
  const draw=()=>pending && render();
  const tap=()=>{
    if(native){
      const event={id:1,button:0,x:450,y:300,token:null,tool:'orbit'};
      window.prepareSceneInput({...event,phase:'down'});
      window.prepareSceneInput({...event,phase:'up',action:'tap'});
    }else{
      const event={pointerId:1,isPrimary:true,button:0,clientX:450,clientY:300,target:canvas,preventDefault(){}};
      stageEvents.pointerdown(event);
      canvas.onpointerup(event);
    }
  };
  engine.setFeaturePreview({feature:{...feature,offset:0},stage:'sketch'});
  draw();
  const before=Array.from(lastProjection([1,2,3]));
  tap();
  assert.ok(Math.hypot(...centers[0])<1e-10);
  if(native){
    assert.equal(frame.token,null);
    assert.equal(frame.paths.length,2);
    assert.equal(frame.shapes.length,0);
    same(frame.dimensions.map(d=>d.text),['10','6']);
  }else{
    assert.equal(overlay.hidden,false);
    assert.ok(scenePaths.length>0);
    same(viewportLabels,['10','6']);
  }
  const polygonActions=[];
  window.sketchPolygonAction=action=>polygonActions.push(action);
  engine.setFeaturePreview({feature:{...polygon,closed:false,points:[]},stage:'sketch'});
  draw();tap();
  assert.equal(polygonActions[0].type,'append');
  assert.ok(Math.hypot(...polygonActions[0].point)<1e-10);
  engine.setFeaturePreview({feature:{...polygon,closed:false},stage:'sketch'});
  draw();tap();assert.equal(polygonActions.at(-1).type,'close');
  engine.setFeaturePreview({feature:compound,stage:'sketch'});
  draw();tap();
  assert.equal(polygonActions.at(-1).type,'select');
  assert.equal(polygonActions.at(-1).contour,0);
  if(native){
    const packet={id:1,button:0,token:null,tool:'orbit'};
    window.prepareSceneInput({...packet,phase:'down',x:450,y:300});
    window.prepareSceneInput({...packet,phase:'move',action:'orbit',x:490,y:320});
    window.prepareSceneInput({...packet,phase:'up',action:'orbit',x:490,y:320});
  }else{
    const packet={pointerId:1,isPrimary:true,button:0,target:canvas,preventDefault(){}};
    stageEvents.pointerdown({...packet,clientX:450,clientY:300});
    canvas.onpointermove({...packet,clientX:490,clientY:320});
    canvas.onpointerup({...packet,clientX:490,clientY:320});
  }
  assert.equal(polygonActions.at(-1).type,'move');
  assert.equal(polygonActions.at(-1).contour,0);
  assert.equal(polygonActions.at(-1).index,0);
  assert.ok(Math.hypot(...polygonActions.at(-1).point)>0.1);
  engine.setFeaturePreview({feature:{...curvePreview,drawingCurve:'arc',pendingPoint:[3,4]},stage:'sketch'});
  draw();tap();
  assert.equal(polygonActions.at(-1).type,'append');
  same(polygonActions.at(-1).point,[0,0]);
  if(!native){
    const distanceFeature={...polygon,closed:false,constraints:[
      {kind:'pointDistance',contour:0,vertex:0,otherContour:0,otherVertex:3,value:Math.hypot(4,4)}
    ]};
    const opened=[];
    window.openSketchDimension=(edit,label)=>opened.push({edit,label});
    const doubleClick=([clientX,clientY])=>stageEvents.dblclick({button:0,clientX,clientY,target:canvas,preventDefault(){}});
    const mid=([a,b])=>a.map((value,i)=>(value+b[i])/2);
    engine.setFeaturePreview({feature:distanceFeature,stage:'sketch'});
    draw();
    const [extension,,line]=dimensionLines.at(-1);
    doubleClick(mid(line));
    assert.equal(opened[0].edit.kind,'pointDistance');
    assert.equal(opened[0].edit.index,0);
    doubleClick(opened[0].label);
    doubleClick(mid(extension));
    assert.equal(opened.length,2);
    engine.setFeaturePreview({feature:{...distanceFeature,distancePicking:true},stage:'sketch'});
    draw();
    doubleClick(mid(dimensionLines.at(-1)[2]));
    assert.equal(opened.length,2);
  }
  engine.setFeaturePreview(null);
  draw();
  same(lastProjection([1,2,3]),before);
  if(native)assert.equal(frame.paths.length,0);
  else assert.equal(overlay.hidden,true);
}
emptyView(false);
emptyView(true);

// Dimensions use projected points and the authored sketch values, even with no selected handle.
const testDimension=(start,end,value,options)=>{
  if(Math.hypot(end[0]-start[0],end[1]-start[1])<1)return null;
  const [dx,dy]=end.map((x,i)=>x-start[i]), length=Math.hypot(dx,dy);
  const label=[(start[0]+end[0])/2-dy/length*options.offset,(start[1]+end[1])/2+dx/length*options.offset];
  return {start,end,value,label,text:options.prefix+String(Math.abs(value)),...options};
};
const labels=(geom,project)=>sketchAnnotations(geom,project,testDimension);
const toScreen=([x,y])=>[x*20,-y*20];
const rectangleAnnotations=labels(geometry({},'sketch'),toScreen);
same(rectangleAnnotations.dimensions.map(d=>d.value),[10,6]);
assert.ok(rectangleAnnotations.dimensions.every(d=>!d.prefix));
same(rectangleAnnotations.dimensions.map(d=>d.edit),[{kind:'width'},{kind:'height'}]);
const diam=labels(geometry({shape:'circle'},'sketch'),toScreen).dimensions;
same(diam.map(d=>[d.prefix,d.value]),[['⌀',10]]);

const points=[[2,-3],[9,4],[12,4]];
const constraintRing={shape:'polygon',plane:'XZ',offset:7,points,closed:false,selected:null,
  constraints:[{kind:'fixed',contour:0,vertex:0,value:[2,-3]},
    {kind:'distanceU',contour:0,vertex:0,value:7},{kind:'distanceV',contour:0,vertex:0,value:7},
    {kind:'distanceU',contour:0,vertex:0,value:7},{kind:'horizontal',contour:0,vertex:1}]};
const constrained=featurePreviewGeometry({feature:constraintRing,stage:'sketch',part:rotated});
const projected=([x,y,z])=>[15*x+3*y,-z*24];
const annotations=labels(constrained,projected);
same(annotations.dimensions.map(d=>[d.prefix,d.value]),[['',2],['',-3],['',7],['',7]]);
assert.equal(annotations.marks.length,0);
same(annotations.dimensions.map(d=>d.edit),[{kind:'constraint',index:0,axis:0},{kind:'constraint',index:0,axis:1},
  {kind:'constraint',index:1},{kind:'constraint',index:2}]);
const du=annotations.dimensions[2];
same(du.start,projected(constrained.atPlane([2,-3])));
same(du.end,projected(constrained.atPlane([9,-3])));
same(du.extensions,[[2,-3],[9,4]].map(p=>projected(constrained.atPlane(p))));
assert.equal(labels({...constrained,selected:1},projected).marks.length,1);
const ghostShape={...constrained,rings:[{...constrained.rings[0],uvHandles:[[2,-3],[9.1,4],[12,4]]}]};
assert.equal(labels(ghostShape,projected).dimensions[2].value,7);
assert.equal(labels(constrained,()=>[1,2]).dimensions.length,0);

const arcCurve={kind:'path',points:[[0,0],[12,0]],bulges:[1,0]};
const arcProfile={shape:'polygon',plane:'YZ',offset:5,contours:[sketchCurveRing(arcCurve,false)],
  closedContours:[false],curves:[arcCurve],handles:[arcCurve.points]};
const arcAnnotations=labels(featurePreviewGeometry({feature:arcProfile,stage:'sketch'}),
  ([x,y,z])=>[30*y,-30*z]).dimensions;
same(arcAnnotations.map(d=>[d.prefix,d.value,d.radial]),[['R',6,true]]);
same(arcAnnotations[0].edit,{kind:'radius',contour:0,vertex:0});
same(arcAnnotations[0].start,[180,0]);
same(arcAnnotations[0].end,[180,180]);

const closeRings={shape:'polygon',plane:'XY',offset:0,contours:[[[0,0],[20,0]],[[1,.1],[19,.1]]],
  closedContours:[false,false],activeContour:1,selected:0,constraints:[
    {kind:'distanceU',contour:0,vertex:0,value:20},
    {kind:'distanceU',contour:1,vertex:0,value:18}
  ]};
const stacked=labels(featurePreviewGeometry({feature:closeRings,stage:'sketch'}),toScreen).dimensions;
same(stacked.map(d=>[d.value,d.offset]),[[18,26],[20,44]]);

// Point distances stay aligned with the two anchors in a tilted sketch.
{
  const path={kind:'path',points:[[0,0],[1,8]],bulges:[0,0]};
  const circle={kind:'circle',center:[4,3],radius:2};
  const constraint={kind:'pointDistance',contour:0,vertex:0,otherContour:1,otherVertex:0,value:5};
  const shape=featurePreviewGeometry({stage:'sketch',part:rotated,feature:{
    shape:'polygon',plane:'XY',offset:1,curves:[path,circle],
    contours:[path.points,sketchCurveRing(circle)],closedContours:[false,true],constraints:[constraint]
  }});
  const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-8);
  const cross=(a,b)=>a[0]*b[1]-a[1]*b[0];
  const subtract=(a,b)=>a.map((value,i)=>value-b[i]);
  const project=([x,y,z])=>[x*20+y*3+z*7,x*2+y*12-z*5];
  const placed=point=>project(shape.atPlane(point));
  const a=placed(path.points[0]),b=placed(circle.center),perpendicular=subtract(placed([-3,4]),a);
  for(const angle of [0,Math.PI/2,Math.PI/3,Math.PI]){
    const turn=([x,y])=>[x*Math.cos(angle)-y*Math.sin(angle),x*Math.sin(angle)+y*Math.cos(angle)];
    const [item]=sketchAnnotations(shape,point=>turn(project(point))).dimensions;
    assert.equal(item.text,'5');
    same(item.edit,{kind:'pointDistance',index:0});
    assert.equal(item.hitLines.length,1);
    assert.equal(item.hitLines[0],item.lines[2]);
    for(const [i,anchor] of [a,b].entries()){
      const [origin,tip]=item.lines[i];
      same(origin,turn(anchor));
      near(cross(subtract(tip,origin),turn(perpendicular)),0);
    }
    near(cross(subtract(item.arrows[1][0],item.arrows[0][0]),turn(subtract(b,a))),0);
    assert.ok(item.label.every(Number.isFinite));
  }
  assert.equal(sketchAnnotations({...shape,constraints:[{...constraint,otherVertex:1}]},project).dimensions.length,0);
}

// Angle picking uses the original straight sides, including the closing side only on a closed path.
{
  const {pick}=vm.runInNewContext(source+'\n;({pick:pickSketchSegment})');
  const path={handles:[[0,0],[10,0],[10,10]],curve:{kind:'path',bulges:[0,0,0]},closed:false};
  const project=([x,y])=>[10*x,10*y];
  const at=(rings,x,y)=>JSON.parse(JSON.stringify(pick({rings},project,x,y)));
  assert.deepEqual(at([path],50,4),{contour:0,vertex:0});
  assert.equal(at([path],50,50),null);
  assert.deepEqual(at([{...path,closed:true}],50,50),{contour:0,vertex:2});
  const curved={...path,curve:{kind:'path',bulges:[1,0,0]}};
  assert.equal(at([curved],50,0),null);
  assert.deepEqual(at([{...path,curve:{kind:'circle'}},curved],102,50),{contour:1,vertex:1});
}

// A point dimension may join non-neighboring contours, while a circle contributes its center.
{
  const {pick}=vm.runInNewContext(source+'\n;({pick:pickSketchHandle})');
  const circle={curve:{kind:'circle'},handles:[[10,10],[25,10]]};
  const curve={curve:{kind:'path',bulges:[1,0]},handles:[[2,1],[9,9]]};
  const shape={rings:[curve,circle],activeContour:1};
  const project=p=>p.map(v=>v*10);
  same(pick(shape,project,99,102,false),{contour:1,index:0});
  assert.equal(pick(shape,project,250,100,false),null);
  same(pick(shape,project,250,100),{contour:1,index:1});
  same(pick(shape,project,90,90,false),{contour:0,index:1});
  curve.handles[1]=circle.handles[0];
  same(pick(shape,project,100,100,false,{contour:1,vertex:0}),{contour:0,index:1});
}

const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const handlers={}, calls=[], documentHandlers={};
const canvas={addEventListener:(name,fn)=>handlers[name]=fn,getBoundingClientRect:()=>({width:200,height:200,left:0,top:0}),setPointerCapture(){}};
let profile={shape:'rectangle',center:[0,0],size:[10,8],radius:0};
const context={get:()=>canvas,window:{sketchProfileState:()=>profile,sketchProfileSet:patch=>{calls.push(patch);profile={...profile,...patch};},devicePixelRatio:1},
 document:{addEventListener:(name,fn)=>documentHandlers[name]=fn},ResizeObserver:class{observe(){}},requestAnimationFrame:()=>0};
vm.runInNewContext(fs.readFileSync(require.resolve('../desktop/sketch-profile.js'),'utf8'),context);
handlers.sketchprofile({detail:{phase:'start',x:3,y:4,zoom:10}});
handlers.sketchprofile({detail:{phase:'end',x:8,y:6}});
assert.equal(calls.length,2);assert.deepEqual(Array.from(calls[1].center),[3,4]);assert.deepEqual(Array.from(calls[1].size),[10,4]);
profile={shape:'circle',center:[0,0],size:[10,10],radius:5};
handlers.sketchprofile({detail:{phase:'start',x:1,y:2,zoom:10}});
handlers.sketchprofile({detail:{phase:'end',x:4,y:6}});
assert.equal(calls.at(-1).radius,5);
handlers.sketchprofile({detail:{phase:'start',x:0,y:0}});
handlers.sketchprofile({detail:{phase:'cancel'}});
const count=calls.length;handlers.sketchprofile({detail:{phase:'end',x:5,y:5}});assert.equal(calls.length,count);

const polygonCalls=[];
profile={shape:'polygon',points:[],closed:false,selected:null,plane:'XZ',offset:7};
context.window.sketchPolygonAction=action=>{
  polygonCalls.push(JSON.parse(JSON.stringify(action)));
  if(action.type==='append')profile.points.push(Array.from(action.point));
  if(action.type==='select')profile.selected=action.index;
  if(action.type==='move')profile.points[action.index]=Array.from(action.point);
  if(action.type==='close')profile.closed=true;
  return true;
};
function gesture(phase,x,y){handlers.sketchprofile({detail:{phase,x,y,zoom:10}})}
for(const [x,y] of [[-5,-3],[6,-3],[6,4]]){gesture('start',x,y);gesture('end',x,y);}
assert.deepEqual(profile.points,[[-5,-3],[6,-3],[6,4]]);
gesture('start',-5,-3);gesture('end',-5,-3);assert.equal(profile.closed,true);
gesture('start',6,4);gesture('move',8,7);gesture('end',8,7);
assert.equal(profile.selected,2);assert.deepEqual(profile.points[2],[8,7]);
gesture('start',8,7);gesture('move',9,9);gesture('cancel',0,0);
assert.deepEqual(profile.points[2],[8,7]);
const beforePolygon=polygonCalls.length;gesture('start',20,20);gesture('end',20,20);
assert.equal(polygonCalls.length,beforePolygon); // closed profiles cannot append
// Fallback pointer events translate canvas coordinates to the profile's U/V axes.
profile={shape:'polygon',points:[],closed:false,selected:null,plane:'YZ',offset:1};
handlers.pointerdown({button:0,clientX:121,clientY:79,pointerId:1});
handlers.pointerup({clientX:121,clientY:79,pointerId:1});
assert.deepEqual(profile.points,[[5,5]]);

// Selecting and dragging a vertex on another contour switches its owner.
const edits=[];
profile={shape:'polygon',contours:[[[0,0],[12,0],[12,12],[0,12]],[[3,3],[6,3],[6,6],[3,6]]],
  closedContours:[true,true],activeContour:0,points:[[0,0],[12,0],[12,12],[0,12]],closed:true,selected:null,plane:'XY'};
context.window.sketchPolygonAction=action=>{
  edits.push(JSON.parse(JSON.stringify(action)));
  if(action.type==='select'){profile.activeContour=action.contour;profile.selected=action.index;profile.points=profile.contours[action.contour];}
  if(action.type==='move')profile.contours[action.contour][action.index]=Array.from(action.point);
  return true;
};
gesture('start',3,3);gesture('move',4,4);gesture('end',4,4);
assert.equal(edits[0].type,'select');assert.equal(edits[0].contour,1);assert.equal(edits[0].index,0);
assert.equal(edits.at(-1).contour,1);assert.deepEqual(profile.contours[1][0],[4,4]);
// Closing or appending routes to the active contour.
profile={...profile,contours:[profile.contours[0],[[3,3],[6,3],[6,6]]],closedContours:[true,false],activeContour:1,points:[[3,3],[6,3],[6,6]],closed:false};
gesture('start',3,3);gesture('end',3,3);
assert.deepEqual(edits.at(-1),{type:'close',contour:1});
// A sampled arc point is not a control handle and must not be selectable.
const curveCalls=[];
profile={shape:'polygon',contours:[[[0,0],[4,2],[8,0]]],handles:[[[0,0],[8,0]]],
  closedContours:[false],activeContour:0,points:[[0,0],[8,0]],closed:false,selected:null,plane:'XY'};
context.window.sketchPolygonAction=action=>{curveCalls.push(JSON.parse(JSON.stringify(action)));return true;};
gesture('start',4,2);gesture('end',4,2);
assert.deepEqual(curveCalls.at(-1),{type:'append',contour:0,point:[4,2]});
gesture('start',8,0);gesture('move',9,1);gesture('end',9,1);
assert.equal(curveCalls.at(-1).type,'move');assert.equal(curveCalls.at(-1).index,1);
// A single arc can close with a straight chord between its two handles.
gesture('start',0,0);gesture('end',0,0);
assert.deepEqual(curveCalls.at(-1),{type:'close',contour:0});
// Curve creation appends even to a closed contour and snaps to exact handles.
profile={...profile,closedContours:[true],closed:true,drawingCurve:'arc',pendingPoint:[4,2]};
let countBefore=curveCalls.length;
gesture('start',.2,.1);gesture('end',.2,.1);
assert.deepEqual(curveCalls.at(-1),{type:'append',contour:0,point:[0,0]});
assert.equal(curveCalls.length,countBefore+1);
// Dragging a handle while placing a curve never moves an existing point.
countBefore=curveCalls.length;gesture('start',0,0);gesture('move',5,5);gesture('end',5,5);
assert.equal(curveCalls.length,countBefore);
profile={...profile,drawingCurve:'circle'};
gesture('start',20,10);gesture('end',20,10);
assert.deepEqual(curveCalls.at(-1),{type:'append',contour:0,point:[20,10]});
// Two- and three-pick tools append even over old handles or closed contours.
for(const tool of ['rectangle','slot']){
  profile={...profile,drawingCurve:tool,toolPicks:[[10,10]],closedContours:[true],closed:true};
  countBefore=curveCalls.length;
  gesture('start',0,0);gesture('end',0,0);
  assert.deepEqual(curveCalls.at(-1),{type:'append',contour:0,point:[0,0]});
  assert.equal(curveCalls.length,countBefore+1);
  gesture('start',0,0);gesture('move',4,4);gesture('end',4,4);
  assert.equal(curveCalls.length,countBefore+1);
}
// Grid rounds free points but a nearby existing vertex wins even off-grid.
context.window.sketchGridPoint=(point,step)=>step?point.map(v=>Math.sign(v)*Math.round(Math.abs(v)/step)*step):point;
profile={shape:'polygon',contours:[[[1.23,1.37],[8,0],[8,8]]],handles:[[[1.23,1.37],[8,0],[8,8]]],
  closedContours:[false],activeContour:0,points:[[1.23,1.37],[8,0],[8,8]],closed:false,selected:null,plane:'XY',gridStep:1,drawingCurve:'arc'};
curveCalls.length=0;gesture('start',1.25,1.35);gesture('end',1.25,1.35);
assert.deepEqual(curveCalls.at(-1),{type:'append',contour:0,point:[1.23,1.37]});
gesture('start',3.3,-4.7);gesture('end',3.3,-4.7);
assert.deepEqual(curveCalls.at(-1),{type:'append',contour:0,point:[3,-5]});
// Dragging a different handle snaps to the existing off-grid point first.
profile={...profile,drawingCurve:null,closedContours:[true],closed:true};
gesture('start',8,8);gesture('move',1.25,1.35);gesture('end',1.25,1.35);
assert.deepEqual(curveCalls.at(-1),{type:'move',contour:0,index:2,point:[1.23,1.37]});
// Legacy profiles snap the mouse center and endpoint, without affecting numeric entry.
profile={shape:'rectangle',center:[0,0],size:[10,8],radius:0,gridStep:.5};calls.length=0;
gesture('start',2.24,2.24);gesture('end',5.26,4.76);
assert.deepEqual(Array.from(calls[0].center),[2,2]);
assert.deepEqual(Array.from(calls.at(-1).size),[7,6]);

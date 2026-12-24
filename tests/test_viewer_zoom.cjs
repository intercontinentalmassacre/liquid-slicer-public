const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');

// Drive the viewer's wheel handler with a non-square HiDPI viewport. Flush frames
// explicitly so the burst exercises multiple deltas against one displayed frame.
const rect={left:210,top:50,width:860.375,height:620.25};
const stageHandlers={};
const captureHandlers={};
const stage={addEventListener(event,fn,options){(options===true?captureHandlers:stageHandlers)[event]=fn;}};
const ctx={setTransform(){},clearRect(){}};
const canvasHandlers={};
let capture;
const canvas={
  clientWidth:Math.round(rect.width),clientHeight:Math.round(rect.height),parentElement:stage,
  getBoundingClientRect:()=>rect,getContext:type=>type==='2d'?ctx:null,
  closest:()=>null,addEventListener(type,fn){canvasHandlers[type]=fn;},focus(){},
  setPointerCapture(id){capture=id;},releasePointerCapture(){capture=null;},hasPointerCapture(id){return capture===id;},
};
let frame;
let now=0;
const motion={matches:true};
const views={};
function viewButton(id){
  return {setAttribute(name,value){if(name==='aria-pressed')views[id]=value;}};
}
const sandbox={
  document:{getElementById:id=>({plate:{},iso:viewButton('iso'),under:viewButton('under')})[id]??null},
  window:{addEventListener(){},devicePixelRatio:2},
  requestAnimationFrame(fn){frame=fn;return 1;},
  performance:{now:()=>now},
  matchMedia:q=>q.includes('reduced-motion')?motion:{addEventListener(){}},ResizeObserver:class{observe(){}},
  drawLiquidBed(){},
};
const source=['plate-world','viewer'].map(name=>fs.readFileSync(require.resolve('../desktop/'+name+'.js'),'utf8')).join('\n');
const viewer=vm.runInNewContext(source+'\nmeshEditor',sandbox)(canvas);
let tools,dragging=false;
viewer.attachTableTools(api=>{tools=api;return {draw(){},dragging:()=>dragging};});
function wheel(x,y,delta,target=canvas,deltaMode=0){
  let consumed=false;
  stageHandlers.wheel({target,deltaY:delta,deltaMode,clientX:rect.left+x,clientY:rect.top+y,
                       preventDefault(){consumed=true;}});
  return consumed;
}
const probes=[[0,0,0],[7,-4,8],[0,3,-10]];
const project=()=>probes.map(p=>Array.from(tools.project(p)).slice(0,2));
function near(a,b){assert.ok(Math.abs(a-b)<1e-7,a+' != '+b);}
function anchored(before,after,x,y,factor){
  before.forEach(([u,v],i)=>{
    near(after[i][0],x+(u-x)*factor);near(after[i][1],y+(v-y)*factor);
  });
}

viewer.fitBed();frame();
assert.deepEqual(views,{iso:'false',under:'false'});
const before=project(),x=106,y=460;
const gizmo={closest:selector=>selector==='#gizmo'};
for(let i=0;i<4;i++)assert.ok(wheel(x,y,-2,gizmo,1));
frame();anchored(before,project(),x,y,Math.exp(4*2*16*.0015));
wheel(x,y,128);frame();anchored(before,project(),x,y,1);
wheel(x,y,-1e5);frame();anchored(before,project(),x,y,12);
const max=project();
wheel(700,100,-100);frame();anchored(max,project(),700,100,1);
dragging=true;wheel(x,y,100);frame();anchored(max,project(),x,y,1);
dragging=false;assert.equal(wheel(x,y,100,{closest:()=>null}),false);
viewer.fitBed();frame();anchored(before,project(),x,y,1);

// Middle drag translates every depth by exactly the same CSS pixels. Lost
// capture ends it immediately and a later pointerup cannot move the camera.
function pointer(x,y,target=canvas){
  return {target,isPrimary:true,pointerId:17,button:1,clientX:rect.left+x,clientY:rect.top+y,preventDefault(){}};
}
function translated(initial,dx,dy){
  project().forEach(([x,y],i)=>{near(x,initial[i][0]+dx);near(y,initial[i][1]+dy);});
}
for(const bottom of [false,true]){
  viewer.view(bottom);frame();wheel(320,150,-270);frame();
  assert.deepEqual(views,{iso:String(!bottom),under:String(bottom)});
  const initial=project();
  stageHandlers.pointerdown(pointer(300,170,gizmo));
  canvas.onpointermove(pointer(302,171));frame();translated(initial,0,0);
  canvas.onpointermove(pointer(330,141));frame();translated(initial,30,-29);
  canvas.onpointerup(pointer(350,135));frame();translated(initial,50,-35);
  assert.equal(capture,null);
  stageHandlers.pointerdown(pointer(350,135));
  canvasHandlers.pointercancel(pointer(350,135));
  canvas.onpointermove(pointer(384,120));canvas.onpointerup(pointer(384,120));frame();
  translated(initial,50,-35);
  assert.deepEqual(views,{iso:String(!bottom),under:String(bottom)});
}
viewer.view(false);frame();
stageHandlers.pointerdown({...pointer(300,170),button:2});
canvas.onpointermove(pointer(350,190));frame();
assert.deepEqual(views,{iso:'false',under:'false'});

// On the normal-motion path, advance a deterministic clock and sample actual projections.
canvasHandlers.pointercancel(pointer(350,190));
viewer.view(false);frame();
const iso=project();
viewer.view(true);frame();
const underside=project();
viewer.view(false);frame();
motion.matches=false;
viewer.view(true);frame();
assert.deepEqual(project(),iso);
now+=150;frame();
const halfway=project();
assert.notDeepEqual(halfway,iso);assert.notDeepEqual(halfway,underside);
viewer.view(false);frame();assert.deepEqual(project(),halfway);
now+=350;frame();assert.deepEqual(project(),iso);

viewer.view(true);now+=105;frame();
captureHandlers.pointerdown(pointer(300,170));
const stopped=project();
now+=400;frame();assert.deepEqual(project(),stopped);
viewer.view(true);now+=100;frame();
wheel(430,310,50);frame();
const zoomed=project();
now+=400;frame();assert.deepEqual(project(),zoomed);
viewer.view(true);now+=350;frame();assert.deepEqual(project(),underside);

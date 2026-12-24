// Synthetic original/difference masks, no browser, printer or production job.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const nodes=new Map(),timers=new Map(),listeners={};
let nextTimer=0;
function node(id){
  if(nodes.has(id))return nodes.get(id);
  const classes=new Set(),n={hidden:false,complete:true,naturalWidth:3,naturalHeight:1,
    clientWidth:600,clientHeight:400,style:{},value:'128',width:0,height:0,
    setAttribute(k,v){this[k]=v;},toggleAttribute(k,v){this[k]=v;},removeAttribute(k){delete this[k];},
    classList:{toggle(k,v){v?classes.add(k):classes.delete(k);},contains(k){return classes.has(k);}},
    focus(){},getBoundingClientRect(){return {left:parseFloat(this.style.left)||0,top:parseFloat(this.style.top)||0,width:parseFloat(this.style.width)||600,height:parseFloat(this.style.height)||400};},
    querySelector(){return node('line');},querySelectorAll(){return [node('a'),node('b')];},
    getContext(){return {
      drawImage(image,x=0,y=0){n.pixels=new Uint8ClampedArray(image.pixels.slice((y*image.naturalWidth+x)*4,(y*image.naturalWidth+x+1)*4));},
      getImageData(x,y,w,h){return {data:new Uint8ClampedArray(n.pixels.slice((y*n.width+x)*4,(y*n.width+x+w*h)*4))};},
      putImageData(image){n.pixels=new Uint8ClampedArray(image.data);},
    };}};
  nodes.set(id,n);return n;
}
const images=[];
class MaskImage{
  constructor(){images.push(this);this.complete=false;this.naturalWidth=3;this.naturalHeight=1;}
  set src(value){this.url=value;}
  load(values){this.pixels=new Uint8ClampedArray(values.flatMap(v=>[v,v,v,255]));this.complete=true;this.onload?.();}
}
const posted=[];
const context=vm.createContext({get:node,Image:MaskImage,
  document:{hidden:false,createElement(){return node('offscreen'+nodes.size);},addEventListener(k,f){listeners[k]=f;}},
  setTimeout(f){const id=++nextTimer;timers.set(id,f);return id;},clearTimeout(id){timers.delete(id);},
  mm:new Intl.NumberFormat('ru',{maximumFractionDigits:2}),layerGeometry:null,
  syncLayerNavigation(){},showingLayers:true,layerToken:'job-a',layerCount:3,displayedLayer:1,waitingLayer:false,exportingLayer:false,
  compareLayers:true,desiredLayer:1,displayedDifference:true,
  selectedCup(){return null;},focusCupOnLoad:false,
  selectedIsland(){return null;},boundsRanges:[],focusIslandOnLoad:false,
  post(m){posted.push(m);},drawIslandMarker(){},ResizeObserver:class{observe(){}},MutationObserver:class{observe(){}},
});
const source=fs.readFileSync(require('node:path').join(__dirname,'../desktop/workspace.js'),'utf8');
const run=s=>vm.runInContext(s,context);
run(source.slice(source.indexOf("const viewport=get('maskViewport')")));
run(source.slice(source.indexOf('function requestLayer('),source.indexOf("get('compareLayers').onclick=")));
run('drawMask();loadMaskInspection("original-not-comparison");setPixelPicking(true)');
images.at(-1).load([0,127,255]);
const inspect=x=>run(`inspectMaskPixel({clientX:mask.getBoundingClientRect().left+mask.getBoundingClientRect().width*${x}/3,clientY:mask.getBoundingClientRect().top+mask.getBoundingClientRect().height*.5})`);
inspect(1.5);
assert.match(node('maskPixelInfo').textContent,/X 1 · Y 0 · 127\/255/);
// Source coordinates survive zoom and pan; right/bottom boundaries are outside.
run('zoomMask(3);panX=0.5;drawMask()');inspect(1.5);
assert.match(node('maskPixelInfo').textContent,/X 1 · Y 0 · 127\/255/);
inspect(3);assert.equal(node('maskPixelInfo').textContent,'Вне исходной маски');
// Binary rendering is requested from the codec, never a full RGBA JS buffer.
assert.equal(run('sourceCanvas.width'),1);assert.equal(run('sourceCanvas.height'),1);
run("get('binaryMaskToggle').onclick()");
assert.equal(run('compareLayers'),false);assert.equal(posted.at(-1).difference,false);
assert.equal(posted.at(-1).threshold,128);
for(const threshold of [0,127,128,255]){
  run('waitingLayer=false');node('binaryThreshold').value=threshold;run('renderBinaryMask()');
  assert.equal(posted.at(-1).threshold,threshold);
}
run('waitingLayer=false;loadMaskInspection("original-not-binary")');images.at(-1).load([0,127,255]);
inspect(1.5);assert.match(node('maskPixelInfo').textContent,/127\/255/);
assert.equal(run('sourceCanvas.width'),1);
run('setBinaryMask(false)');
assert.equal(run('maskThreshold()'),null);
// A decoded current image drives one timer and one selected-layer request.
run('waitingLayer=false;loadMaskInspection("layer1")');images.at(-1).load([0,127,255]);
run("toggleLayerPlayback()");assert.equal(timers.size,1);
run('scheduleLayerPlayback()');assert.equal(timers.size,1);
const fire=()=>{const [id,fn]=timers.entries().next().value;timers.delete(id);fn();};
fire();assert.equal(posted.at(-1).index,1);assert.equal(timers.size,0);
run('scheduleLayerPlayback()');assert.equal(timers.size,0); // still waiting, no prefetch
run('waitingLayer=false;displayedLayer=2;loadMaskInspection("layer2")');images.at(-1).load([0,127,255]);
assert.equal(timers.size,1);
run("toggleLayerPlayback()");assert.equal(timers.size,0);
run("toggleLayerPlayback();showingLayers=false");fire();assert.equal(run('playingLayers'),false);
run("showingLayers=true;toggleLayerPlayback();layerToken='new-job'");fire();assert.equal(run('playingLayers'),false);
run("toggleLayerPlayback();document.hidden=true");listeners.visibilitychange();assert.equal(timers.size,0);
run('document.hidden=false;displayedLayer=3;playingLayers=true;scheduleLayerPlayback()');
assert.equal(run('playingLayers'),false);assert.equal(timers.size,0);
// Stale decoding cannot recreate a cleared image or start playback.
run('loadMaskInspection("stale")');const stale=images.at(-1),oldCallback=stale.onload;
run('clearMaskInspection()');oldCallback();assert.equal(run('sourceMask'),null);
assert.equal(run('sourceCanvas'),null);

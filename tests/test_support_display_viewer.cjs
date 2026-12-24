const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=['plate-world','surface-normals','viewer'].map(name=>
  fs.readFileSync(require.resolve('../desktop/'+name+'.js'),'utf8')).join('\n');

const canvas={
  parentElement:{addEventListener(){}},
  getBoundingClientRect:()=>({left:0,top:0,width:96,height:96}),
  getContext:type=>type==='2d'?ctx:null,
  addEventListener(){},closest:()=>null,
};
let image,frame,geometryChanges=0;
const ctx={
  setTransform(){},save(){},restore(){},fillRect(){},clearRect(){},
  createImageData:(width,height)=>({width,height,data:new Uint8ClampedArray(width*height*4)}),
  putImageData(value){image=value;},
};
const sandbox={
  document:{getElementById:()=>null},
  window:{devicePixelRatio:1,addEventListener(){}},
  requestAnimationFrame(fn){frame=fn;return 1;},
  matchMedia:()=>({matches:true,addEventListener(){}}),ResizeObserver:class{observe(){}},
  cavityField:()=>null,parts:[],performance:{now:()=>0},
};
const {meshEditor,supportTopMesh,validSupportTopRanges}=vm.runInNewContext(
  source+'\n({meshEditor,supportTopMesh,validSupportTopRanges})',sandbox);

const supportFaces=new Uint32Array(15).map((_,i)=>i);
const normals=new Float32Array(45).map((_,i)=>i);
const ranges=[[0,1,2,2],[3,4]];
const selected=supportTopMesh({faces:supportFaces,normals,topRanges:ranges});
assert.ok(validSupportTopRanges(ranges,4,5));
assert.ok(!validSupportTopRanges([[0,1,2,3]],4,5));
assert.deepEqual(Array.from(selected.faces),[0,1,2,6,7,8,9,10,11]);
assert.deepEqual(Array.from(selected.normals),[...normals.slice(0,9),...normals.slice(18,36)]);

const viewer=meshEditor(canvas,()=>geometryChanges++);
let tools;
viewer.attachTableTools(api=>{tools=api;return {draw(){},dragging(){return false;}};});
const triangle=(x,z)=>[x-1,-1,z, x+1,-1,z, x,1,z];
const model=new Float32Array([...triangle(0,0),-2,-2,-1, 2,-2,-1, 0,2,-1,...triangle(4,0)]);
const modelFaces=new Uint32Array([0,1,2,3,4,5,6,7,8]);
const contact=[0,.25,.5], visibleContact=[2,.25,.5], routedMarks=[contact,visibleContact];
const support=new Float32Array([...triangle(-4,-2),...triangle(-4,-3),...triangle(4,-2),...triangle(6,-2),...triangle(-6,-2)]);
viewer.load(model,modelFaces,'object',[10,2,1],routedMarks);
viewer.setSupports(support,supportFaces,[],true,[[[4,0,-2],[4,0,-1]]],routedMarks,
  {topRanges:ranges,exteriorFaces:4});
viewer.view(true);
frame();
assert.ok(viewer.hasSupportDisplayModes);
assert.ok(viewer.hasVisibleSupportStems);
const projection=Array.from(tools.project([1,0,0]));
const amber=()=>Array.from(image.data).filter((value,i)=>i%4===0 && value===255 &&
  image.data[i+1]===179 && image.data[i+2]===56).length;
const orange=()=>Array.from(image.data).filter((value,i)=>i%4===0 && value>image.data[i+2]+40).length;
const fullPixels=orange();
viewer.setSupportDisplayMode('tops');frame();
assert.deepEqual(Array.from(tools.project([1,0,0])),projection);
assert.ok(orange()>0 && orange()<fullPixels);
assert.equal(viewer.hasVisibleSupportStems,false);
assert.equal(viewer.pickSupportStem(48,48,()=>1),-1);

viewer.setSupportDisplayMode('contacts');frame();
assert.deepEqual(Array.from(tools.project([1,0,0])),projection);
assert.ok(amber()>0);
const visiblePixels=amber();
viewer.hideFaces([[1,2]]);frame();
assert.ok(amber()>visiblePixels);
viewer.hideFaces([]);frame();
viewer.setSection(-.5);frame();
assert.equal(amber(),0);
viewer.setSection(null);frame();
viewer.setResin('#123abc',true);frame();
assert.equal(amber(),visiblePixels);
viewer.hideFaces([[2,3]]);frame();
assert.equal(amber(),0);
viewer.hideFaces([]);frame();
viewer.toggleSupports();frame();
assert.equal(orange(),0);
viewer.toggleSupports();frame();
assert.equal(amber(),visiblePixels);

viewer.setSupports(support,supportFaces,[],true,[],routedMarks);frame();
assert.equal(viewer.hasSupportDisplayModes,false);
assert.equal(orange(),fullPixels);
viewer.setSupports(support,supportFaces,[],true,[],[],{topRanges:[],exteriorFaces:0});frame();
assert.equal(viewer.hasSupportDisplayModes,false);
assert.equal(orange(),fullPixels);
assert.equal(viewer.supportDisplayMode,'contacts');
assert.equal(geometryChanges,0);

// A visible contact keeps the whole circle when the owning face tilts.
viewer.load(new Float32Array([-8,-6,0, 8,-6,0, 0,10,0]),new Uint32Array([0,1,2]),'tilted',[16,16,1]);
viewer.setSupports(support,supportFaces,[[0,.3125,.375]],true,[],undefined,{topRanges:ranges,exteriorFaces:4});
viewer.view(true);frame();
const underside=amber();
viewer.view(false);frame();
assert.ok(underside>=25 && Math.abs(amber()-underside)<=5,`visible core pixels bottom ${underside}, tilted ${amber()}`);

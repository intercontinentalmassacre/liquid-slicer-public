const fs=require('fs'),assert=require('assert');
function renderer(s,xyz,faces,w=900,h=650,resinRGB=[156,214,212],resinOpacity=1,modelFaces=faces,overhangs=false,bottom=false,sectionZ=null,hollowMesh=null){
 const lighting=s.slice(0,s.indexOf('const cavityWidthMm'));
 const block=s.slice(s.indexOf('  let projected,softwareImage'),s.indexOf('  let shadow=null'));
 return new Function('xyz','faces','w','h','resinRGB','resinOpacity','modelFaces','overhangs','bottom','sectionZ','hollowMesh',lighting+`
 const world={mesh:null},canvas={width:w,height:h},viewWidth=w,viewHeight=h, camera=[0,0,0],centerZ=0;
 const xAxis=[1,0,0],yAxis=[0,bottom?-1:1,0],zAxis=[0,0,bottom?-1:1],sx=1,sy=1;
 const modelNormals=new Float32Array(faces.length*3).fill(.577350269), modelCavity=null;
 const editing=false,editNormals=null,highlight=null,renderSupport={normals:modelNormals},plate=true,manual=false,drain=false,supportRegion=null;
 const renderSupportContacts=null,showEditableSupportMarks=()=>manual;
 const lightBasis=()=>[xAxis,yAxis,zAxis],tableLightDirection=()=>[0,0,1];
 const ctx={createImageData:(w,h)=>({width:w,height:h,data:new Uint8ClampedArray(w*h*4)}),putImageData(){}};
 `+block+`;return ()=>{software();return softwareImage.data};`)(xyz,faces,w,h,resinRGB,resinOpacity,modelFaces,overhangs,bottom,sectionZ,hollowMesh);
}
function scene(n,sliver){const xyz=new Float32Array(n*9),faces=new Uint32Array(n*3);let rand=123;function r(){rand=(Math.imul(rand,1664525)+1013904223)|0;return (rand>>>0)/4294967296;}for(let i=0;i<n;i++){const x=r()*3-1.5,y=r()*3-1.5,z=r();const dx=sliver?.7:.018,dy=sliver?.002:.018;xyz.set([x,y,z,x+dx,y+dx,z,x+dx+dy,y+dx-dy,z],i*9);faces.set([i*3,i*3+1,i*3+2],i*3);}return [xyz,faces];}
const source=fs.readFileSync(require.resolve('../desktop/viewer.js'),'utf8');
// A sloped facet crosses Z=0. The lower part keeps its exact material pixels.
const slope=new Float32Array([-1,-1,-1, 1,-1,1, 0,1,0]),one=new Uint32Array([0,1,2]);
const whole=renderer(source,slope,one,32,32)();
const sliced=renderer(source,slope,one,32,32,[156,214,212],1,one,false,false,0)();
for(let y=0;y<32;y++)for(let x=0;x<32;x++){
  const i=4*(y*32+x);
  assert.deepEqual(sliced.slice(i,i+4),x<16?whole.slice(i,i+4):new Uint8ClampedArray(4));
}
const start=source.indexOf('      // Clip rows against barycentric half planes');
const end=source.indexOf('        const dx=x+.5-ax',start);
const reference=source.slice(0,start)+'      for(let y=top;y<=bottom;y++)for(let x=left;x<=right;x++){\n'+source.slice(end).replace('        }\n      }\n    }\n    drawSoftwareSupportContacts','      }\n    }\n    drawSoftwareSupportContacts');
for(const thin of [false,true]){
 const args=scene(2000,thin);
 assert.deepStrictEqual(renderer(source,...args,200,150)(),renderer(reference,...args,200,150)());
}
console.log('Software row clipping: dense and thin triangle pixels match full bounding-box reference');
// Two overlapping triangles share a silhouette. Check the nearest layer and opaque supports.
const vertices=new Float32Array([-1,-1,1, 1,-1,1, 0,1,1, -1,-1,0, 1,-1,0, 0,1,0]);
const triangles=new Uint32Array([0,1,2,3,4,5]);
function centerPixel(faces,color,opacity,modelFaces){
  return Array.from(renderer(source,vertices,faces,8,8,color,opacity,modelFaces)().slice(144,148));
}
const blue=[30,55,220], model=triangles.subarray(0,3);
const opaque=centerPixel(model,blue,1,model);
for(const bottom of [false,true]){
  const rgba=renderer(source,vertices,model,8,8,blue,1,model,true,bottom)().slice(144,148);
  assert.equal(rgba[0]>rgba[2],bottom);
}
assert.ok(opaque[2]>opaque[1] && opaque[1]>opaque[0]);
const clear=centerPixel(model,blue,.46,model);
assert.ok(clear[3]>0 && clear[3]<255 && clear[2]>clear[0]);
assert.deepEqual(centerPixel(triangles,blue,.46,triangles),clear);
const supports=centerPixel(triangles,blue,1,triangles.subarray(0,0));
const overSupport=centerPixel(triangles,blue,.46,model);
assert.equal(overSupport[3],255);
for(let ch=0;ch<3;ch++)assert.ok(Math.abs(overSupport[ch]-(clear[ch]*clear[3]/255+supports[ch]*(1-clear[3]/255)))<=1);
const supportInFront=new Uint32Array([3,4,5,0,1,2]);
assert.deepEqual(centerPixel(supportInFront,blue,.46,supportInFront.subarray(0,3)),supports);
// The preparation overlay reveals infill only through its owning shell.
const latticePixel=ranges=>Array.from(renderer(source,vertices,triangles,8,8,blue,1,model,false,false,null,{lattice:{ranges}})().slice(144,148));
assert.deepEqual(latticePixel([[3,6]]),opaque);
assert.notDeepEqual(latticePixel([[0,3]]),opaque);
// Optional reproducible hot-loop benchmark; no timing assertions on shared hosts.
if(process.argv.includes('--benchmark')){
  for(const [name,count,thin] of [['dense',150000,false],['thin',15000,true]]){
    const args=scene(count,thin);
    for(const [label,code] of [['bbox',reference],['row spans',source]]){
      const draw=renderer(code,...args);
      draw();draw();
      const start=performance.now();
      for(let i=0;i<3;i++)draw();
      console.log(`${name}: ${label} ${((performance.now()-start)/3).toFixed(1)} ms/frame`);
    }
  }
}

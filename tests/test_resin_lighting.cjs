const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../desktop/viewer.js'),'utf8');
const {resinLighting:cpu,resinTableHalf:halfDirection}=vm.runInNewContext(source+'\n({resinLighting,resinTableHalf})');
const dot=(a,b)=>a.reduce((sum,x,i)=>sum+x*b[i],0);
const normalize=a=>a.map(x=>x/Math.hypot(...a));
// Independent scalar reference for the GLSL studio lighting equation.
function reference(n){
  const key=dot(n,normalize([-.6,.7,.4])),fill=dot(n,normalize([.8,-.1,.6]));
  const band=Math.max(0,1-7*dot(n,[.8,0,-.6])**2-1.15*(n[1]-.22)**2);
  return [.43+.42*Math.max(0,(key+.25)/1.25)+.11*Math.max(0,(fill+.5)/1.5)+.05*(n[1]*.5+.5),
    .115*Math.pow(Math.max(0,dot(n,normalize([-.6,.7,1.4]))),8)
      +.16*band**2*Math.max(0,dot(n,[.6,0,.8]))
      +.052*Math.pow(1-Math.max(0,n[2]),3)*(.35+.65*Math.max(0,key))];
}
let maxError=0,minLight=Infinity,maxLight=-Infinity,maxShine=0;
// Sample camera-space hemispheres, barycentric interpolation and flipped winding.
for(let i=0;i<2000;i++){
  const a=i*.131,b=i*.073;
  const normals=[normalize([Math.cos(a),Math.sin(a),.2+Math.abs(Math.cos(b))]),
    normalize([Math.cos(a+.3),Math.sin(a+.3),.3+Math.abs(Math.cos(b))]),
    normalize([Math.cos(a-.2),Math.sin(a-.2),.1+Math.abs(Math.cos(b))])];
  const u=.23,v=.41;
  const n=normalize([0,1,2].map(j=>(1-u-v)*normals[0][j]+u*normals[1][j]+v*normals[2][j]));
  const expected=reference(n);
  const actual=cpu(...n,[]);actual[1]/=255;
  for(let j=0;j<2;j++)maxError=Math.max(maxError,Math.abs(expected[j]-actual[j]));
  minLight=Math.min(minLight,actual[0]);maxLight=Math.max(maxLight,actual[0]);maxShine=Math.max(maxShine,actual[1]);

}
assert.ok(maxError<1e-12);
assert.ok(minLight>.45 && maxLight<1.03 && maxShine<.18);
// The softbox stays visible along a curved graphite wall, including above its equator.
for(const height of [0,.35]){
  const [,acrossBand]=cpu(.6,height,.8,[]),[,outsideBand]=cpu(0,height,1,[]);
  assert.ok(acrossBand-outsideBand>15);
}
console.log({samples:2000,maxError,minLight,maxLight,maxShine});

const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
for(let i=0;i<360;i++){
  const az=i*.09,polar=-1.4+i/359*2.8,sa=Math.sin(az),ca=Math.cos(az),sp=Math.sin(polar),cp=Math.cos(polar);
  const axes=[[-sa,ca,0],[-ca*sp,-sa*sp,cp],[ca*cp,sa*cp,sp]];
  const normal=normalize([.3,.5,.8]);
  const b=normalize(cross(normal,[1,0,0])),c=cross(normal,b);
  const den=dot(b,axes[0])*(-dot(c,axes[1]))-(-dot(b,axes[1]))*dot(c,axes[0]);
  const view=axes.map(row=>dot(row,normal));
  if(Math.abs(den)<1e-10)continue;
  // Canvas Y points down; GL front-facing uses Y pointing up.
  assert.equal(den<0,view[2]>0);
  const oriented=view.map(x=>x*(den<0?1:-1));
  const reversed=view.map(x=>-x*(-den<0?1:-1));
  oriented.forEach((x,j)=>assert.ok(Math.abs(x-reversed[j])<1e-12));
  assert.ok(oriented[2]>=0);
}
console.log('360 camera rotations: Canvas winding, GL front-facing and reversed faces agree');

// Rotate the camera around a stable table-space light. Compare the CPU result
// with the independent shader equation on interpolated and reversed normals.
const table=normalize([-.8,-.45,1]);
let minDetail=Infinity,maxDetail=-Infinity,maxDetailError=0;
for(let i=0;i<720;i++){
  const az=i*Math.PI/360,polar=.42;
  const axes=[[-Math.sin(az),Math.cos(az),0],
    [-Math.cos(az)*Math.sin(polar),-Math.sin(az)*Math.sin(polar),Math.cos(polar)],
    [Math.cos(az)*Math.cos(polar),Math.sin(az)*Math.cos(polar),Math.sin(polar)]];
  const direction=axes.map(row=>dot(row,table));
  const n=normalize([.12*Math.sin(i*.1),.18*Math.cos(i*.07),1]);
  const half=halfDirection(direction);
  const actual=cpu(...n,[],direction,half),studio=reference(n);
  const expected=[studio[0]+.09*Math.max(0,dot(n,direction)),
    studio[1]+.025*Math.pow(Math.max(0,dot(n,normalize([direction[0],direction[1],direction[2]+1]))),10)];
  maxDetailError=Math.max(maxDetailError,Math.abs(actual[0]-expected[0]),Math.abs(actual[1]/255-expected[1]));
  assert.ok(actual[0]>=studio[0]-1e-12 && actual[1]/255>=studio[1]-1e-12,'table light must keep shadows open');
  // A camera-facing patch now changes brightness during azimuth rotation.
  const patch=cpu(0,0,1,[],direction,half);
  minDetail=Math.min(minDetail,patch[0]+patch[1]/255);
  maxDetail=Math.max(maxDetail,patch[0]+patch[1]/255);
}
assert.ok(maxDetailError<1e-12);
assert.ok(maxDetail-minDetail>.06,'table light must visibly change smooth detail with camera azimuth');
assert.ok(cpu(0,0,1,[],[0,0,-1],halfDirection([0,0,-1])).every(Number.isFinite));
assert.match(source,/uniform vec3 tableLight/);
assert.match(source,/gl\.uniform3fv\(tableLight,tableLightDirection\(\)\)/);
assert.match(source,/lit,tableLight,tableHalf,shellOpacity\)/);
console.log({tableLightRotations:720,maxDetailError,azimuthContrast:maxDetail-minDetail});

// Half-vector normalization belongs to frame preparation, never pixel shading.
const pixelLighting=source.slice(source.indexOf('function resinLighting('),source.indexOf('const subtractSceneVectors'));
assert.doesNotMatch(pixelLighting,/Math\.(?:hypot|pow)\(/);
const clear=vm.runInNewContext(source+'\nclearResinLighting');
const direction=[0,1,0],half=halfDirection(direction);
const front=clearSample(0,0,1),rim=clearSample(1,0,0),strip=clearSample(.6,0,.8);
function clearSample(x,y,z){
  const out=[];clear(x,y,z,out,direction,half,.46);return out;
}
assert.ok(front[2]<.4 && rim[2]>.9,'grazing edges reflect while the centre transmits');
assert.ok(strip[1]*strip[2]>front[1]*front[2]+120,'panel reflection survives transparent compositing');

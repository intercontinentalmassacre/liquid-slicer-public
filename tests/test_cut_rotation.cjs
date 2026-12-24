const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const context=vm.createContext({});
vm.runInContext(fs.readFileSync(require.resolve('../desktop/cut-tool.js'),'utf8'),context);
const {cutBasis,rotateCutPlane}=context;

function position(state,[u,v]){
  const basis=cutBasis(state.tilt,state.azimuth);
  return basis.n.map((n,i)=>n*state.offset+basis.u[i]*u+basis.v[i]*v);
}
function checkVector(actual,expected){
  for(let i=0;i<3;i++)assert.ok(Math.abs(actual[i]-expected[i])<1e-8,
    'coordinate '+i+' actual '+actual[i]+' expected '+expected[i]);
}
const pins=[[3,-1],[-2,4]];
for(const [tilt,azimuth] of [[0,35],[90,0],[180,-40],[43,72]]){
  const start={tilt,azimuth,offset:4,centers:pins};
  start.pivot=position(start,[1,-2]);
  for(const [axis,quarterTurn] of [
    [0,([x,y,z])=>[x,-z,y]],[1,([x,y,z])=>[z,y,-x]],[2,([x,y,z])=>[-y,x,z]]
  ]){
    const result=rotateCutPlane(start,axis,Math.PI/2);
    checkVector(cutBasis(result.tilt,result.azimuth).n,quarterTurn(cutBasis(tilt,azimuth).n));
    pins.forEach((pin,i)=>{
      const relative=position(start,pin).map((x,k)=>x-start.pivot[k]);
      const expected=quarterTurn(relative).map((x,k)=>x+start.pivot[k]);
      checkVector(position(result,result.centers[i]),expected);
    });
  }
}

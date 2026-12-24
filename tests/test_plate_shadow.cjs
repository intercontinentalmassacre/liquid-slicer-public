const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const mapShadow=vm.runInNewContext(fs.readFileSync(require.resolve('../desktop/plate-shadow.js'),'utf8')+'\nplateShadowMap');

function ring(z,dx=0,reverse=false){
  const xy=[[-5,-5],[5,-5],[5,5],[-5,5],[-2,-2],[2,-2],[2,2],[-2,2]];
  const faces=[];
  for(let i=0;i<4;i++){
    const j=(i+1)%4;
    faces.push(i,j,i+4,j,j+4,i+4);
  }
  if(reverse)faces.reverse();
  return mapShadow(xy.flatMap(([x,y])=>[x+dx,y,z]),faces,faces.length,0);
}
function at(map,x,y){
  const i=Math.floor((x-map.left)*map.scale),j=Math.floor((y-map.bottom)*map.scale);
  return i<0||j<0||i>=map.width||j>=map.height?0:map.alpha[j*map.width+i];
}
const contact=ring(0),raised=ring(8);
assert.equal(at(contact,0,0),0);
assert.equal(at(contact,4,0),255);
assert.equal(at(contact,5.8,0),0);
assert.ok(at(raised,4+3.2,1.28)<at(contact,4,0));
assert.ok(at(raised,5.8+3.2,1.28)>0);
assert.deepEqual(ring(0,12,true).alpha,contact.alpha);
assert.equal(ring(0,12).left-contact.left,12);
assert.equal(mapShadow([],[],0,0),null);

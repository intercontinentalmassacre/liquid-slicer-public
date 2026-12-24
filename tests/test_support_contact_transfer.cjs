const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');

const source=['plate-world','surface-normals','surface-cavity','viewer'].map(name=>
  fs.readFileSync(require.resolve('../desktop/'+name+'.js'),'utf8')).join('\n');
const sandbox={
  document:{getElementById:()=>null},
  window:{addEventListener(){}},
  matchMedia:()=>({addEventListener(){}}),
  requestAnimationFrame:()=>1,
  ResizeObserver:class{observe(){}},
};
const meshEditor=vm.runInNewContext(source+'\nmeshEditor',sandbox);
const canvas={parentElement:{addEventListener(){}},addEventListener(){},getContext:()=>null};
const manual=[[0,.2,.3,.5,1,.6,.1,2]];
const branch={kind:'branch',source:[0,.1,.6],target:[0,.2,.3],targetAt:.5};
const generated=[[0,.2,.3],[0,.3,.4]];
const expected=[...manual,generated[1]];
const plain=value=>JSON.parse(JSON.stringify(value));

for(const transfer of ['edit','island']){
  const history=[];
  const viewer=meshEditor(canvas,()=>{},(points,drains,token,previousMode,links)=>{
    history.push(plain({points,token,previousMode,links}));
  });
  const vertices=new Float32Array([0,0,0,1,0,0,0,1,0]),faces=new Uint32Array([0,1,2]);
  viewer.load(vertices,faces,'test-model',[1,1,0],manual,[],[branch]);
  viewer.mode('auto');
  assert.equal(viewer.beginContactEdit(),false);
  assert.deepEqual(history,[]);
  if(transfer==='edit'){
    viewer.setSupports(vertices,faces,generated);
    assert.equal(viewer.beginContactEdit(),true);
  }else{
    viewer.setSlicedContacts(generated);
    viewer.addIslandContact('auto');
  }
  assert.deepEqual(plain(viewer.points),expected);
  assert.deepEqual(plain(viewer.supportLinks),[branch]);
  assert.deepEqual(history,[{points:manual,token:'test-model',previousMode:'auto',links:[branch]}]);
}

const last=[0,.3,.4];
const brace={kind:'brace',source:branch.target,target:last,sourceAt:.4,targetAt:.6};
const history=[];
const viewer=meshEditor(canvas,()=>{},(points,drains,token,previousMode,links)=>{
  history.push(plain({points,links}));
});
const vertices=new Float32Array([0,0,0,1,0,0,0,1,0]),faces=new Uint32Array([0,1,2]);
viewer.load(vertices,faces,'test-model',[1,1,0],[...manual,last],[],[branch,brace]);
viewer.mode('manual');
assert.equal(viewer.beginContactEdit(),true);
sandbox.controls=()=>{};
viewer.selectContact(1);
viewer.toggleContactMove();
assert.equal(viewer.movingContact,true);
viewer.undo();
assert.equal(viewer.movingContact,false);
assert.equal(viewer.selectedContact,0);
assert.deepEqual(plain(viewer.points),manual);
assert.deepEqual(plain(viewer.supportLinks),[branch]);
assert.deepEqual(history,[{points:[...manual,last],links:[branch,brace]}]);

const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=['plate-world','surface-normals','viewer'].map(name=>
  fs.readFileSync(require.resolve('../desktop/'+name+'.js'),'utf8')).join('\n');

const canvas={
  parentElement:{addEventListener(){}},
  getBoundingClientRect:()=>({left:0,top:0,width:96,height:96}),
  getContext:()=>null,
  addEventListener(){},closest:()=>null,
};
let controls=0,changes=0;
const history=[];
const sandbox={
  document:{getElementById:()=>null},
  window:{devicePixelRatio:1,addEventListener(){}},
  requestAnimationFrame:()=>1,
  matchMedia:()=>({matches:true,addEventListener(){}}),ResizeObserver:class{observe(){}},
  cavityField:()=>null,controls:()=>controls++,parts:[],
};
const meshEditor=vm.runInNewContext(source+'\nmeshEditor',sandbox);
const plain=value=>JSON.parse(JSON.stringify(value));
const viewer=meshEditor(canvas,()=>changes++,(points,drains,token,previousMode,links)=>{
  history.push({points:plain(points),drains:plain(drains),token,previousMode,links:plain(links)});
});
const triangle=x=>[x-1,-1,0,x+1,-1,0,x,1,0];
const model=new Float32Array([0,2,4,6].flatMap(triangle));
const faces=new Uint32Array(model.length/3).map((_,i)=>i);
const a=[0,.25,.5,.4,2,.8,.2,3,.9];
const b=[1,.25,.5];
const c=[2,.25,.5,.7];
const d=[3,.25,.5,0,0,0,0,0,1.3];
const anchors=[a,b,c,d].map(mark=>mark.slice(0,3));
const [anchorA,anchorB,anchorC,anchorD]=anchors;
const brace=(source,target)=>({kind:'brace',source,target,sourceAt:.4,targetAt:.6});
const branch=(source,target)=>({kind:'branch',source,target,targetAt:.6});
const dToC=brace(anchorD,anchorC),aToC=branch(anchorA,anchorC);
const links=[brace(anchorA,anchorC),branch(anchorC,anchorB),dToC,aToC];
const points=[a,b,c,d],drains=[[1,.1,.2,0,0,-1]];
viewer.load(model,faces,'model',[8,2,1],points,drains,links);
viewer.mode('manual');
assert.equal(viewer.beginContactEdit(),true);
viewer.selectContact(2);
assert.equal(viewer.setContactBatch(true),true);
assert.deepEqual(plain(viewer.selectedContacts),[]);
assert.equal(viewer.deleteContact(),false);
assert.equal(viewer.setSelectedContactTip(.6),false);
assert.equal(viewer.selectContacts([0,0,1,-1,6]),true);
assert.equal(viewer.selectContacts([0,1]),false);
assert.equal(viewer.selectContacts([1,1,2],'toggle'),true);
assert.equal(viewer.selectContacts([1],'add'),true);
assert.equal(viewer.selectContacts([2],'remove'),true);
assert.deepEqual(plain(viewer.selectedContacts),[0,1]);
assert.equal(history.length,0);
assert.equal(changes,0);
assert.ok(controls>0);

assert.equal(viewer.setSelectedContactTip(NaN),false);
assert.equal(viewer.setSelectedContactTip(1),false);
assert.equal(viewer.setSelectedContactTip(.6),true);
assert.equal(changes,1);
assert.equal(history.length,1);
assert.deepEqual(history[0],{points,drains,token:'model',previousMode:undefined,links});
assert.deepEqual(plain(viewer.points),[[0,.25,.5,.6,2,.8,.2,3,.9],[1,.25,.5,.6],c,d]);
assert.equal(viewer.points[2],c);
assert.equal(viewer.supportLinks,links);
assert.equal(viewer.drains,drains);
assert.deepEqual(plain(viewer.selectedContacts),[0,1]);
assert.equal(viewer.setSelectedContactTip(.6),false);
assert.equal(viewer.setSelectedContactTip(undefined),true);
assert.deepEqual(plain(viewer.points),[[0,.25,.5,0,2,.8,.2,3,.9],b,c,d]);
assert.equal(viewer.setSelectedContactTip(undefined),false);
assert.equal(changes,2);
assert.equal(history.length,2);

assert.equal(viewer.deleteSelectedContacts(),true);
assert.equal(changes,3);
assert.equal(history.length,3);
assert.deepEqual(history.at(-1).links,links);
assert.deepEqual(plain(viewer.points),[c,d]);
assert.deepEqual(plain(viewer.supportLinks),[dToC,aToC]);
assert.equal(viewer.supportLinks[0],dToC);
assert.ok(viewer.contactBatch);
assert.deepEqual(plain(viewer.selectedContacts),[]);
assert.equal(viewer.deleteSelectedContacts(),false);
assert.equal(viewer.setContactBatch(false),true);
assert.equal(viewer.selectedContact,0);
assert.equal(viewer.setContactTip(.8),true);
assert.deepEqual(plain(viewer.points[0]),[2,.25,.5,.8]);

const beforeDelete=history[2];
viewer.load(model,faces,'model',[8,2,1],beforeDelete.points,beforeDelete.drains,beforeDelete.links);
assert.equal(viewer.editingContacts,false);
assert.deepEqual(plain(viewer.selectedContacts),[]);
assert.deepEqual(plain(viewer.supportLinks),links);
viewer.beginContactEdit();
viewer.setContactBatch(true);
viewer.hideFaces([[3,4]]);
viewer.selectAllContacts();
assert.deepEqual(plain(viewer.selectedContacts),[0,1,2]);
assert.equal(viewer.selectContacts([3],'add'),false);
viewer.hideFaces([[2,4]]);
assert.deepEqual(plain(viewer.selectedContacts),[0,1]);
viewer.setSection(0);
assert.deepEqual(plain(viewer.selectedContacts),[]);
assert.equal(viewer.selectAllContacts(),false);
viewer.setSection(null);
viewer.hideFaces([]);
viewer.selectAllContacts();
assert.equal(viewer.deleteContact(),true);
assert.equal(viewer.points.length,0);
assert.equal(viewer.editingContacts,false);
assert.equal(viewer.contactBatch,false);
assert.equal(viewer.selectedContact,-1);

// A connection stays attached while another contact at the same anchor remains.
viewer.load(model,faces,'duplicate',[8,2,1],[a,a.slice(),c],[],[brace(anchorA,anchorC)]);
viewer.beginContactEdit();
viewer.setContactBatch(true);
viewer.selectContacts([0]);
assert.equal(viewer.deleteSelectedContacts(),true);
assert.equal(viewer.supportLinks.length,1);
viewer.selectContacts([0]);
assert.equal(viewer.deleteSelectedContacts(),true);
assert.equal(viewer.supportLinks.length,0);

viewer.load(model,faces,'auto-model',[8,2,1],[d],drains,[]);
viewer.mode('auto');
viewer.setSlicedContacts([anchorA,anchorB,anchorD]);
const beforeAuto=history.length;
assert.equal(viewer.beginContactEdit(),true);
assert.equal(history.length,beforeAuto+1);
assert.equal(history.at(-1).previousMode,'auto');
assert.deepEqual(history.at(-1).points,[d]);
assert.deepEqual(plain(viewer.points),[d,anchorA,anchorB]);
viewer.mode('manual');
viewer.setContactBatch(true);
viewer.selectContacts([0,2]);
assert.equal(viewer.setSelectedContactTip(.8),true);
assert.deepEqual(plain(viewer.points),[[3,.25,.5,.8,0,0,0,0,1.3],anchorA,[1,.25,.5,.8]]);
assert.equal(history.length,beforeAuto+2);
assert.equal(history.at(-1).previousMode,undefined);
viewer.lockPlate(true);
assert.equal(viewer.contactBatch,false);
assert.deepEqual(plain(viewer.selectedContacts),[]);
assert.equal(viewer.beginContactEdit(),false);

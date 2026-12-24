const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const elements=new Map(),actions=[],keyHandlers={};
function get(id){
  if(!elements.has(id))elements.set(id,{
    attributes:{},value:'',selectedIndex:-1,
    setAttribute(name,value){this.attributes[name]=value;},
    replaceChildren(...options){this.options=options;},
    addEventListener(){},focus(){},getBoundingClientRect:()=>({width:100,height:100})
  });
  return elements.get(id);
}
const viewer={
  token:'model',supportStems:[[[10,0,0],[10,0,10]],[[40,0,0],[40,0,10]]],points:[[0,.25,.4],[1,.2,.3]],
  supportLinks:[],knownAutoContacts:true,
  supportLinkProjection:p=>[p[0],p[2],p[1]],pickSupportLinkSurface:(x,y)=>y===15?[2,.2,.3]:null,supportLinkLocation:()=>[25,0,15],
  viewSupportStems(){},showLinkOverlay:lines=>actions.push(['overlay',lines]),
  addSupportLink(link){this.supportLinks=[...this.supportLinks,link];return true;},
  removeSupportLink(index){this.supportLinks=this.supportLinks.filter((_,i)=>i!==index);},
  regionContactBase(){return this.points;},
};
const window={addEventListener:(name,fn)=>{keyHandlers[name]=fn;}};
const sandbox={window,get,viewer,selectedParts:new Set(['model']),tableTools:{orbit:()=>window.supportConnectionTools.close()},
  status:message=>actions.push(['status',message]),prepare:command=>actions.push(['prepare',command]),
  edit:(...args)=>actions.push(args),Option:function(label,value){Object.assign(this,{label,value});}};
get('mode').value='manual';get('supportStyle').value='pillar';get('mirrorContactAxis').value='1';
vm.runInNewContext(fs.readFileSync(require.resolve('../desktop/support-connection-tools.js'),'utf8'),sandbox);
const tools=window.supportConnectionTools;
tools.sync(false);
assert.equal(get('buildBranch').disabled,false);
get('buildBranch').onclick();
assert.equal(get('confirmSupportLink').disabled,true);
tools.pick(25,15);
tools.pick(10,5);
assert.equal(get('confirmSupportLink').disabled,false);
const draft=actions.at(-1)[1].at(-1);
assert.deepEqual(draft.start,[25,0,15]);
assert.equal(draft.end[2],5);
get('confirmSupportLink').onclick();
assert.equal(tools.picking,false);
assert.deepEqual(actions.at(-1),['prepare','preview']);
const plain=value=>JSON.parse(JSON.stringify(value));
assert.deepEqual(plain(viewer.supportLinks[0]),{kind:'branch',source:[2,.2,.3],target:[0,.25,.4],targetAt:.5});
tools.sync(false);
get('buildBrace').onclick();
tools.pick(10,4);
tools.pick(10,8);
assert.equal(get('confirmSupportLink').disabled,true);
tools.pick(40,6);
get('confirmSupportLink').onclick();
assert.deepEqual(plain(viewer.supportLinks[1]),{kind:'brace',source:[0,.25,.4],target:[1,.2,.3],sourceAt:.4,targetAt:.6});
tools.sync(false);
get('mirrorContacts').onclick();
assert.deepEqual(plain(actions.at(-1)),['mirror_supports',{axis:1,generatedPoints:[]}]);
get('supportLinkIndex').selectedIndex=0;
get('removeSupportLink').onclick();
assert.equal(viewer.supportLinks[0].kind,'brace');

const found={normal:[.8,.6,0],offset:4};
sandbox.parts=[{id:'model'}];
viewer.showSymmetryPlane=(part,plane)=>actions.push(['plane',part?.id,plane]);
get('mirrorSupportPanel').open=true;
get('findSymmetryPlanes').onclick();
assert.deepEqual(plain(actions.at(-1)),['find_symmetry_planes',{token:'model'}]);
tools.receivePlanes({symmetryToken:'stale',symmetryPart:'model',symmetryPlanes:[found]});
assert.equal(get('mirrorContactAxis').value,'1');
tools.receivePlanes({symmetryToken:'model',symmetryPart:'model',symmetryPlanes:[found]});
assert.equal(get('mirrorContactAxis').value,'2');
assert.deepEqual(plain(actions.at(-1)),['plane','model',found]);
get('mirrorContacts').onclick();
assert.deepEqual(plain(actions.at(-1)),['mirror_supports',{plane:found,generatedPoints:[]}]);

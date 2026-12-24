const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../desktop/settings.js'),'utf8');
const start=source.indexOf('function desktopJobSettings(){');
const braceFields=source.match(/^const braceKeys=.*;$/m);
const routeFields=source.match(/^const routeKeys=.*;$/m);
assert.ok(start>=0 && braceFields && routeFields);
let print,material,focus;
const context=vm.createContext({desktopJobProfile:()=>material,presetRow:()=>({...print}),
  materialOverrides:{owHeadWidth:'headWidth'},get:id=>id,
  revealPresetField:(kind,field)=>{focus=[kind,field];}});
const settings=vm.runInContext([braceFields[0],routeFields[0],source.slice(start),'desktopJobSettings'].join('\n'),context);
function job(mode,style,width,override=null){
  print={mode,supportStyle:style,headWidth:width,diameter:.4,pillarDiameter:1};
  material={owHeadWidth:override};focus=null;
  return settings();
}
for(const width of [0,.005,.01]){
  assert.throws(()=>job('manual','tree',width),/длина наконечника.*0,01/);
  assert.deepEqual(focus,['prints','headWidth']);
}
assert.throws(()=>job('auto','tree',1,0),/длина наконечника.*0,01/);
assert.deepEqual(focus,['resins','owHeadWidth']);
assert.equal(job('manual','tree',.02).support.headWidth,.02);
assert.equal(job('auto','tree',0,.5).support.headWidth,.5);
assert.equal(job('auto','tree',null).support.headWidth,undefined);
assert.equal(job('manual','pillar',0).support.headWidth,0);
assert.equal(job('none','tree',0).support.headWidth,undefined);

job('manual','pillar',1);
const braces={braceDiameter:.7,braceStartHeight:2,braceXyInterval:7,braceZInterval:6};
Object.assign(print,{bracing:1},braces);
const {support}=settings();
for(const [key,value] of Object.entries(braces))assert.equal(support[key],value);
print.mode='none';
for(const key of Object.keys(braces))assert.equal(settings().support[key],undefined);

job('manual','pillar',1);
Object.assign(print,{supportClearance:.25,maxTipOffset:3.1});
assert.equal(settings().support.supportClearance,.25);
assert.equal(settings().support.maxTipOffset,3.1);
print.supportStyle='tree';
assert.equal(settings().support.supportClearance,undefined);
print.mode='auto';
print.supportPasses=[{supportStyle:'pillar',target:'islands'}];
assert.equal(settings().support.supportClearance,.25);
assert.equal(settings().support.maxTipOffset,3.1);

const viewer=fs.readFileSync(require.resolve('../desktop/viewer.js'),'utf8');
const helpers=vm.runInNewContext(viewer.slice(viewer.indexOf('function supportMarkWithOverrides'),
  viewer.indexOf('function meshEditor'))+'\n({supportMarkWithOverrides,supportStemIndexAt})');
const override=(...args)=>Array.from(helpers.supportMarkWithOverrides(...args));
const anchor=[20,.2,.3],lower=[3,.6,.1,2],shaft=2.5;
assert.deepEqual(override(anchor,undefined,null,shaft),[...anchor,0,0,0,0,0,shaft]);
assert.deepEqual(override(anchor,.5,lower,shaft),[...anchor,.5,...lower,shaft]);
assert.deepEqual(override(anchor,.5,lower,0),[...anchor,.5,...lower]);
assert.deepEqual(override(anchor,0,null,0),anchor);
const stems=[[[0,0,1],[0,0,5]],null,[[1,1,1],[1,1,7]]];
const pick=(point,radii=[1,1,2])=>helpers.supportStemIndexAt(point,stems,i=>radii[i]*2);
assert.equal(pick([.995,0,3]),0);
assert.equal(pick([.98,1,3]),-1);
assert.equal(pick([3,1,4]),2);
assert.equal(pick([1,0,5.1]),-1);
assert.equal(pick([1,0,3],[NaN,1,2]),-1);

const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../desktop/sketch-dimension-input.js'),'utf8');
const fields=new Map();
function get(id){
  if(!fields.has(id))fields.set(id,{events:{},style:{},hidden:true,
    addEventListener(name,fn){this.events[name]=fn;},setAttribute(){},select(){},focus(){},
    parentElement:{clientWidth:500,clientHeight:250},offsetWidth:120,offsetHeight:36});
  return fields.get(id);
}
let value=20, baseline;
const sent=[];
const window={addEventListener(){},sketchDimensionEditor:{
  begin(){baseline=value;return value;},
  input(n){if(n<1)return 'Слишком мало';value=n;return null;},
  finish(accept){if(!accept)value=baseline;}
}};
vm.runInNewContext(source,{get,window,document:{addEventListener(){}},
  viewer:{canEditSketchDimension:t=>t.revision===1},post:data=>sent.push(data)});
const target={kind:'width',revision:1}, field=get('sketchDimensionValue');
const error=get('sketchDimensionError'),panel=get('sketchDimensionField');
const type=text=>{field.value=text;field.events.input();};
const key=key=>field.events.keydown({key,preventDefault(){},stopPropagation(){}});
window.openSketchDimension(target,[20,10]);
assert.equal(panel.hidden,false);
type('12,5');assert.equal(value,12.5);
for(const invalid of ['0','12,,','NaN','']){
  type(invalid);key('Enter');
  assert.equal(value,12.5);assert.equal(error.hidden,false);assert.equal(panel.hidden,false);
}
key('Escape');assert.equal(value,20);assert.equal(panel.hidden,true);
window.openSketchDimension(target,[20,10]);type('14.5');key('Enter');assert.equal(value,14.5);
const native=(session,action,text)=>window.sketchDimensionInteraction({session,action,target,text});
native(1,'begin');assert.equal(sent.at(-1).value,14.5);
native(1,'input','2');native(1,'cancel');assert.equal(value,14.5);
native(2,'begin');native(1,'accept','400');assert.equal(value,14.5);
native(2,'input','15,25');native(2,'accept','15,25');assert.equal(value,15.25);
window.openSketchDimension({...target,revision:0},[20,10]);assert.equal(panel.hidden,true);
const angle={kind:'angle',index:0,revision:1};
window.openSketchDimension(angle,[40,20]);assert.equal(get('sketchDimensionUnit').textContent,'°');
type('62,5');key('Enter');assert.equal(value,62.5);
window.sketchDimensionInteraction({session:3,action:'begin',target:angle});
assert.equal(sent.at(-1).unit,'°');
window.sketchDimensionInteraction({session:3,action:'input',text:'73,25'});
window.sketchDimensionInteraction({session:3,action:'cancel'});
assert.equal(value,62.5);

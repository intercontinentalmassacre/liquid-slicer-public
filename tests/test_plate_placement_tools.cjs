const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../desktop/workspace.js'),'utf8');
const start=source.indexOf('// Selection placement and units:');
const end=source.indexOf('// End selection placement and units.',start);
assert.ok(start>=0 && end>start);
const fields=new Map();
const get=id=>{if(!fields.has(id))fields.set(id,{value:'inch_to_mm'});return fields.get(id);};
const calls=[];
let preserves=0;
vm.runInNewContext(source.slice(start,end),{get,edit:(...args)=>calls.push(args),tableTools:{preserveCamera:()=>preserves++}});
for(const [id,cmd] of [['centerSelection','center_selection'],['dropSelection','drop_selection'],['fitSelection','fit_selection']]){
  get(id).onclick();assert.equal(calls.at(-1)[0],cmd);
}
for(const direction of ['inch_to_mm','mm_to_inch']){
  get('unitDirection').value=direction;get('convertUnits').onclick();
  assert.equal(calls.at(-1)[0],'convert_units');assert.equal(calls.at(-1)[1].direction,direction);
}
assert.equal(preserves,5);
const controls=source.slice(source.indexOf('function desktopControls(){'),source.indexOf('function edit('));
assert.match(controls,/\['centerSelection','dropSelection','fitSelection','unitDirection','convertUnits'\]\)get\(id\).disabled=locked\|\|empty\|\|!selectedParts.size\|\|fieldEdits\|\|transforming\|\|showingLayers/);
const html=fs.readFileSync(require.resolve('../desktop/layout.html'),'utf8');
const details=html.match(/<details\b[^>]*\bid="modelPlacement"[^>]*>([\s\S]*?)<\/details>/)[1];
for(const id of ['centerSelection','dropSelection','fitSelection','unitDirection','convertUnits']){
  assert.ok(details.includes('id="'+id+'"'));
}

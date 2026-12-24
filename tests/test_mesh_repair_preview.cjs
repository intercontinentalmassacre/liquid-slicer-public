// Exercise the repair controls used by the desktop workspace.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const source=fs.readFileSync(require.resolve('../desktop/workspace.js'),'utf8');
const layout=fs.readFileSync(require.resolve('../desktop/layout.html'),'utf8');
assert.match(layout,/<select id="repairMode"[^>]*>[^]*?<option value="advanced">Расширенный<\/option>[^]*?<\/select>/);
assert.match(layout,/<select id="repairMode"[^>]*>[^]*?<option value="all-holes">Закрыть все отверстия<\/option>[^]*?<\/select>/);
assert.match(layout,/<select id="repairMode"[^>]*>[^]*?<option value="coated-outer-surface">Наружная оболочка<\/option>[^]*?<\/select>/);
assert.match(layout,/<p id="coatedRepairHelp"[^>]*>[^<]*заполняет замкнутые внутренние полости/);
const start=source.indexOf('let repairEdges=[];');
const end=source.indexOf('// Selection placement',start);
const receive=source.split('\n').filter(line=>line.includes('if(m.repairPreviewRequest===') || line.includes('if(m.repairReport &&'));
const selectStart=source.indexOf('function selectParts(ids){');
const selectEnd=source.indexOf('  selectedParts=next;',selectStart);
assert.ok(start>=0 && end>start && receive.length===2 && selectStart>=0 && selectEnd>selectStart);
const tags=new Map(['previewRepair','repairPreviewReport','toggleRepairEdges','repairResult','repairReport','repairMode','repair','model','coatedRepairHelp']
  .map(id=>[id,{disabled:false,hidden:true,setAttribute(){},removeAttribute(){}}]));
const button=tags.get('previewRepair'),report=tags.get('repairPreviewReport');
const mode=tags.get('repairMode'),applied=tags.get('repairReport');
const posts=[],edits=[],highlights=[];
const state={
  get:id=>tags.get(id),
  layoutPending:false,controls:()=>{},post:message=>posts.push(message),
  edit:(cmd,options)=>edits.push({cmd,...options}),
  viewer:{token:'scene-1',points:[[0,.1,.2]],drains:[[0,.3,.4]],supportLinks:[],showRepairEdges:edges=>highlights.push(edges)},
  selectedParts:new Set(['a','b']),selectionWithGroups:ids=>new Set(ids)
};
vm.createContext(state);
vm.runInContext(source.slice(start,end)+'\nfunction receive(m){'+receive.join('\n')+'\n}'
  +source.slice(selectStart,selectEnd)+'  selectedParts=next;\n}',state);
tags.get('model').value='model-1';
mode.value='all-holes';
button.onclick();
assert.equal(state.layoutPending,true);
assert.match(report.textContent,/Расчёт/);
const first=posts[0];
assert.deepEqual(JSON.parse(JSON.stringify(first)),{
  cmd:'preview_repair',token:'scene-1',selection:['a','b'],repairPreviewRequest:1,repairMode:'all-holes'
});
state.receive({repairPreviewRequest:first.repairPreviewRequest,repairPreviewScene:'other-scene',repairPreview:'stale'});
assert.match(report.textContent,/Расчёт/);
state.receive({repairPreviewRequest:first.repairPreviewRequest,repairPreviewScene:'scene-1',repairPreview:'forecast'});
assert.equal(report.textContent,'forecast');
assert.equal(report.hidden,false);
mode.value='advanced';
mode.onchange();
state.receive({repairPreviewRequest:first.repairPreviewRequest,repairPreviewScene:'scene-1',repairPreview:'stale'});
assert.equal(report.hidden,true);
assert.equal(report.textContent,'');

mode.value='all-holes';
mode.onchange();
tags.get('repair').onclick();
const edit=edits[0];
assert.equal(edit.cmd,'repair');
assert.equal(edit.repairMode,'all-holes');
assert.equal(edit.token,'scene-1');
const result={repairApplyRequest:edit.repairApplyRequest,repairReport:'repaired',repairEdges:[[2,3]],repairModel:'model-1'};
state.receive(result);
assert.equal(applied.textContent,'repaired');
assert.deepEqual(highlights.at(-1),[[2,3]]);
state.selectParts(['a']);
state.receive(result);
assert.equal(applied.hidden,true);
assert.equal(highlights.at(-1).length,0);

mode.value='coated-outer-surface';
mode.onchange();
assert.equal(tags.get('coatedRepairHelp').hidden,false);
button.onclick();
assert.equal(posts.at(-1).repairMode,'coated-outer-surface');
assert.equal(posts.at(-1).points,state.viewer.points);
assert.equal(posts.at(-1).drains,state.viewer.drains);
assert.equal(posts.at(-1).supportLinks,state.viewer.supportLinks);
tags.get('repair').onclick();
assert.equal(edits.at(-1).repairMode,'coated-outer-surface');
mode.value='auto';
mode.onchange();
assert.equal(tags.get('coatedRepairHelp').hidden,true);

tags.get('repair').onclick();
mode.value='auto';
mode.onchange();
state.receive({...result,repairApplyRequest:edits.at(-1).repairApplyRequest});
assert.equal(applied.hidden,true);
assert.equal(highlights.at(-1).length,0);

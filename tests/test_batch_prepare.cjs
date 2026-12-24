const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const received = [], sent = [], edits = [];
const fields = {
  runBatch: {}, cancelBatch: {hidden: true}, model: {value: 'old'}
};
const job = {
  token:'old-token', device:{model:'mars5'}, mode:'manual', points:[], drains:[], supportLinks:[]
};
const prints = {batchScope:'all', batchMesh:'3mf', batchProject:1, batchAngleX:35};
const window = {canRunBatch:()=>true};
const context = vm.createContext({
  window, host:{onMessage:listener=>received.push(listener)},
  get:id=>fields[id], status:()=>{}, controls:()=>{}, post:m=>sent.push(m),
  edit:(cmd,m)=>{edits.push({cmd,...m}); context.layoutPending=true;},
  desktopJobRequest:()=>job, presetRow:kind=>kind==='prints'?prints:{name:'Material'},
  desktopJobProfile:()=>job.device, invalidateSlice:()=>{context.ready=false;},
  viewer:{token:'old-token', points:[], drains:[], supportLinks:[], setHollowSurface(){}},
  machines:{mars5:{format:'ctb'}}, layoutPending:false, transfer:null, active:false, ready:false
});
vm.runInContext(fs.readFileSync(require.resolve('../desktop/batch-prepare.js'),'utf8'),context);
const notify = message=>received.forEach(listener=>listener(message));

fields.runBatch.onclick();
assert.equal(edits[0].cmd, 'batch_prepare');
assert.equal(edits[0].options.batchAngleX, 35);
assert.equal(fields.cancelBatch.hidden, false);
notify({batchPrepared:true,batchModel:'new',batchReload:true,batchTargets:[0,2],batchErrors:[]});
context.layoutPending=false;
fields.model.value='new';
window.startPreparedBatch();
assert.equal(sent.length, 0, 'the old model token must never start a new batch');
window.loadedPlateModel='new';
context.viewer.token='new-token';
context.viewer.points=[[0,.1,.2]];
window.startPreparedBatch();
assert.equal(sent[0].cmd, 'slice_all');
assert.equal(sent[0].token, 'new-token');
assert.equal(sent[0].batchMesh, '3mf');
assert.deepEqual(sent[0].targets, [0,2]);
assert.deepEqual(sent[0].points, [[0,.1,.2]]);
fields.cancelBatch.onclick();
assert.equal(sent[1].cmd, 'cancel_batch');
assert.equal(fields.cancelBatch.disabled, true);
notify({batchDone:true,done:true,job:'slice_all'});
assert.equal(fields.cancelBatch.hidden, true);

context.active=false;
context.viewer.token=null;
fields.runBatch.onclick();
notify({batchPrepared:true,batchReload:false,batchTargets:[2],batchErrors:['Стол 1']});
assert.equal(sent[2].cmd, 'slice_all');
assert.equal(sent[2].token, null);
assert.deepEqual(sent[2].batchErrors, ['Стол 1']);
console.log('Batch scopes, prepared-scene handoff and cancellation passed');

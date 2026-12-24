const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../desktop/viewer.js'),'utf8');
const {sceneMeasure}=vm.runInNewContext(source+'\n;({sceneMeasure});');
const first={point:[0,0,0],normal:[0,0,-1]};
const second={point:[3,4,12],normal:[0,0,1]};
assert.equal(sceneMeasure('points',first,second).distance,13);
for(const kind of ['point-plane','planes']){
  const result=sceneMeasure(kind,first,second);
  assert.equal(result.distance,12);
  assert.deepEqual(Array.from(result.endpoints[1]),[0,0,12]);
}
assert.equal(sceneMeasure('planes',first,{point:second.point,normal:[1,0,0]}),null);

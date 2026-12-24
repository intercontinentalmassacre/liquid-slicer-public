const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../desktop/viewer.js'),'utf8');
const {sceneDimensions,sceneHoleEdgeDimensions,eskdDimension}=vm.runInNewContext(source+
  '\n;({sceneDimensions,sceneHoleEdgeDimensions,eskdDimension})');
const same=(actual,expected)=>assert.deepEqual(JSON.parse(JSON.stringify(actual)),expected);
const project=([x,y,z])=>[200+x*3-y*2,200-y*3-z*4];

const long=eskdDimension([0,30],[120,30],-12.3456,{offset:-18});
assert.equal(long.text,'12,3456');
same(long.lines[0],[[0,30],[0,8]]);
same(long.arrows.map(a=>a[0]),[[0,12],[120,12]]);
assert.ok(long.arrows[0][1][0]>0 && long.arrows[1][1][0]<120);
assert.ok(long.label[1]<12);
const short=eskdDimension([5,12],[15,12],2);
assert.ok(short.arrows[0][1][0]<5 && short.arrows[1][1][0]>15);
assert.ok(short.label[0]>15);
const vertical=eskdDimension([30,10],[30,150],20);
assert.equal(vertical.angle,-Math.PI/2);
const shelf=eskdDimension([0,0],[20,110],15);
assert.equal(shelf.angle,0);
assert.equal(shelf.lines.at(-1)[0][1],shelf.lines.at(-1)[1][1]);
const radius=eskdDimension([0,0],[100,0],4.5,{radial:true,prefix:'R'});
assert.equal(radius.text,'R4,5');
same(radius.arrows.map(a=>a[0]),[[100,0]]);
assert.ok(eskdDimension([0,0],[100,0],9,{prefix:'⌀'}).label[0]>50);
assert.equal(eskdDimension([0,0],[0,0],10),null);

let dims=sceneDimensions([[10,20,30],[14,26,38]],project,500,500);
same(dims.map(d=>d.text),['4','6','8']);
const shifted=sceneDimensions([[20,30,40],[24,36,48]],project,500,500);
same(shifted.map(d=>d.text),Array.from(dims,d=>d.text));
assert.notDeepEqual(shifted[0].label,dims[0].label);
dims=sceneDimensions([[0,0,0],[0,2,3]],([x,y])=>[200+x,200+y],500,500);
same(dims.map(d=>d.text),['2']);
assert.equal(sceneDimensions(null,project,500,500).length,0);
assert.equal(sceneDimensions([[2,0,0],[1,1,1]],project,500,500).length,0);

const marks=[{token:'t',slot:0,points:[[0,0,9],[10,0,9]]},
             {token:'t',slot:1,points:[[0,0,9],[0,10,9]]}];
dims=sceneHoleEdgeDimensions([3,4,9],marks,'t',project,500,500);
same(dims.map(d=>d.text),['4','3']);
assert.equal(sceneHoleEdgeDimensions([0,0,9],marks,'t',project,500,500).length,0);
assert.equal(sceneHoleEdgeDimensions(null,marks,'t',project,500,500).length,0);
assert.equal(sceneHoleEdgeDimensions([0,0,9],marks,'different',project,500,500).length,0);

const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const context=vm.createContext({});
vm.runInContext(fs.readFileSync(require.resolve('../desktop/cut-tool.js'),'utf8'),context);
const {cutSectionContains,cutPolygonContains}=context;
const {square,hex}=vm.runInContext('cutProfiles',context);

function loop(points){
  return points.map((p,i)=>[p,points[(i+1)%points.length]]);
}
const outer=loop([[0,0],[20,0],[20,20],[0,20]]);
const hole=loop([[5,5],[8,5],[8,8],[5,8]]);
const island=loop([[30,0],[35,0],[35,5],[30,5]]);
const section=[...outer,...hole,...island];
assert.ok(cutSectionContains(section,[2,8],1.5));
assert.ok(cutSectionContains(section,[32,3],1.5));
assert.ok(!cutSectionContains(section,[27,3],1.5));
assert.ok(!cutSectionContains(section,[6,6]));
assert.ok(!cutSectionContains(section,[1.5,8],1.5));
assert.ok(!cutSectionContains(section,[9,9],1.5)); // socket clips a hole's corner
assert.ok(cutSectionContains(section,[9,9],1.4));
assert.ok(cutSectionContains(section,[2,12],1.5));
assert.ok(!cutPolygonContains(section,[2,12],1.5,square.normals)); // a square corner crosses the wall
assert.ok(cutPolygonContains(section,[2,12],1.5,hex.normals));
assert.ok(cutPolygonContains(section,[9,9],1.4,square.normals));
assert.ok(!cutPolygonContains(section,[6.5,9],4,square.normals)); // encloses the hole

// The mask toolbar opens the native range exporter for the active file.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../desktop/workspace.js'),'utf8');
const start=source.indexOf("get('stackTools').onclick");
const button={}, events=[];
const context=vm.createContext({get:()=>button, post:m=>events.push(m.cmd,m.layerToken),
  stopLayerPlayback:()=>events.push('stop'), layerToken:null, layerCount:0});
vm.runInContext(source.slice(start,source.indexOf('function showModelLayer',start)),context);
button.onclick();
context.layerToken='job';
button.onclick();
assert.deepEqual(events,[]);
context.layerCount=5;
button.onclick();
assert.deepEqual(events,['stop','stack_dialog','job']);

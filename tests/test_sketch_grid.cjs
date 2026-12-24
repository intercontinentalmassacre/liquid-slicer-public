const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../desktop/sketch-grid.js'),'utf8');
let saved=null;
function make(savedValue=null){
  saved=savedValue;const listeners={};
  const enabled={checked:false,disabled:false,addEventListener:(type,fn)=>listeners.enabled=fn,dispatchEvent(){listeners.enabled();}};
  const size={value:'1',addEventListener:(type,fn)=>listeners.size=fn};
  const context={window:{},document:{getElementById:id=>id==='sketchGridEnabled'?enabled:size},Event:function(){},
    localStorage:{getItem:()=>saved,setItem:(key,value)=>{saved=value;}}};
  vm.runInNewContext(source,context);return {context,enabled,size,listeners};
}
let {context,enabled,size,listeners}=make();
assert.equal(context.window.sketchGridStep(),0);
assert.deepEqual(Array.from(context.window.sketchGridPoint([.26,-.26],.5)),[.5,-.5]);
assert.deepEqual(Array.from(context.window.sketchGridPoint([.04,-.04],.1)),[0,0]);
assert.deepEqual(Array.from(context.window.sketchGridPoint([1.23,-4.56],0)),[1.23,-4.56]);
size.value='.5';listeners.size();context.window.sketchGridToggle();
assert.equal(enabled.checked,true);assert.equal(context.window.sketchGridStep(),.5);
const restored=make(saved);
assert.equal(restored.context.window.sketchGridStep(),.5);
restored.enabled.disabled=true;restored.context.window.sketchGridToggle();assert.equal(restored.enabled.checked,true);
// Native WebKit cannot rely on storage for about:blank: preferences use the desktop bridge.
const events={},sent=[],nativeEnabled={checked:false,disabled:false,addEventListener:(type,fn)=>events.enabled=fn,dispatchEvent(){events.enabled();}},
  nativeSize={value:'1',addEventListener:(type,fn)=>events.size=fn};
let receive;
const native={window:{webkit:{messageHandlers:{liquid:{}}},liquidDesktop:{onMessage(fn){receive=fn;},postMessage(msg){sent.push(msg);}}},
  document:{getElementById:id=>id==='sketchGridEnabled'?nativeEnabled:nativeSize},Event:function(){},localStorage:{getItem(){throw Error();},setItem(){throw Error();}}};
vm.runInNewContext(source,native);
receive({preferences:{sketchGridEnabled:true,sketchGridSize:2}});
assert.equal(native.window.sketchGridStep(),2);
native.window.sketchGridToggle();
assert.deepEqual(JSON.parse(JSON.stringify(sent.at(-1))),{cmd:'sketch_grid_preferences',enabled:false,size:2});

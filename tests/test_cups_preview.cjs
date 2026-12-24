// Neutral data only; no browser, printer, native window or production job.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const nodes=new Map(),requests=[],messages=[];
function node(){return {hidden:false,value:'',disabled:false,style:{},options:[],children:[],attrs:{},
  replaceChildren(){this.options=[];this.children=[];this.value='';},add(o){this.options.push(o);},
  append(o){this.children.push(o);},setAttribute(k,v){this.attrs[k]=v;},
  toggleAttribute(k,v){if(v)this.attrs[k]='';else delete this.attrs[k];},
  hasAttribute(k){return k in this.attrs;},get childElementCount(){return this.children.length;},
  addEventListener(){}};}
function get(id){if(!nodes.has(id))nodes.set(id,node());return nodes.get(id);}
const context=vm.createContext({get,Intl,Set,Option:function(text,value){this.text=text;this.value=value;},
  MutationObserver:class{observe(){}},document:{createElementNS(){return node();}},
  layerGeometry:{pixels:[100,80]},mask:Object.assign(get('layerMask'),{naturalWidth:100}),
  displayedLayer:3,layerCount:12,layerToken:'neutral',
  resetMask(){},requestLayer(n){requests.push(n);},post(m){messages.push(m);},
  updatePrintStats(){},setupPrintStats(){}});
vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../desktop/islands.js'),'utf8'),context);
const workspace=fs.readFileSync(require('node:path').join(__dirname,'../desktop/workspace.js'),'utf8');
vm.runInContext(workspace.slice(workspace.indexOf('function nominalLayerZ('), workspace.indexOf('function showModelLayer(')),context);
const run=s=>vm.runInContext(s,context);
run('setIslandReport(null);updateCupControls()');
assert.match(get('cupStatus').textContent,/не выполнен/);
assert.equal(get('scanCups').hidden,false);
assert.equal(get('cupList').hidden,true);
get('scanCups').onclick();assert.equal(messages[0].cmd,'scan_cups');assert.equal(messages[0].layerToken,'neutral');
get('scanCups').onclick();assert.equal(messages.length,1);
get('cancelCups').onclick();assert.equal(messages[1].cmd,'cancel_cups');
run(`setIslandReport({cups:{count:4,cups:[
 {id:1,first_sealed_layer:3,first_vent_layer:8,status:'vented',x:2,y:3,width:4,height:5},
 {id:2,first_sealed_layer:4,closed_layer:9,status:'closed',x:3,y:4,width:5,height:6},
 {id:3,first_sealed_layer:5,status:'sealed',x:4,y:5,width:6,height:7},
 {id:4,first_sealed_layer:6,status:'merged',merged_into:1,x:5,y:6,width:7,height:8}
 ]}});updateCupControls()`);
assert.equal(get('cupList').options.length,5);
get('cupList').value='0';get('cupList').onchange();assert.equal(requests.at(-1),3);
assert.match(get('cupDetail').textContent,/слоях 3–7.*со слоя 8/);
get('cupVent').onclick();assert.equal(requests.at(-1),8);
run('rebuildIslandMarkers()');
assert.equal(get('islandMarks').children.length,1);
assert.equal(get('islandMarks').children[0].attrs.class,'cup selected');
assert.equal(get('islandMarks').children[0].attrs.x,2);
run('displayedLayer=8;rebuildIslandMarkers()');assert.equal(get('islandMarks').children.length,0);
get('cupList').value='1';get('cupList').onchange();assert.equal(requests.at(-1),4);
assert.equal(get('cupVent').disabled,false);assert.equal(get('cupVent').textContent,'Закрылась сверху');assert.match(get('cupDetail').textContent,/слое 9.*сверху/);
get('cupVent').onclick();assert.equal(requests.at(-1),9);
get('cupList').value='2';get('cupList').onchange();assert.match(get('cupDetail').textContent,/последнему слою/);
get('cupList').value='3';get('cupList').onchange();get('cupVent').onclick();assert.equal(requests.at(-1),8);
run('layerToken=null');const count=requests.length;get('cupStart').onclick();assert.equal(requests.length,count);
run('setIslandReport({});updateCupControls()');assert.match(get('cupStatus').textContent,/не выполнен/);
assert.equal(get('cupList').hidden,true);assert.equal(get('cupDetail').hidden,true);
assert.equal(get('islandMarks').children.length,0);
run('setIslandReport({cups:{count:0,cups:[]}})');assert.equal(get('cupStatus').textContent,'Присосок не найдено');
assert.equal(get('scanCups').hidden,true);
run('setIslandReport(null)');assert.match(get('cupStatus').textContent,/не выполнен/);
// Unknown merge target and cycles must not imply a clean or vented outcome.
run(`setCupReport({cups:[{id:1,first_sealed_layer:1,status:'merged',merged_into:2},{id:2,first_sealed_layer:2,status:'merged',merged_into:1}]})`);
get('cupList').value='0';run('updateCupControls()');assert.match(get('cupDetail').textContent,/исход недоступен/);
assert.equal(get('cupVent').disabled,true);
console.log('Suction cup layer navigation and discovery markers: OK');

// The encoded mask and the bed use opposite Y directions before the printer mirrors.
const frames=[], pages=[];
Object.assign(context,{layerGeometry:{pixels:[100,80],bed:[50,20],mirror:[true,false],floorZ:0},
  externalLayers:false,ready:true,waitingLayer:false,displayedLayer:2,layerPage(...args){pages.push(args);},setSidebarExpanded(){},
  selectParameterTab(){},setOverhangs(){},controls(){},status(){},viewer:{frameIsland(...args){frames.push(args);}}});
get('view').focus=()=>{};
run('setIslandReport({layers:[{},{sample_z_mm:-1.25}],islands:[{x:20,y:8,width:10,height:4,layer:2,pixels:40}]})');
get('islandList').value='0';get('locateIsland').onclick();
assert.deepEqual(JSON.parse(JSON.stringify(pages.at(-1))),[false,{showSection:true}]);
assert.deepEqual(frames.pop(),[12.5,7.5,-1.25,5,1]);
context.layerGeometry.mirror=[false,true];get('locateIsland').onclick();
assert.deepEqual(frames.pop(),[-12.5,-7.5,-1.25,5,1]);
Object.assign(context.layerGeometry,{floorZ:-2.25,sourceFloorZ:-2.5,nominalScale:.8});
get('locateIsland').onclick();
assert.deepEqual(frames.pop(),[-10,-6,-1.25,4,.8]);
context.externalLayers=true;get('locateIsland').onclick();
assert.equal(frames.length,0);assert.equal(get('locateIsland').hidden,true);

// Full count and bounded retained details are distinct; an old token cannot replace this job.
run('layerToken="current";setCupReport({count:10,cups:[{id:1,first_sealed_layer:3,status:"sealed",x:1,y:1,width:2,height:2}]})');
assert.match(get('cupStatus').textContent,/10.*показано 1/);
context.externalLayers=true;context.ownIslandReport=null;
const start=workspace.indexOf('  if(m.layerToken&&m.layerToken===layerToken){');
const end=workspace.indexOf('    if(m.layerCount){',start);
run('function receiveCupMessage(m){'+workspace.slice(start,end)+'}}');
run('receiveCupMessage({layerToken:"old",layerCups:{count:0,cups:[]},cupAnalysis:"complete"})');
assert.match(get('cupStatus').textContent,/10/);
run('receiveCupMessage({layerToken:"current",layerCups:{count:0,cups:[]},cupAnalysis:"complete"})');
assert.equal(get('cupStatus').textContent,'Присосок не найдено');
run('setCupReport(null);receiveCupMessage({layerToken:"current",cupAnalysis:"error",text:"synthetic failure"})');
assert.match(get('cupStatus').textContent,/Ошибка проверки.*synthetic failure/);
assert.equal(get('scanCups').hidden,false);
run('receiveCupMessage({layerToken:"current",cupAnalysis:"cancelled"})');
assert.equal(get('cupStatus').textContent,'Проверка отменена');

// Neutral raster report; no browser, GTK, production model or printer.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const nodes=new Map(),events=new Map();
function get(id){
  if(!nodes.has(id))nodes.set(id,{
    hidden:false,value:'',style:{},options:[],
    replaceChildren(){this.options=[];this.value='';},
    add(option){this.options.push(option);},
    setAttribute(){},removeAttribute(){},
    addEventListener(event,fn){events.set(id+':'+event,fn);},
  });
  return nodes.get(id);
}
const requests=[];
const context=vm.createContext({
  get,Intl,MutationObserver:class { observe(){} },Option:function(text,value){this.text=text;this.value=value;},
  mask:get('layerMask'),layerGeometry:{bed:[100,100],pixels:[1000,500]},
  displayedLayer:2,layerCount:5,layerToken:'synthetic',
  requestLayer(n){requests.push(n);},resetMask(){},
});
for(const script of ['print-stats','islands']){
  vm.runInContext(fs.readFileSync(require('node:path').join(__dirname,'../desktop/'+script+'.js'),'utf8'),context);
}
const run=code=>vm.runInContext(code,context);
run(`setIslandReport({count:0,islands:[],bounds:[],empty_ranges:[{first:1,last:1},{first:4,last:5}],layers:[
 {pixels:0,width:0,height:0},{pixels:200,width:20,height:15},
 {pixels:200,width:25,height:10},{pixels:0,width:0,height:0},{pixels:0,width:0,height:0}]})`);
// Rectangular pitch: .1 × .2 mm. Area counts pixels, not bounding box.
assert.equal(get('layerAreaInfo').textContent,'Площадь: 4 мм²');
assert.equal(get('layerExtentInfo').textContent,'Габариты: 2 × 3 мм');
assert.equal(get('emptyLayerList').options[0].text,'Пустые слои · 3');
assert.equal(get('emptyLayerList').options[2].text,'Слои 4–5');
get('maximumAreaLayer').onclick();
assert.deepEqual(requests,[2]); // deterministic first maximum on a tie
get('emptyLayerList').value='1';get('emptyLayerList').onchange();
assert.deepEqual(requests,[2,4]);
run('displayedLayer=4;updateLayerAnalysis()');
assert.equal(get('layerAreaInfo').textContent,'Площадь: 0 мм²');
assert.equal(get('layerExtentInfo').textContent,'Габариты: 0 × 0 мм');
assert.equal(get('emptyLayerList').value,'1');
run('layerGeometry=null;updateLayerAnalysis()');
assert.match(get('layerAreaInfo').textContent,/недоступен/);
run('layerCount=0');get('maximumAreaLayer').onclick();
assert.deepEqual(requests,[2,4]); // loading/error state cannot navigate
run('setIslandReport(null)');
for(const id of ['emptyLayerList','maximumAreaLayer','layerAreaInfo','layerExtentInfo'])assert.equal(get(id).hidden,true);
run('setIslandReport({count:0,islands:[],bounds:[]})');
assert.equal(get('maximumAreaLayer').hidden,true); // old reports remain readable
context.layerGeometry={bed:[100,100],pixels:[1000,500],timedMotion:false};
context.layerCount=3;
context.desiredLayer=context.displayedLayer=2;
run(`setIslandReport({layers:[
 {pixels:2,width:2,height:1,elapsed_s:45,resin_ml:.05},
 {pixels:0,width:0,height:0,elapsed_s:50,resin_ml:.05},
 {pixels:5,width:5,height:1,elapsed_s:60,resin_ml:.15}]})`);
assert.equal(get('statsTotal').textContent,'≈ 1 мин · 0,15 мл');
assert.equal(get('statsTime').textContent,'5 с');
assert.equal(get('statsElapsed').textContent,'50 с');
assert.equal(get('statsRemaining').textContent,'Осталось 10 с');
assert.equal(get('statsVolume').textContent,'0 мл');
assert.equal(get('statsUsed').textContent,'0,05 мл');
assert.match(get('statsClockNote').textContent,/наклона/);
get('areaChart').getBoundingClientRect=()=>({left:20,width:100});
get('statsMetric').value='time';get('statsMetric').onchange();
assert.equal(get('chartPeak').textContent,'45 с');
get('areaChart').onpointermove({clientX:119});
assert.equal(get('chartReading').textContent,'№ 3 · 10 с');
assert.equal(context.displayedLayer,2);
get('areaChart').onpointerleave();
assert.equal(get('chartReading').textContent,'№ 2 · 5 с');
get('statsMetric').value='resin';get('statsMetric').onchange();
assert.equal(get('chartPeak').textContent,'0,1 мл');
get('areaChart').onclick({clientX:119});assert.equal(requests.at(-1),3);
get('areaChart').onkeydown({key:'ArrowLeft',preventDefault(){}});assert.equal(requests.at(-1),1);
console.log('Layer analysis and print statistics: OK');
// A material snapshot belongs to this result, including during layer navigation.
context.layerGeometry.material={density_g_ml:1.2,bottle_ml:1000,bottle_cost:2400};
run(`setIslandReport({count:1,islands:[{layer:3,pixels:2}],weak_count:1,
 weak_regions:[{layer:2,pixels:20,supported_pixels:3,x:4,y:5,width:20,height:1}],layers:[
 {pixels:500,width:500,height:1,elapsed_s:10,resin_ml:1},
 {pixels:600,width:600,height:1,elapsed_s:20,resin_ml:2},
 {pixels:100,width:100,height:1,elapsed_s:30,resin_ml:3}]})`);
assert.match(get('statsTotal').textContent,/3,6 г · 7,2 ден\. ед\./);
assert.equal(get('statsLayerMaterial').textContent,'1,2 г · 2,4 ден. ед.');
assert.equal(get('statsUsedMaterial').textContent,'2,4 г · 4,8 ден. ед.');
assert.match(get('statsMaterial').title,/1,2 г\/мл.*2.?400 ден\. ед\. \/ 1.?000 мл/);
assert.equal(get('maximumAreaJumpLayer').textContent,'Макс. скачок: +2 мм² · № 2');
get('maximumAreaJumpLayer').onclick();assert.equal(requests.at(-1),2);
assert.equal(get('islandList').options.length,3);
assert.match(get('islandList').options[2].text,/опора 15 %/);
get('islandList').value='1';
context.displayedLayer=1;
get('islandList').onchange();assert.equal(requests.at(-1),2);
assert.equal(run('selectedIsland().x'),4);
context.layerGeometry.material.bottle_cost=0;
run('displayedLayer=2;setupPrintStats();updatePrintStats()');
assert.match(get('statsMaterial').title,/Цена не задана/);
assert.doesNotMatch(get('statsTotal').textContent,/ден\. ед\./);
assert.equal(get('statsLayerMaterial').textContent,'1,2 г');
assert.equal(get('statsUsedMaterial').textContent,'2,4 г');
run('setIslandReport({layers:[{pixels:50},{pixels:50},{pixels:10}]})');
assert.equal(get('maximumAreaJumpLayer').disabled,true);
assert.equal(get('maximumAreaJumpLayer').textContent,'Положительных скачков нет');
run('setIslandReport(null)');assert.equal(get('maximumAreaJumpLayer').hidden,true);
console.log('Weak support, positive area jumps and material estimates: OK');

run('setIslandReport({layers:[{pixels:0}]})');
assert.equal(get('statsMetric').value,'area');
assert.equal(get('chartPeak').textContent,'0 мм²');
assert.equal(get('statsValues').hidden,true);

// Only a selected, displayed island can be removed. Weak support stays diagnostic.
context.displayedLayer=2;
context.waitingLayer=false;
context.externalLayers=true;
run(`setIslandReport({count:1,islands:[{layer:2,pixels:4,signature:'0123456789abcdef'}],
 weak_count:1,weak_regions:[{layer:2,pixels:8,supported_pixels:1}]})`);
get('islandList').value='0';
run('updateLocateIsland()');
assert.equal(get('removeSelectedIsland').hidden,false);
context.waitingLayer=true;
run('updateLocateIsland()');
assert.equal(get('removeSelectedIsland').hidden,true);
context.waitingLayer=false;
get('islandList').value='1';
run('updateLocateIsland()');
assert.equal(get('removeSelectedIsland').hidden,true);

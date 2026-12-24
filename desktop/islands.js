// Regions are reported in printer pixel coordinates before the mask is scaled to fit.
let islands=[],boundsRanges=[],focusIslandOnLoad=false;
let cups=[],cupReport=null,cupScanning=false,focusCupOnLoad=false;
let layerMetrics=[],emptyLayerRanges=[],maximumAreaJumpLayer=0;
const analysisNumber=new Intl.NumberFormat('ru',{maximumFractionDigits:3});
function analysisPitch(){
  const g=layerGeometry;
  return g?.bed?.length>=2 && g?.pixels?.length>=2 &&
    [...g.bed.slice(0,2),...g.pixels.slice(0,2)].every(v=>Number.isFinite(v)&&v>0)
    ? [g.bed[0]/g.pixels[0],g.bed[1]/g.pixels[1]] : null;
}
function navigateAnalysisLayer(layer){
  if(!layerCount || !layerToken)return;
  get('islandList').value='';focusIslandOnLoad=false;
  resetMask();requestLayer(layer);
}
function updateLayerAnalysis(){
  updatePrintStats();
  const m=layerMetrics[displayedLayer-1],pitch=analysisPitch();
  const area=get('layerAreaInfo'),extent=get('layerExtentInfo');
  area.hidden=extent.hidden=!m || mask.hidden;
  if(!m)return;
  area.textContent='Площадь: '+(pitch?analysisNumber.format(m.pixels*pitch[0]*pitch[1])+' мм²':'размер в мм недоступен');
  extent.textContent='Габариты: '+(pitch?analysisNumber.format(m.width*pitch[0])+' × '+analysisNumber.format(m.height*pitch[1])+' мм':'размер в мм недоступен');
  const selected=emptyLayerRanges.findIndex(r=>r.first<=displayedLayer&&displayedLayer<=r.last);
  get('emptyLayerList').value=selected<0?'':String(selected);
}
function setLayerAnalysis(report){
  layerMetrics=report?.layers??[];emptyLayerRanges=report?.empty_ranges??[];
  const list=get('emptyLayerList');
  list.replaceChildren();list.hidden=!emptyLayerRanges.length;
  if(emptyLayerRanges.length){
    const count=emptyLayerRanges.reduce((sum,r)=>sum+r.last-r.first+1,0);
    list.add(new Option('Пустые слои · '+count,''));
    emptyLayerRanges.forEach((r,i)=>list.add(new Option(r.first===r.last?'Слой '+r.first:'Слои '+r.first+'–'+r.last,String(i))));
  }
  const pitch=analysisPitch();
  maximumAreaJumpLayer=0;
  for(let i=1;i<layerMetrics.length;i++){
    const delta=layerMetrics[i].pixels-layerMetrics[i-1].pixels;
    const best=maximumAreaJumpLayer?layerMetrics[maximumAreaJumpLayer-1].pixels-layerMetrics[maximumAreaJumpLayer-2].pixels:0;
    if(delta>best)maximumAreaJumpLayer=i+1;
  }
  const jump=get('maximumAreaJumpLayer');
  jump.hidden=!layerMetrics.length;
  const delta=maximumAreaJumpLayer?layerMetrics[maximumAreaJumpLayer-1].pixels-layerMetrics[maximumAreaJumpLayer-2].pixels:0;
  jump.disabled=!maximumAreaJumpLayer;
  jump.textContent=maximumAreaJumpLayer?'Макс. скачок: +'+(pitch?analysisNumber.format(delta*pitch[0]*pitch[1])+' мм²':'размер в мм недоступен')+' · № '+maximumAreaJumpLayer:'Положительных скачков нет';
  setupPrintStats();
  updateLayerAnalysis();
}
get('emptyLayerList').onchange=()=>{
  const value=get('emptyLayerList').value;
  if(value!=='')navigateAnalysisLayer(emptyLayerRanges[Number(value)].first);
};
get('maximumAreaJumpLayer').onclick=()=>{if(maximumAreaJumpLayer)navigateAnalysisLayer(maximumAreaJumpLayer);};
const edgeNames=['слева','справа','сверху','снизу'];
function setBoundsReport(ranges){
  boundsRanges=ranges;
  const list=get('boundsList');
  list.replaceChildren();list.hidden=!ranges.length;
  if(!ranges.length)return;
  const count=ranges.reduce((n,r)=>n+r.last-r.first+1,0);
  list.add(new Option('Касание краёв · слоёв '+count,''));
  for(const [i,r] of ranges.entries()){
    const layers=r.first===r.last?'Слой '+r.first:'Слои '+r.first+'–'+r.last;
    const sides=edgeNames.filter((_,k)=>r.sides&(1<<k)).join(', ');
    list.add(new Option(layers+' · '+sides,String(i)));
  }
}
get('boundsList').onchange=()=>{
  const value=get('boundsList').value;
  if(value==='')return;
  get('islandList').value='';focusIslandOnLoad=false;
  resetMask();requestLayer(boundsRanges[Number(value)].first);
};
function selectedIsland(){
  const value=get('islandList').value;
  return value===''?null:islands[Number(value)];
}
function setIslandReport(report){
  get('locateIsland').hidden=true;
  get('removeSelectedIsland').hidden=true;
  islands=[...(report?.islands??[]),...(report?.weak_regions??[])];
  setCupReport(report?.cups);
  setLayerAnalysis(report);
  setBoundsReport(report?.bounds??[]);
  focusIslandOnLoad=false;
  const select=get('islandList');
  select.replaceChildren();
  select.disabled=true;select.hidden=!islands.length;
  get('islandResults').hidden=false;
  get('islandStatus').textContent=report && !islands.length?'Островов и слабых областей не найдено':'';
  get('islandMarks').setAttribute('hidden','');
  get('islandMarks').replaceChildren();
  if(!islands.length)return;
  const count=(report.count??0)+(report.weak_count??0);
  const summary='Острова · '+(report.count??0)+' / слабая опора · '+(report.weak_count??0);
  select.add(new Option(islands.length===count?summary:summary+' (показано '+islands.length+')',''));
  islands.forEach((island,i)=>{
    select.add(new Option((i+1)+'. Слой '+island.layer+' · '+(island.supported_pixels!==undefined?'опора '+analysisNumber.format(100*island.supported_pixels/island.pixels)+' %':'остров')+' · '+island.pixels+' пикс.',String(i)));
  });
}
function rebuildIslandMarkers(){
  const selected=selectedIsland(),marks=get('islandMarks');
  updateLocateIsland();
  marks.replaceChildren();
  if(typeof nativeMaskFrame!=='undefined' && nativeMaskFrame){
    const regions=[];
    const add=(r,kind,active)=>regions.push([r.x,r.y,r.width,r.height,kind,active]);
    for(const r of islands)if(r.layer===displayedLayer)add(r,'island',r===selected);
    const cup=selectedCup();
    for(const r of cups)if(r.first_sealed_layer===displayedLayer)add(r,'cup',r===cup);
    const range=boundsRanges.find(r=>r.first<=displayedLayer && displayedLayer<=r.last);
    post({cmd:'mask_overlay',token:layerToken,serial:nativeMaskFrame,regions,edges:range?.sides || 0});
    return;
  }
  if(!layerGeometry || mask.hidden || !mask.naturalWidth)return;
  marks.setAttribute('viewBox','0 0 '+layerGeometry.pixels.join(' '));
  for(const island of islands){
    if(island.layer!==displayedLayer)continue;
    const rect=document.createElementNS('http://www.w3.org/2000/svg','rect');
    for(const key of ['x','y','width','height'])rect.setAttribute(key,island[key]);
    if(island===selected)rect.setAttribute('class','selected');
    marks.append(rect);
  }
  for(const cup of cups){
    if(cup.first_sealed_layer!==displayedLayer)continue;
    const rect=document.createElementNS('http://www.w3.org/2000/svg','rect');
    for(const key of ['x','y','width','height'])rect.setAttribute(key,cup[key]);
    rect.setAttribute('class','cup'+(cup===selectedCup()?' selected':''));
    const title=document.createElementNS('http://www.w3.org/2000/svg','title');
    title.textContent='Присоска: первый замкнутый слой '+cup.first_sealed_layer;
    rect.append(title);marks.append(rect);
  }
  const range=boundsRanges.find(r=>r.first<=displayedLayer && displayedLayer<=r.last);
  if(range){
    const [w,h]=layerGeometry.pixels;
    const paths=['M0 0 V'+h,'M'+w+' 0 V'+h,'M0 0 H'+w,'M0 '+h+' H'+w];
    const path=document.createElementNS('http://www.w3.org/2000/svg','path');
    path.setAttribute('class','boundary');
    path.setAttribute('d',paths.filter((_,k)=>range.sides&(1<<k)).join(' '));
    marks.append(path);
  }
  marks.toggleAttribute('hidden',!marks.childElementCount);
}
function drawIslandMarker(){
  const marks=get('islandMarks');
  if(marks.hasAttribute('hidden'))return;
  for(const key of ['left','top','width','height'])marks.style[key]=mask.style[key];
}
function frameIsland(){frameAnalysisRegion(selectedIsland());}
function updateLocateIsland(){
  const region=selectedIsland();
  get('removeSelectedIsland').hidden=!(region?.signature && region.supported_pixels===undefined &&
    region.layer===displayedLayer && !waitingLayer && layerToken);
  get('locateIsland').hidden=!(region && region.layer===displayedLayer && !waitingLayer && !externalLayers && ready &&
    layerGeometry?.mirror && Number.isFinite(layerMetrics[region.layer-1]?.sample_z_mm));
}
get('locateIsland').onclick=()=>{
  updateLocateIsland();
  if(get('locateIsland').hidden)return;
  const region=selectedIsland(),g=layerGeometry,[dx,dy]=analysisPitch();
  const x=(region.x+region.width/2-g.pixels[0]/2)*dx*(g.mirror[0]?-1:1);
  const y=(region.y+region.height/2-g.pixels[1]/2)*dy*(g.mirror[1]?1:-1);
  layerPage(false,{showSection:true});setSidebarExpanded(true);selectParameterTab(get('sideSupportsTab'));
  setOverhangs(true);
  const scale=g.nominalScale??1;
  viewer.frameIsland(x*scale,y*scale,nominalLayerZ(layerMetrics[region.layer-1].sample_z_mm,g),region.width*dx*scale,region.height*dy*scale);
  controls();
  status('Слой '+region.layer+' · границы выбранной области отмечены на модели.');
  get('view').focus();
};
function frameAnalysisRegion(island){
  if(typeof nativeMaskFrame!=='undefined' && nativeMaskFrame && island?.layer===displayedLayer){
    post({cmd:'mask_camera',token:layerToken,serial:nativeMaskFrame,region:[island.x,island.y,island.width,island.height]});
    return;
  }
  if(!island || island.layer!==displayedLayer || !viewport.clientWidth || mask.hidden || !mask.naturalWidth)return;
  const w=viewport.clientWidth,h=viewport.clientHeight;
  const limit=Math.min(w*.65/island.width,h*.65/island.height)/maskFit();
  zoomIndex=0;
  while(zoomIndex+1<zoomLevels.length && zoomLevels[zoomIndex+1]<=limit)zoomIndex++;
  panX=mask.naturalWidth/2-island.x-island.width/2;
  panY=mask.naturalHeight/2-island.y-island.height/2;
  drawMask();
}
get('islandList').onchange=()=>{
  const island=selectedIsland();
  if(!island){focusIslandOnLoad=false;rebuildIslandMarkers();drawIslandMarker();return;}
  if(displayedLayer===island.layer && !waitingLayer && mask.complete){
    rebuildIslandMarkers();frameIsland();
  }else{focusIslandOnLoad=true;requestLayer(island.layer);}
};
function updateAnalysisFrame(){
  updateLayerAnalysis();
  rebuildIslandMarkers();drawIslandMarker();
  if(focusIslandOnLoad){focusIslandOnLoad=false;frameIsland();}
  if(focusCupOnLoad){focusCupOnLoad=false;const cup=selectedCup();if(cup)frameAnalysisRegion({...cup,layer:cup.first_sealed_layer});}
}
mask.addEventListener('load',updateAnalysisFrame);

new MutationObserver(updateLayerAnalysis).observe(mask,{attributes:true,attributeFilter:['hidden']});

// Follow merged components to their eventual opening or closure without looping.
function selectedCup(){
  const value=get('cupList').value;
  return value===''?null:cups[Number(value)]??null;
}
function cupOutcome(cup){
  const seen=new Set();
  while(cup?.status==='merged' && !seen.has(cup.id)){
    seen.add(cup.id);
    const next=cups.find(c=>c.id===cup.merged_into);
    if(!next)break;
    cup=next;
  }
  return cup;
}
function updateCupControls(busy=false){
  const cup=selectedCup(),outcome=cupOutcome(cup);
  const external=typeof externalLayers!=='undefined' && externalLayers;
  get('scanCups').textContent=external?'Проверить все слои':'Проверить присоски';
  get('scanCups').title=external?'Найти острова, слабые опоры, пустые слои, касания краёв и присоски':'Проверить вентиляцию полостей';
  get('scanCups').hidden=!!cupReport || cupScanning;
  get('scanCups').disabled=busy || !layerCount || !layerToken;
  get('cancelCups').hidden=!cupScanning;
  get('cupList').disabled=busy || cupScanning || !cups.length;
  for(const id of ['cupStart','cupVent','cupDetail'])get(id).hidden=!cup;
  get('cupStart').disabled=busy || !cup;
  get('cupVent').disabled=busy || !(outcome?.first_vent_layer || outcome?.closed_layer);
  get('cupVent').textContent=outcome?.closed_layer && !outcome?.first_vent_layer?'Закрылась сверху':'Путь наружу';
  get('cupDetail').textContent=!cup?'':outcome.first_vent_layer
    ? (outcome.first_vent_layer===cup.first_sealed_layer+1?'Замкнута на слое '+cup.first_sealed_layer
      :'Замкнута на слоях '+cup.first_sealed_layer+'–'+(outcome.first_vent_layer-1))+'. Выход открыт со слоя '+outcome.first_vent_layer+'.'
    : outcome.closed_layer?'На слое '+outcome.closed_layer+' полость перекрылась сверху. Канал наружу не открылся.'
    : outcome.status==='merged'?'Полость объединилась с другой. Дальнейший исход недоступен.'
    : 'К последнему слою канал наружу не открылся.';
}
function setCupReport(report){
  cupReport=report && Array.isArray(report.cups)?report:null;
  cups=cupReport?.cups??[];cupScanning=false;focusCupOnLoad=false;
  const list=get('cupList');list.replaceChildren();list.hidden=!cups.length;
  get('cupStatus').textContent=!cupReport?'Присоски: анализ не выполнен'
    :cups.length?'Присоски · '+(cupReport.count??cups.length)+((cupReport.count??cups.length)>cups.length?' (показано '+cups.length+')':''):'Присосок не найдено';
  if(cups.length){
    list.add(new Option('Выберите присоску',''));
    cups.forEach((cup,i)=>{
      const end=cupOutcome(cup);
      const outcome=end.first_vent_layer?'выход на '+end.first_vent_layer
        :end.closed_layer?'перекрыта на '+end.closed_layer
        :end.status==='merged'?'объединение':'до конца';
      list.add(new Option('№ '+(i+1)+' · слой '+cup.first_sealed_layer+' · '+outcome, String(i)));
    });
  }
  updateCupControls(true);
}
function navigateCup(vent=false){
  const cup=selectedCup(),layer=vent?(cupOutcome(cup)?.first_vent_layer || cupOutcome(cup)?.closed_layer):cup?.first_sealed_layer;
  if(!cup || !layer || !layerCount || !layerToken)return;
  get('islandList').value='';focusIslandOnLoad=false;focusCupOnLoad=!vent;
  if(!vent)resetMask();
  requestLayer(layer);
}
get('cupList').onchange=()=>{updateCupControls();navigateCup();};
get('cupStart').onclick=()=>navigateCup();
get('cupVent').onclick=()=>navigateCup(true);
get('scanCups').onclick=()=>{
  if(cupScanning || !layerToken || !layerCount)return;
  cupScanning=true;get('cupStatus').textContent='Анализ присосок…';updateCupControls();
  post({cmd:'scan_cups',layerToken});
};
get('cancelCups').onclick=()=>{if(cupScanning&&layerToken)post({cmd:'cancel_cups',layerToken});};

// The visible list selects a part; the shared slicer receives one mesh for the whole plate.
let parts=[], carryPoints=null, carryDrains=[],carrySupportLinks=[], layoutResult="", layoutPending=false, fieldEdits=false;
let layerGeometry=null, displayedLayer=0;
let modelLayer=1, modelSectionZ=null, modelSliceToken=null;
let externalLayers=false, ownLayerGeometry=null, ownIslandReport=null;
let compareLayers=false,displayedDifference=false,exportingLayer=false;
let layerToken=null, layerCount=0, showingLayers=false, desiredLayer=1, waitingLayer=false;
let workspacePage='prepareTab', sidebarExpanded=true;
const modelingSceneTools=new Set(['orbit','move','rotate','scale','measure','cut']);
const workspaceAllowsTool=name=>workspacePage==='prepareTab' || (workspacePage==='modelingTab' && modelingSceneTools.has(name));
const transformIds=['angleX','angleY','angleZ','scaleX','scaleY','scaleZ','posX','posY'];
const partSelector=get('part');

function setSidebarExpanded(expanded){
  sidebarExpanded=expanded;
  get('settingsSidebar').hidden=workspacePage!=='prepareTab' || !sidebarExpanded;
  desktopControls();
}
get('toggleSidebar').onclick=()=>setSidebarExpanded(!sidebarExpanded);

let selectedPartId=null, selectedParts=new Set();
const partFields=Array.from(get('partSliceFields').querySelectorAll('[data-part-setting]'));
const partPatch=new Map();
function sameModelDose(a,b){
  return ['name','bottom','normal','bottomExposure','normalExposure','gamma'].every(key=>a?.[key]===b?.[key]);
}
function refreshPartDoseChoices(){
  const field=get('partDoseProfile');
  const original=JSON.parse(field.dataset.originalDose||'null');
  const current=partPatch.has('doseProfile')?partPatch.get('doseProfile'):original;
  const choices=modelDoseChoices();
  if(current && !choices.some(dose=>sameModelDose(dose,current)))choices.unshift(current);
  field.replaceChildren(new Option(field.dataset.mixed==='true'?'Разные значения':'Общая доза',''),
    ...choices.map(dose=>new Option(dose.name+(choices.filter(item=>item.name===dose.name).length>1 && dose===current?' · сохранённое':''),JSON.stringify(dose))));
  const selected=choices.find(dose=>sameModelDose(dose,current));
  field.value=selected?JSON.stringify(selected):'';
}
function showPartSettings(chosen){
  partPatch.clear();
  get('partSliceSection').hidden=!chosen.length;
  get('partSettingsTitle').textContent=chosen.length>1?'Настройки выбранных моделей':'Настройки модели';
  for(const input of partFields){
    const key=input.dataset.partSetting;
    const first=chosen[0]?.settings?.[key];
    const mixed=chosen.some(p=>key==='doseProfile'
      ? !sameModelDose(p.settings?.[key],first) : p.settings?.[key]!==first);
    input.dataset.mixed=String(mixed);
    if(key==='doseProfile'){
      input.dataset.originalDose=JSON.stringify(mixed?null:first??null);
      refreshPartDoseChoices();
    }else{
      input.defaultValue=mixed?'':first??'';
      input.value=input.defaultValue;
    }
    input.setCustomValidity('');
  }
  showPartSources();
}
function showPartSources(){
  const density=get('owDensity').value, contact=get('owContact').value;
  const inherited={
    brightness:['100','По умолчанию'],
    doseProfile:['Общая доза','Из профиля печати'],
    hollow:[get('hollow').value||'0','Из профиля печати'],
    cavitySpacing:[get('cavitySupports').checked?get('cavitySpacing').value:'0','Из профиля печати'],
    density:[density||get('supportDensity').value,density?'Из профиля смолы':'Из профиля печати'],
    diameter:[contact||get('diameter').value,contact?'Из профиля смолы':'Из профиля печати']
  };
  for(const input of partFields){
    const key=input.dataset.partSetting, [value,source]=inherited[key];
    const mixed=input.dataset.mixed==='true' && !partPatch.has(key);
    input.placeholder=mixed?'—':value.replace('.',',');
    let description=source;
    if(mixed)description='Разные значения у моделей';
    else if(key==='doseProfile' && input.value){
      const dose=partPatch.has(key)?partPatch.get(key):JSON.parse(input.dataset.originalDose||'null');
      if(dose)description=dose.bottom+' % / '+dose.normal+' %';
    }else if(input.value || input.validity.badInput)description='Задано для модели';
    if(key==='hollow' && !mixed && !input.validity.badInput && Number(input.value||value)===0)description+=' · сплошная';
    if(key==='cavitySpacing' && !mixed && !input.validity.badInput && Number(input.value||value)===0)description+=' · без решётки';
    get(input.id+'Source').textContent=description;
    input.nextElementSibling.disabled=!mixed && !input.value && !input.validity.badInput;
  }
}
for(const input of partFields){
  input.nextElementSibling.onclick=()=>{
    input.value='';
    focusPrepareField(input);
    input.dispatchEvent(new Event('input',{bubbles:true}));
  };
  input.oninput=()=>{
    const value=input.valueAsNumber,key=input.dataset.partSetting;
    let error='';
    if(key==='hollow' && value>0 && value<.1)error='Введите 0 или толщину от 0,1 мм.';
    if(key==='cavitySpacing' && value>0 && value<1)error='Введите 0 или шаг от 1 до 30 мм.';
    const isDose=key==='doseProfile';
    const original=isDose?JSON.parse(input.dataset.originalDose||'null'):input.defaultValue===''?null:Number(input.defaultValue);
    const next=isDose?JSON.parse(input.value||'null'):input.value===''?null:value;
    input.setCustomValidity(error);
    const same=isDose?sameModelDose(next,original):next===original;
    if(input.dataset.mixed==='false' && same && !input.validity.badInput)partPatch.delete(key);
    else partPatch.set(key,next);
    desktopControls();
  };
  input.onkeydown=e=>{if(e.key==='Enter')get('applyPartSettings').click();};
}
get('applyPartSettings').onclick=()=>{
  if(partFields.every(field=>field.reportValidity()))edit('part_settings',{token:viewer.token,settings:Object.fromEntries(partPatch)});
};
get('resetPartSettings').onclick=()=>edit('part_settings',{token:viewer.token,settings:Object.fromEntries(partFields.map(f=>[f.dataset.partSetting,null]))});
const mm=new Intl.NumberFormat('ru',{maximumFractionDigits:2});
function describePart(row,part){
  const group=row.querySelector('small');
  group.textContent=[part.hidden?'Скрыта':'',part.cutter?'Заготовка отверстия':part.printEnabled===false?'Без печати':'',part.group?'Группа '+part.group:'',part.settings?.doseProfile?.name || (Object.keys(part.settings??{}).length?'Свои настройки':'')].filter(Boolean).join(' · ');
  group.hidden=!group.textContent;
}
function renderParts(){
  const names=new Map();
  const rows=parts.map(part=>{
    const row=get('partRow').content.firstElementChild.cloneNode(true);
    const n=(names.get(part.name)||0)+1;
    names.set(part.name,n);
    row.querySelector('input').value=part.id;
    const label=n===1?part.name:part.name+' ('+n+')';
    row.querySelector('strong').textContent=label;
    row.title=label;
    describePart(row,part);
    return row;
  });
  partSelector.replaceChildren(...rows);
}
const scaleFields=['scaleX','scaleY','scaleZ'].map(get);
const lengthFields=['lengthX','lengthY','lengthZ'].map(get);
let linkedScales, baseSize;
// Keep fractional millimetres without exposing binary floating-point tails in inputs.
const fieldNumber=value=>Number(value.toPrecision(12));
function showTransformFields(pose){
  linkedScales=scaleVector(pose.scale);
  const values=[...pose.angles,...linkedScales,...pose.xy];
  transformIds.forEach((key,i)=>get(key).value=fieldNumber(values[i]));
  lengthFields.forEach((input,i)=>input.value=fieldNumber(baseSize[i]*linkedScales[i]/100));
}
function selectPart(id){
  selectParts(id ? [id] : []);
}
function selectionWithGroups(ids){
  const expanded=new Set(ids),groups=new Set();
  for(const p of parts)if(expanded.has(p.id) && p.group)groups.add(p.group);
  for(const p of parts)if(groups.has(p.group))expanded.add(p.id);
  return expanded;
}
function selectParts(ids){
  const next=selectionWithGroups(ids);
  if(next.size!==selectedParts.size || [...next].some(id=>!selectedParts.has(id))){
    clearRepairReports();
  }
  selectedParts=next;
  const chosen=parts.filter(p=>selectedParts.has(p.id));
  showPartSettings(chosen);
  const part=chosen.length===1 ? chosen[0] : null;
  selectedPartId=part?.id??null;
  get('partName').value=part?.name??'';
  get('instanceCount').value=part?parts.filter(p=>p.instance===part.instance).length:1;
  fieldEdits=false;
  for(const input of partSelector.elements)input.checked=selectedParts.has(input.value);
  const title=get('partsTitle');
  title.textContent=parts.length>1 && chosen.length
    ? 'Выбрано '+chosen.length+' из '+parts.length
    : 'Модели на столе'+(parts.length?' · '+parts.length:'');
  get('plateModels').hidden=get('arrange').hidden=get('layoutOptions').hidden=!parts.length;
  get('emptyPartsHint').hidden=!!parts.length;
  get('pickModelHint').hidden=!!chosen.length;
  get('selectedModelTools').hidden=!chosen.length;
  const spans=[];
  for(const p of parts){
    const dim=!selectedParts.has(p.id), cutter=!!p.cutter;
    if(spans.length && spans[spans.length-1].dim===dim && spans[spans.length-1].cutter===cutter)spans[spans.length-1].end=p.end;
    else spans.push({first:p.first,end:p.end,dim,cutter});
  }
  viewer.highlight(spans);
  viewer.hideFaces(parts.filter(p=>p.hidden).map(p=>[p.first,p.end]));
  ['X','Y','Z'].forEach((axis,i)=>get('mirror'+axis).setAttribute('aria-pressed',String(!!part?.mirrored?.[i])));
  const frame=selectionFrame(chosen);
  if(!frame)return;
  const row=partSelector.querySelector('input:checked').parentElement;
  if(row.offsetTop<partSelector.scrollTop)partSelector.scrollTop=row.offsetTop;
  else if(row.offsetTop+row.offsetHeight>partSelector.scrollTop+partSelector.clientHeight)
    partSelector.scrollTop=row.offsetTop+row.offsetHeight-partSelector.clientHeight;
  baseSize=frame.baseSize;
  lengthFields.forEach((input,i)=>{
    input.disabled=baseSize[i]===0;
    input.min=fieldNumber(baseSize[i]*.0001);
    input.max=fieldNumber(baseSize[i]*100);
  });
  showTransformFields(frame);
}
const tableTools=viewer.attachTableTools(createTableTools);
let lastHeaderState;
function calibrationPlateActive(){
  const printable=parts.filter(p=>p.printEnabled!==false);
  return !!printable[0]?.settings?.calibration && printable.every(p=>p.settings?.calibration===printable[0].settings.calibration);
}
function syncSupportDisplay(locked){
  const field=get('supportDisplayMode');
  const unavailable=get('preview').hidden || !viewer.hasSupportDisplayModes || showingLayers;
  get('supportDisplayOptions').hidden=unavailable;
  field.disabled=unavailable || !viewer.showsSupports || viewer.editingContacts || viewer.draining || locked;
  field.value=viewer.supportDisplayMode;
}
get('supportDisplayMode').onchange=event=>{
  const field=event.currentTarget;
  if(field.disabled)return;
  viewer.setSupportDisplayMode(field.value);
  if(viewer.supportDisplayMode!=='full')closeSupportStemEditor();
  controls();
};
function desktopControls(){
  if(active||layoutPending||transfer)stopLayerPlayback();
  const locked=active||!!transfer||layoutPending||window.batchBusy?.();
  get('settings').disabled=locked;
  const transforming=tableTools.dragging();
  const modelingLocked=locked||fieldEdits||transforming||!!window.plateLocked||workspacePage!=='modelingTab';
  syncSupportDisplay(locked || fieldEdits || transforming);
  contactEditorControls(window.plateLocked || locked || fieldEdits || transforming);
  supportStemControls(window.plateLocked || locked || fieldEdits || transforming || showingLayers);
  window.supportRegionTools?.sync(window.plateLocked || locked || fieldEdits || transforming || showingLayers);
  window.supportConnectionTools?.sync(window.plateLocked || locked || fieldEdits || transforming || showingLayers);
  window.solidTools?.sync(window.plateLocked || locked || fieldEdits || transforming || showingLayers);
  window.geometryDiagnostics?.sync(locked || fieldEdits || transforming || showingLayers);
  const empty=!viewer.token||!parts.length;
  get('runBatch').disabled=!window.canRunBatch?.()||locked||fieldEdits||transforming||showingLayers;
  document.querySelector('aside').inert=transforming;
  get('modelTools').inert=transforming || empty || locked || fieldEdits;
  if(transforming){
    for(const id of ['slice','preview','upload'])get(id).disabled=true;
  }
  for(const id of ['duplicate','remove'])get(id).disabled=locked||empty||!selectedParts.size;
  for(const id of ['arrange','part'])get(id).disabled=locked||empty;
  get('replaceModel').disabled=locked||empty||selectedParts.size!==1||fieldEdits||transforming||showingLayers;
  get('repairMode').disabled=empty||!selectedParts.size||fieldEdits||transforming||showingLayers;
  get('previewRepair').disabled=get('repair').disabled=locked||get('repairMode').disabled;
  const groupedSelection=parts.some(p=>selectedParts.has(p.id) && p.group!=null);
  const scaledSelection=parts.some(p=>selectedParts.has(p.id) && scaleVector(p.scale).some(s=>s!==100));
  get('autoOrient').disabled=get('repair').disabled || groupedSelection;
  get('autoOrient').title=groupedSelection ? 'Сначала разгруппируйте выбранные модели' : 'Подобрать угол печати перед расстановкой опор';
  for(const id of ['splitObjects','exportSelected'])get(id).disabled=locked||empty||!selectedParts.size||fieldEdits||transforming||showingLayers;
  for(const id of ['instanceCount','setInstances'])get(id).disabled=locked||empty||!selectedPartId||fieldEdits||transforming||showingLayers;
  for(const id of ['centerSelection','dropSelection','fitSelection','unitDirection','convertUnits'])get(id).disabled=locked||empty||!selectedParts.size||fieldEdits||transforming||showingLayers;
  get('mergeObjects').disabled=locked||selectedParts.size<2||fieldEdits||transforming||showingLayers;
  for(const id of ['partName','renamePart'])get(id).disabled=locked||!selectedPartId||fieldEdits||transforming||showingLayers;
  get('partSliceFields').disabled=locked||!selectedParts.size||fieldEdits||transforming||showingLayers;
  get('applyPartSettings').disabled=get('partSliceFields').disabled||!partPatch.size;
  get('resetPartSettings').disabled=get('partSliceFields').disabled||!(partPatch.size || parts.some(p=>selectedParts.has(p.id)&&partFields.some(f=>p.settings?.[f.dataset.partSetting]!=null)));
  get('addExposureCalibration').disabled=!db||get('addExposureCalibration').dataset.unsupported==='true'||locked||fieldEdits||transforming||showingLayers;
  get('addFitCalibration').disabled=!db||locked||fieldEdits||transforming||showingLayers;
  for(const id of ['modelingToggle','primitiveKind','primitiveX','primitiveY','primitiveZ','primitiveOperation'])get(id).disabled=modelingLocked;
  const primitiveAction=get('primitiveOperation').value;
  const primitiveNeedsSelection=primitiveAction!=='separate';
  get('addPrimitive').disabled=modelingLocked||(primitiveNeedsSelection&&selectedParts.size!==1);
  get('primitiveHint').textContent=primitiveNeedsSelection ? (selectedParts.size===1 ?
    'Фигура расположится по центру габаритов модели. Если её низ окажется ниже стола, фигура поднимется до уровня стола.' : 'Выберите одну модель для этого действия.') :
    'Фигура будет добавлена на стол.';
  get('cancelTransform').textContent=fieldEdits?'Отменить':'Закрыть';
  get('mirrorTools').hidden=empty||!selectedPartId;
  get('applyTransform').disabled=locked||!selectedParts.size||!fieldEdits;
  get('modelTools').querySelector('[data-tool=place]').disabled=!selectedPartId;
  get('modelTools').querySelector('[data-tool=cut]').disabled=!selectedParts.size;
  for(const id of ['mirrorX','mirrorY','mirrorZ','mirrorKeepOriginal'])
    get(id).disabled=!selectedPartId||locked||empty||transforming||showingLayers||fieldEdits;
  get('resetScale').disabled=locked||empty||transforming||showingLayers||fieldEdits||!scaledSelection;
  get('refresh').disabled=locked||transforming||showingLayers;
  for(const id of ['prepareTab','modelingTab','layersTab'])get(id).disabled=locked||transforming||fieldEdits;
  get('openLayerPreview').disabled=get('layersTab').disabled;
  if(!ready){modelSliceToken=null;viewer.setSection(null);}
  syncLayerNavigation();
  if(locked||fieldEdits||workspacePage!=='prepareTab'){
    get('slice').disabled=true;get('preview').disabled=true;
  }
  if(locked||fieldEdits||workspacePage==='modelingTab'||(showingLayers&&externalLayers))get('upload').disabled=true;
  get('prints').disabled=get('pickPrinter').disabled=!db || locked || transforming;
  const navigation=!locked&&!transforming;
  const state={format:machines[get('machine').value]?.format || 'ctb',page:workspacePage,
               emptyDesk:!parts.length,about:navigation,preferences:navigation,openLayerFile:navigation&&!fieldEdits,
               showUpload:ready && workspacePage!=='modelingTab' && !(showingLayers && externalLayers)};
  for(const id of ['prepareTab','modelingTab','layersTab','slice','upload','refresh'])state[id]=!get(id).disabled;
  state.showCancelBatch=!!window.batchBusy?.();
  state.cancelBatch=state.showCancelBatch&&!get('cancelBatch').disabled;
  state.primary=ready?(state.showUpload && state.upload?'upload':null):(workspacePage==='prepareTab' && state.slice?'slice':null);
  state.openProject=navigation && !fieldEdits && !!db && (!parts.length || !!viewer.token);
  get('emptyLayerFile').disabled=!state.openLayerFile;
  state.mergeProject=state.saveProject=state.saveProjectAs=state.openProject;
  state.fleetQueue=navigation && !!db;
  state.exportSupports=state.openProject && selectedParts.size===1 && !showingLayers;
  state.importSupports=state.exportSupports && !window.plateLocked;
  state.saveModelFile=state.openProject && selectedParts.size===1 && !showingLayers && get('modelingCancelFeature').hidden;
  state.saveSelectionProject=state.openProject && selectedParts.size>0 && !showingLayers;
  state.sidebarExpanded=sidebarExpanded;
  state.toggleSidebar=navigation && workspacePage==='prepareTab';
  get('toggleSidebar').disabled=!state.toggleSidebar;
  state.plates=window.syncVirtualPlates?.(locked || fieldEdits || transforming || showingLayers);
  if(window.plateLocked){
    state.refresh=false;
    for(const id of ['duplicate','remove','arrange','replaceModel','repair','autoOrient','splitObjects',
      'instanceCount','setInstances','centerSelection','dropSelection','fitSelection','convertUnits',
      'mergeObjects','partName','renamePart','applyPartSettings','resetPartSettings','addPrimitive',
      'applyTransform','resetScale','mirrorX','mirrorY','mirrorZ','mirrorKeepOriginal'])get(id).disabled=true;
    get('modelTools').inert=true;
  }
  if(!parts.some(p=>p.printEnabled!==false)){
    get('slice').disabled=get('preview').disabled=true;
    state.slice=false;
    if(state.primary==='slice')state.primary=null;
  }
  const current=JSON.stringify(state);
  if(current!==lastHeaderState){lastHeaderState=current;post({cmd:'header',state});}
  window.syncSceneTools?.();
}
function edit(cmd,extra={}){
  if(layoutPending||active||transfer||cmd!=='batch_prepare'&&window.batchBusy?.())return;
  if(window.plateLocked && window.isLockedPlateEdit(cmd)){status('Снимите блокировку стола для редактирования.');return;}
  if(cmd!=='copy'){layoutPending=true;controls();}
  post({cmd,supportMode:get('mode').value,part:selectedPartId,selection:[...selectedParts],machine:get('machine').value,points:viewer.points,drains:viewer.drains,supportLinks:viewer.supportLinks,...extra});
}
function projectSettings(quiet=false){
  return {printer:desktopJobProfile('printers'),prints:presetRow('prints',false,quiet),
    resins:presetRow('resins',false,quiet)};
}
function reportProjectState(cmd,generation,closing=false){
  if(!db || !closing && cmd==='project_snapshot' && (layoutPending || transfer || fieldEdits || tableTools.dragging()))return;
  let settings=null;
  try { settings=projectSettings(true); } catch(error) {}
  post({cmd,generation,closing,settings,token:viewer.token,selection:[...selectedParts],
    points:viewer.points,drains:viewer.drains,supportLinks:viewer.supportLinks});
}
for(const [id,cmd] of [['openProject','open_project'],['mergeProject','merge_project'],['saveSelectionProject','save_selection_project'],['saveProject','save_project'],['saveProjectAs','save_project_as']]){
  get(id).onclick=()=>{
    if(fieldEdits || tableTools.dragging() || (parts.length && !viewer.token))return;
    try{
      const settings=cmd==='open_project'||cmd==='merge_project'?null:projectSettings();
      edit(cmd,{settings});
    }catch(error){status(error.message);}
  };
}
get('saveModelFile').onclick=()=>{
  if(selectedParts.size===1 && !fieldEdits && !tableTools.dragging() && get('modelingCancelFeature').hidden)
    edit('save_model_file',{});
};
get('fleetQueue').onclick=()=>post({cmd:'fleet_queue',model:get('machine').value,
  resin:get('activeResinName').textContent,ip:get('ip').value.trim()});
for(const [id,cmd] of [['exportSupports','export_supports'],['importSupports','import_supports']]){
  get(id).onclick=()=>{
    const mode=get('mode').value;
    if(mode==='auto' && !viewer.knownAutoContacts && (id==='exportSupports' || parts.length>1)){
      status('Сначала нажмите «Рассчитать опоры», чтобы сохранить автоматические контакты.');return;
    }
    try{
      const shape=cmd==='export_supports'?desktopJobSettings().support:null;
      edit(cmd,{shape,generatedPoints:mode==='auto'?viewer.regionContactBase(mode).slice(viewer.points.length):[]});
    }catch(error){status(error.message);}
  };
}
get('replaceModel').onclick=()=>{
  const mode=get('mode').value;
  const generatedPoints=mode==='auto' && viewer.hasAutoContacts
    ?viewer.regionContactBase(mode).slice(viewer.points.length):[];
  edit('replace_model',{generatedPoints});
};
function pickPart(id,extend){
  if(extend){
    const next=new Set(selectedParts);
    const remove=next.has(id);
    for(const member of selectionWithGroups([id])){
      if(remove)next.delete(member);else next.add(member);
    }
    selectParts(next);
  }else selectPart(id);
  controls();
}
partSelector.onclick=e=>{
  if(e.target.matches('input'))pickPart(e.target.value,e.ctrlKey||e.metaKey||e.shiftKey);
};
function modelingShortcut(e){
  if(workspacePage!=='modelingTab' || showingLayers || e.defaultPrevented || e.isComposing || e.repeat ||
     e.altKey || e.ctrlKey || e.metaKey || active || transfer || layoutPending || fieldEdits ||
     tableTools.dragging() || viewer.gestureActive?.() || window.sketchProfileGestureActive?.() ||
     get('modelingToggle').disabled || window.modelingEdge?.picking || window.holeEdgePicker?.picking)return false;
  const target=e.target ?? (e.native ? null : document.activeElement);
  if(target?.isContentEditable || target?.closest?.(
    'textarea,select,input:not([type=checkbox]):not([type=radio]):not([type=button]),[role=menu],[role=dialog],dialog,[popover]'
  ))return false;
  if(document.querySelector('dialog[open]') ||
     (window.CSS?.supports?.('selector(:popover-open)') && document.querySelector(':popover-open')))return false;

  const sketch=!get('modelingSketchFields').hidden;
  function click(id){
    const button=get(id);
    if(!button || button.hidden || button.disabled)return false;
    button.click();
    return true;
  }
  if(e.key==='Escape'){
    if(window.sketchFacePick?.cancel())return true;
    if(sketch && window.sketchDistancePick?.open)return window.sketchDistancePick.cancel();
    if(sketch && window.sketchAnglePick?.open)return window.sketchAnglePick.cancel();
    if(sketch)return !!window.stopSketchDrawing?.();
    if(!get('modelingPatternFields').hidden)return click('sketchToolCancel');
    return false;
  }
  if(e.key==='Enter'){
    if(e.shiftKey || target?.closest?.('button,[role=button],a[href]'))return false;
    if(sketch){
      if(window.sketchDistancePick?.open){click('modelingDistanceApply');return true;}
      if(window.sketchAnglePick?.open){click('modelingAngleApply');return true;}
      const profile=window.sketchProfileState?.();
      if(profile?.drawingCurve==='circle')return click('modelingCircleApply');
      if(profile?.drawingCurve==='arc')return click('modelingPolygonAdd');
      if(profile?.drawingCurve==='rectangle' || profile?.drawingCurve==='slot')return true;
      if(profile?.shape==='polygon' && !profile.closed)return click('modelingPolygonClose');
      return click('sketchToolAdvance');
    }
    if(!get('modelingPatternFields').hidden)return click('modelingApplyPattern');
    if(!get('modelingExtrudeFields').hidden)return click('modelingApplyExtrusion');
    if(!get('modelingEdgeFeatureFields').hidden)return click('modelingApplyEdgeFeature');
    return false;
  }
  if(!sketch)return false;
  const key=(e.key ?? '').toLowerCase();
  if(e.code==='KeyL' || key==='l' || key==='д')return click('sketchToolLine');
  if(e.code==='KeyC' || key==='c' || key==='с')return click('sketchToolCircle');
  return false;
}
window.modelingShortcut=modelingShortcut;

function plateShortcut(e){
  if(window.modelingShortcut?.(e)){e.preventDefault();return;}
  if(e.defaultPrevented || e.isComposing || e.altKey || e.target.isContentEditable ||
     e.target.closest?.('textarea,select,input:not([type=checkbox]):not([type=radio]):not([type=button])'))return;
  const modifier=e.ctrlKey||e.metaKey;
  const keys={KeyA:'all',KeyC:'copy',KeyX:'cut',KeyV:'paste',KeyD:'duplicate',KeyG:'group',KeyZ:'undo_plate',KeyY:'redo_plate'};
  let cmd;
  if(modifier){
    const shifted={KeyZ:'redo_plate',KeyG:'ungroup'};
    cmd=e.shiftKey?shifted[e.code]:keys[e.code];
  }
  else if(!e.shiftKey && (e.key==='Delete'||e.key==='Backspace'))cmd='remove';
  if(!cmd)return;
  if(showingLayers){if(cmd==='all')e.preventDefault();return;}
  e.preventDefault();
  if(e.repeat || active || transfer || layoutPending || tableTools.dragging() || fieldEdits ||
     (parts.length && !viewer.token))return;
  if(cmd==='remove' && workspacePage==='modelingTab' && !get('modelingCancelFeature').hidden){
    if(!get('modelingSketchFields').hidden && get('modelingSketchShape').value==='polygon'){
      const removeVertex=get('modelingPolygonRemove');
      if(!removeVertex.disabled)removeVertex.click();
      return;
    }
    const remove=get('modelingRemoveFeature');
    if(!remove.hidden && !remove.disabled)remove.click();
    return;
  }
  if(cmd==='remove' && window.geometryDiagnostics?.browsingShells){get('removeShell').click();return;}
  if(cmd==='remove' && window.geometryDiagnostics?.picking){get('removeFaces').click();return;}
  if(viewer.editingContacts){
    if(cmd==='all' && viewer.contactBatch){
      if(!get('editSupportContacts').disabled)viewer.selectAllContacts();
      return;
    }
    if(cmd==='remove'){
      get(viewer.contactBatch?'deleteContactBatch':'deleteContact').click();
      return;
    }
  }
  if(cmd==='remove' && tableTools.removeCutPin())return;
  if(cmd==='all'){selectParts(parts.map(p=>p.id));controls();return;}
  if(['paste','undo_plate','redo_plate'].includes(cmd)||selectedParts.size)edit(cmd);
}
window.addEventListener('keydown',plateShortcut);
get('view').addEventListener('pickface',e=>{
  const p=parts.find(p=>e.detail>=p.first&&e.detail<p.end);
  selectPart(p?.id);controls();
});
let repairEdges=[];
const repairToggle=get('toggleRepairEdges');
function showRepairEdges(show){
  repairToggle.setAttribute('aria-pressed',String(show));
  viewer.showRepairEdges(show ? repairEdges : []);
}
repairToggle.onclick=()=>showRepairEdges(repairToggle.getAttribute('aria-pressed')!=='true');
function reportRepair(text,edges=[],total=edges.length){
  repairEdges=edges;
  repairToggle.hidden=!edges.length;
  showRepairEdges(!!edges.length);
  if(edges.length && edges.length<total)text+=' Для подсветки доступны '+edges.length+' из '+total+' рёбер.';
  get('repairReport').textContent=text;
  get('repairResult').hidden=!text;
  get('repairReport').hidden=!text;
}
let repairRequest=0;
const repairPreviewButton=get('previewRepair'),repairPreviewReport=get('repairPreviewReport');
const repairMode=get('repairMode'),repairButton=get('repair');
const coatedRepairMode='coated-outer-surface';
function showRepairPreview(text){
  repairPreviewReport.hidden=!text;
  repairPreviewReport.textContent=text;
}
function clearRepairReports(){
  ++repairRequest;
  showRepairPreview('');
  reportRepair('');
}
repairMode.onchange=()=>{
  const coated=repairMode.value===coatedRepairMode;
  get('coatedRepairHelp').hidden=!coated;
  if(coated)repairMode.setAttribute('aria-describedby','coatedRepairHelp');
  else repairMode.removeAttribute('aria-describedby');
  clearRepairReports();
};
repairPreviewButton.onclick=()=>{
  if(repairPreviewButton.disabled)return;
  clearRepairReports();
  layoutPending=true;
  controls();
  showRepairPreview('Расчёт результата ремонта…');
  const marks=repairMode.value===coatedRepairMode ?
    {points:viewer.points,drains:viewer.drains,supportLinks:viewer.supportLinks} : {};
  post({cmd:'preview_repair',token:viewer.token,selection:[...selectedParts],
    repairPreviewRequest:repairRequest,repairMode:repairMode.value,...marks});
};
repairButton.onclick=()=>{
  if(repairButton.disabled)return;
  clearRepairReports();
  reportRepair('Ремонт сетки…');
  edit('repair',{repairApplyRequest:repairRequest,repairMode:repairMode.value,token:viewer.token});
};
// Selection placement and units: each action uses one backend history transaction.
for(const [id,cmd] of [['centerSelection','center_selection'],['dropSelection','drop_selection'],['fitSelection','fit_selection']]){
  get(id).onclick=()=>{tableTools.preserveCamera();edit(cmd);};
}
get('convertUnits').onclick=()=>{
  tableTools.preserveCamera();
  edit('convert_units',{direction:get('unitDirection').value});
};
// End selection placement and units.
get('autoOrient').onclick=()=>{
  tableTools.preserveCamera();
  status('Расчёт ориентации моделей…');
  edit('auto_orient');
};
for(const id of ['duplicate','remove'])get(id).onclick=()=>edit(id);
get('arrange').onclick=()=>{
  try{
    const options=desktopLayoutOptions(),supportJob=layoutSupportJob();
    status(options.layoutScope==='selected'?'Расстановка выделенных моделей…':'Расстановка моделей…');
    edit('arrange',{options,supportJob});
  }
  catch(error){status(error.message);}
};
get('mergeObjects').onclick=()=>edit('merge_objects');
get('renamePart').onclick=()=>{
  const name=get('partName').value.trim();
  if(!name){focusPrepareField(get('partName'));return;}
  edit('rename',{name});
};
get('partName').onkeydown=e=>{if(e.key==='Enter')get('renamePart').click();};
partSelector.ondblclick=e=>{
  const row=e.target.closest('.part-row');
  if(!row || layoutPending || active || transfer || fieldEdits || showingLayers || tableTools.dragging())return;
  pickPart(row.querySelector('input').value,false);
  if(get('renamePart').disabled)return;
  get('partName').closest('details').open=true;
  focusPrepareField(get('partName'));
};
function primitiveSpec(){
  return {kind:get('primitiveKind').value,dimensions:['primitiveX','primitiveY','primitiveZ'].map(id=>get(id).valueAsNumber),
    operation:get('primitiveOperation').value};
}
get('primitiveOperation').oninput=()=>desktopControls();
get('addPrimitive').onclick=()=>{
  const inputs=['primitiveX','primitiveY','primitiveZ'].map(get);
  if(inputs.some(input=>!input.reportValidity()||!input.value))return;
  get('modelingPrimitive').open=false;
  globalThis.window?.cadPreview?.clear('modelingPrimitive');
  edit('add_primitive',primitiveSpec());
};
get('addExposureCalibration').onclick=()=>{
  const field=get('calibrationDose');
  if(!field.reportValidity())return;
  const exposure=field.value?field.valueAsNumber:get('normal').valueAsNumber;
  const layer=get('layer').valueAsNumber;
  const transition=get('owFaded').value?get('owFaded').valueAsNumber:get('transition_layers').valueAsNumber;
  const base=(get('firstLayer').valueAsNumber||layer)+(get('bottom_layers').valueAsNumber-1+transition)*layer+1;
  if(!Number.isFinite(exposure) || !Number.isFinite(base)){status('Проверьте экспозицию и высоту слоёв.');return;}
  edit('calibration_plate',{kind:'exposure',exposure,base});
};
get('addFitCalibration').onclick=()=>edit('calibration_plate',{kind:'fit'});
get('splitObjects').onclick=()=>{tableTools.preserveCamera();edit('split_objects');};
get('exportSelected').onclick=()=>{
  let settings;
  try{settings=desktopJobRequest();}
  catch(error){settings={mode:get('mode').value,settingsError:error.message};}
  edit('export_selected',settings);
};
get('setInstances').onclick=()=>{
  const input=get('instanceCount');
  if(!input.reportValidity() || !input.value)return;
  edit('set_instances',{number:input.valueAsNumber});
};
get('instanceCount').onkeydown=e=>{if(e.key==='Enter')get('setInstances').click();};
['X','Y','Z'].forEach((axis,i)=>get('mirror'+axis).onclick=()=>
  edit('mirror',{axis:i,keepOriginal:get('mirrorKeepOriginal').checked}));
get('resetScale').onclick=()=>{
  if(get('resetScale').disabled)return;
  tableTools.preserveCamera();
  edit('reset_scale');
};
get('refresh').onclick=()=>edit('open');
get('emptyLayerFile').onclick=()=>get('openLayerFile').click();
get('preferences').onclick=()=>post({cmd:'preferences'});
get('about').onclick=()=>post({cmd:'about'});
for(const input of [...transformIds.map(get),...lengthFields]){
  input.oninput=()=>{fieldEdits=true;controls();};
  input.onkeydown=e=>{if(e.key==='Enter')get('applyTransform').click();};
}
get('linkScale').onchange=()=>{
  if(scaleFields.every(input=>input.value && input.validity.valid))
    linkedScales=scaleFields.map(input=>input.valueAsNumber);
};
function syncScaleInput(input,axis,inMillimetres){
  if(!input.value || !input.validity.valid)return;
  const value=input.valueAsNumber;
  const pct=inMillimetres ? Math.max(.01,Math.min(10000,value/baseSize[axis]*100)) : value;
  const linked=get('linkScale').checked;
  for(let i=0;i<3;i++){
    if(i!==axis && !linked)continue;
    const next=i===axis ? pct : linkedScales[i]*(pct/linkedScales[axis]);
    if(scaleFields[i]!==input)scaleFields[i].value=fieldNumber(next);
    if(lengthFields[i]!==input)lengthFields[i].value=fieldNumber(baseSize[i]*next/100);
  }
}
scaleFields.forEach((input,i)=>input.addEventListener('input',()=>syncScaleInput(input,i,false)));
lengthFields.forEach((input,i)=>input.addEventListener('input',()=>syncScaleInput(input,i,true)));
get('applyTransform').onclick=()=>{
  const inputs=transformIds.map(get);
  if([...lengthFields,...inputs].some(i=>!i.disabled && (!i.reportValidity() || !i.value)))return;
  const [x,y,z,sx,sy,sz,px,py]=inputs.map(i=>Number(i.value));
  tableTools.preserveCamera();
  const pose={angles:[x,y,z],scale:[sx,sy,sz]};
  if(selectedPartId)edit('orient',{...pose,xy:[px,py]});
  else{
    const frame=selectionFrame(parts.filter(p=>selectedParts.has(p.id)));
    edit('group_transform',{...pose,translation:[px-frame.xy[0],py-frame.xy[1]]});
  }
};
const statsPanel=get('printStats');
let statsManuallySet=false;
// The native chart takes height away from the WebView when opened.
// Only the containing window can determine the automatic layout without feedback.
window.fitPreviewStats=({stats,tools})=>{
  window.setLayerControlsCompact?.(tools);
  if(!statsManuallySet)statsPanel.open=!stats;
};
statsPanel.querySelector('summary').addEventListener('click',()=>{statsManuallySet=true;});

let navigationRevision=0, navigationQueued=false, lastNavigationState;
let layerHeight='', layerExposure='';
function navigationToken(){
  if(showingLayers)return layerCount?layerToken:null;
  return ready && workspacePage==='prepareTab' ? modelSliceToken : null;
}
function navigationState(){
  const token=navigationToken();
  if(!token)return null;
  if(showingLayers){
    const current=desiredLayer===displayedLayer;
    return {page:'printer',token,revision:navigationRevision,count:layerCount,index:desiredLayer,
            playing:playingLayers,playable:displayedLayer>0,
            height:current?layerHeight:'',exposure:current?layerExposure:''};
  }
  const height=modelSectionZ===null?'':'Z среза '+(modelSectionZ-(ownLayerGeometry.sourceFloorZ??ownLayerGeometry.floorZ)).toLocaleString('ru',{maximumFractionDigits:4})+' мм';
  return {page:'prepare',token,revision:navigationRevision,count:ownIslandReport.layers.length,index:modelLayer,
          enabled:!get('settings').disabled,whole:modelSectionZ===null,height};
}
function syncLayerNavigation(){
  if(navigationQueued)return;
  navigationQueued=true;
  queueMicrotask(()=>{
    navigationQueued=false;
    const state=navigationState();
    const key=JSON.stringify(state);
    if(key!==lastNavigationState){lastNavigationState=key;post({cmd:'layer_navigation',state});}
  });
}
window.navigateLayers=({token,revision,action,value})=>{
  if(!token || token!==navigationToken() || revision<=navigationRevision)return;
  navigationRevision=revision;
  if(showingLayers){
    if(action==='layer')requestLayer(value);
    else if(action==='play')toggleLayerPlayback();
    else if(action==='stop')stopLayerPlayback();
  }else if(!get('settings').disabled){
    if(action==='layer')showModelLayer(value);
    else if(action==='whole'){
      if(value){modelSectionZ=null;viewer.setSection(null);}
      else showModelLayer(modelLayer);
    }
  }
  syncLayerNavigation();
};

function layerPage(show,options){
  return setWorkspacePage(show?'layersTab':'prepareTab',options);
}
function setWorkspacePage(page,{showSection=false}={}){
  const previous=workspacePage;
  const show=page==='layersTab';
  if(!show)stopLayerPlayback();
  if(page==='prepareTab' && showingLayers && ready && !externalLayers && layerCount){
    showModelLayer(desiredLayer,!showSection && modelSectionZ===null);
  }else if(page==='prepareTab' && previous==='modelingTab' && ready){
    showModelLayer(modelLayer,modelSectionZ===null);
  }else if(page==='modelingTab' && previous!==page && modelSectionZ!==null){
    viewer.setSection(null);
  }
  workspacePage=page;
  showingLayers=show;
  if(page!==previous){
    window.modelingEdge?.cancel?.();
    window.holeEdgePicker?.cancel();
    window.solidTools?.cancelPick();
    window.supportRegionTools?.reset();
    window.supportConnectionTools?.close();
    window.geometryDiagnostics?.clearFaces();
    if(previous==='prepareTab')viewer.mode('none');
    if(page==='modelingTab' && !workspaceAllowsTool(tableTools.name))tableTools.orbit();
    if(page==='prepareTab')viewer.mode(get('mode').value);
  }
  document.body.dataset.workspacePage=page;
  for(const id of ['prepareTab','modelingTab','layersTab'])get(id).setAttribute('aria-pressed',String(id===page));
  get('settingsSidebar').hidden=page!=='prepareTab' || !sidebarExpanded;
  syncLayerNavigation();
  post({cmd:'preview_source',external:show&&externalLayers});
  get('settings').hidden=show;
  get('layersPage').hidden=!show;
  get('dimensions').hidden=show&&externalLayers;
  controls();
}
function forgetLayers(){
  stopLayerPlayback();clearMaskInspection();
  setPixelPicking(false);setBinaryMask(false);
  nativeMaskFrame=0;layerToken=null;layerCount=0;waitingLayer=false;displayedLayer=0;layerGeometry=null;
  externalLayers=false;sourceHistogram=sourceBounds=null;sectionFit=false;sectionZoom=null;
  get('externalLayerNote').hidden=get('ownLayers').hidden=get('histogramPanel').hidden=true;
  get('layerName').textContent='Предпросмотр нарезки';
  get('layerName').removeAttribute('title');
  layerHeight=layerExposure='';
  compareLayers=false;displayedDifference=false;exportingLayer=false;
  get('compareLayers').setAttribute('aria-pressed','false');
  get('differenceLegend').hidden=true;
  clearMeasurement();setIslandReport(null);
  get('layerMask').hidden=true;get('layerMask').removeAttribute('src');
  get('maskTools').hidden=true;
  resetMask();
  if(showingLayers)layerPage(false);
}
function layerBusy(busy){
  updateCupControls(busy);
  get('boundsList').disabled=busy;
}
let prepareReturn=null;
function showProfile(kind){
  const aside=get('preparePanels').closest('aside');
  if(kind && !prepareReturn){
    prepareReturn={tab:get('prepareTabs').querySelector('[aria-selected="true"]'),scroll:get('preparePanels').scrollTop};
  }
  if(!kind)prepareReturn=null;
  aside.dataset.profile=kind || '';

  const resin=kind==='resins',print=kind==='prints';
  if(resin && viewer.draining){viewer.mode(get('mode').value);controls();}
  get('printerDetails').hidden=kind!=='printers';
  get('editPrinter').setAttribute('aria-expanded',String(kind==='printers'));
  get('printActions').hidden=get('printEditor').hidden=!print;
  const openingResin=resin && get('resinEditor').hidden;
  get('resinActions').hidden=get('resinEditor').hidden=!resin;
  if(openingResin)get('resinFields').scrollTop=0;
  get('prepareTabs').hidden=get('preparePanels').hidden=resin || kind==='printers';
  window.solidTools?.sync();
  get('openPrint').setAttribute('aria-expanded',String(print));
  get('openMaterial').setAttribute('aria-expanded',String(resin));
  if(print && !get('sideObjects').hidden)selectParameterTab(get('sideLayersTab'));
}
for(const [kind,edit,close] of [['printers','editPrinter','closePrinter'],['prints','openPrint','closePrint'],['resins','openMaterial','closeMaterial']]){
  get(edit).onclick=()=>{
    const opening=get(edit).getAttribute('aria-expanded')==='false';
    if(opening){showProfile(kind);focusPrepareField(get(close));}
    else get(close).click();
  };
  get(close).onclick=()=>{
    const previous=prepareReturn;
    showProfile(null);
    if(previous){
      if(previous.tab.getAttribute('aria-selected')!=='true')selectParameterTab(previous.tab);
      get('preparePanels').scrollTop=previous.scroll;
    }
    focusPrepareField(get(edit));
  };
}
document.querySelector('aside').addEventListener('keydown',e=>{
  if(e.key!=='Escape' || e.isComposing || e.defaultPrevented || e.target.closest('select') || !prepareReturn)return;
  const panel=document.querySelector('.profile-inspector:not([hidden])');
  if(panel){
    e.preventDefault();e.stopPropagation();panel.querySelector('.inspector-heading button').click();
  }
});
get('prepareTab').onclick=()=>setWorkspacePage('prepareTab');
get('modelingTab').onclick=()=>setWorkspacePage('modelingTab');
window.setModelingOpen=open=>{
  if(open)get('modelingTab').click();
  else if(workspacePage==='modelingTab')get('prepareTab').click();
};
get('pickPrinter').onclick=()=>post({cmd:'pick_printer',current:get('printers').value});
get('openLayerFile').onclick=()=>post({cmd:'open_layer_file',layerToken:'external-'+String(++layerSequence)});
get('ownLayers').onclick=()=>{
  forgetLayers();layerGeometry=ownLayerGeometry;setIslandReport(ownIslandReport);
  get('layersTab').click();
};
get('openLayerPreview').onclick=()=>get('layersTab').click();
get('layersTab').onclick=()=>{
  const switching=!showingLayers;
  layerPage(true);
  if(layerToken || externalLayers){
    if(switching && !externalLayers && layerCount && desiredLayer!==modelLayer){
      get('layerMask').hidden=get('maskTools').hidden=true;
      get('islandMarks').setAttribute('hidden','');
      get('layerMessage').textContent='Чтение маски слоя…';
      requestLayer(modelLayer);
    }
    return;
  }
  if(!ready){
    get('layersPage').classList.add('without-job');
    get('layerName').textContent='Предпросмотр нарезки';
    get('layerName').removeAttribute('title');
    get('layerMessage').textContent='Откройте CTB, GOO или FDG либо нарежьте модель на вкладке «Подготовка».';
    return;
  }
  get('layersPage').classList.remove('without-job');
  layerToken=String(++layerSequence);
  get('layerMessage').textContent='Чтение масок засветки…';
  get('layerName').removeAttribute('title');get('layerName').textContent='Предпросмотр нарезки';layerHeight=layerExposure='';
  layerBusy(true);post({cmd:'open_layers',layerToken});
};
let layerSequence=0;
function requestLayer(n,playback=false){
  if(!playback)stopLayerPlayback();
  clearTimeout(playbackTimer);playbackTimer=null;
  clearMaskInspection();get('fitSection').disabled=true;
  desiredLayer=Math.min(layerCount,Math.max(1,Math.round(n)||1));
  syncLayerNavigation();
  if(selectedCup()?.first_sealed_layer!==desiredLayer)focusCupOnLoad=false;
  if(selectedIsland()?.layer!==desiredLayer){get('islandList').value='';focusIslandOnLoad=false;}
  get('locateIsland').hidden=true;
  get('removeSelectedIsland').hidden=true;
  const boundary=get('boundsList'),range=boundsRanges[Number(boundary.value)];
  if(boundary.value!=='' && range?.first!==desiredLayer)boundary.value='';
  get('exportLayer').disabled=true;
  get('editLayerMask').disabled=true;get('editCtbParameters').disabled=true;
  if(!waitingLayer){waitingLayer=true;post({cmd:'layer',layerToken,index:desiredLayer-1,difference:compareLayers,threshold:maskThreshold()});}
}
get('compareLayers').onclick=()=>{
  if(!layerToken || !layerCount)return;
  compareLayers=!compareLayers;
  if(compareLayers)setBinaryMask(false);
  get('compareLayers').setAttribute('aria-pressed',String(compareLayers));
  requestLayer(desiredLayer);
};
get('exportLayer').onclick=()=>{
  if(!layerToken || !displayedLayer || waitingLayer || exportingLayer || !mask.complete)return;
  exportingLayer=true;get('exportLayer').disabled=true;
  post({cmd:'export_layer',layerToken,index:displayedLayer-1});
};
get('editCtbParameters').onclick=()=>{
  if(layerToken && displayedLayer && !waitingLayer)post({cmd:'edit_ctb_parameters',layerToken,index:displayedLayer-1});
};
get('editLayerMask').onclick=()=>{
  if(!layerToken || !displayedLayer || waitingLayer)return;
  stopLayerPlayback();
  post({cmd:'edit_layer_mask',layerToken,index:displayedLayer-1});
};
get('stackTools').onclick=()=>{
  if(!layerToken || !layerCount)return;
  stopLayerPlayback();
  post({cmd:'stack_dialog',layerToken});
};
function nominalLayerZ(z,geometry){
  const sourceFloor=geometry.sourceFloorZ??geometry.floorZ;
  return geometry.floorZ+(z-sourceFloor)*(geometry.nominalScale??1);
}
function showModelLayer(n,whole=false){
  const layers=ownIslandReport?.layers;
  if(!ready || !layers?.length)return;
  modelLayer=Math.min(layers.length,Math.max(1,Math.round(n)||1));
  modelSectionZ=whole?null:layers[modelLayer-1].sample_z_mm;
  if(whole)viewer.setSection(null);
  else viewer.setSection(nominalLayerZ(modelSectionZ,ownLayerGeometry),ownLayerGeometry.floorZ);
  syncLayerNavigation();
}
host.onMessage(m=>{
  if(m.supportShape){
    for(const [key,value] of Object.entries(m.supportShape)){
      const field=get(key);
      if(field.type==='checkbox')field.checked=!!value;
      else field.value=value??'';
    }
    for(const [key,target] of Object.entries(materialOverrides)){
      if(target in m.supportShape)get(key).value='';
    }
    showStemParameters();showProfileLowerContact();get('raftStyle').onchange();
  }
  if(m.restoreSupportMode){get('mode').value=m.restoreSupportMode;applySupportMode();}
  if(m.projectSettings)restoreProjectSettings(m.projectSettings);
  if(m.machines || m.projectBaseline!==undefined)reportProjectState('project_baseline',m.projectBaseline??0);
  if(m.projectSnapshot!==undefined)reportProjectState('project_snapshot',m.projectSnapshot,!!m.closing);
  if(m.pickedPrint)applyPickedPrint(m.pickedPrint);
  if(m.pickedResin)applyPickedResin(m.pickedResin);
  if(m.pickedPrinter!==undefined){
    const select=get('printers');
    if(select.value!==m.pickedPrinter && Array.from(select.options).some(o=>o.value===m.pickedPrinter)){
      select.value=m.pickedPrinter;select.onchange();
    }
    if(!m.pickedPrinter){showProfile('printers');focusPrepareField(get('pname'));}
  }
  if(m.symmetryPlanes)window.supportConnectionTools?.receivePlanes(m);
  if(m.faceRequest)tableTools.receiveFaces(m);
  if(m.done && !m.parts)tableTools.failed();
  if(m.groups){
    parts.forEach((p,i)=>{
      p.group=m.groups[p.id]??null;
      describePart(partSelector.children[i],p);
    });
    selectParts(m.selection);
    layoutPending=false;controls();
  }
  if(m.plateIdle)tableTools.failed();
  if(m.dialogClosed||m.plateIdle){layoutPending=false;controls();}
  if(m.done){
    layoutPending=false;
    if(!m.layerToken && m.ready===false && m.job!=='preview')forgetLayers();
    controls();
    if((m.job==='slice'||m.job==='slice_all') && m.ready && m.islandReport){
      viewer.clearIslandFrame();
      if(!m.supportMesh)viewer.discardSupports();
      if(!m.vertices && m.drilledParts?.length)
        viewer.setHollowSurface(new Float32Array(),new Uint32Array(),m.drilledParts);
      viewer.setSlicedContacts(m.autoMarks??[]);
      ownLayerGeometry=layerGeometry=m.layerGeometry;
      ownIslandReport=m.islandReport;setIslandReport(m.islandReport);
      const count=m.islandReport.layers.length;
      modelSliceToken=count?'model-'+(++layerSequence):null;
      showModelLayer(count);
    }
  }
  if(m.partVisibility){
    for(const p of parts)if(p.id in m.partVisibility)p.hidden=m.partVisibility[p.id];
    renderParts();selectParts([...selectedParts]);
  }
  if(m.partSettings){
    for(const p of parts)if(m.partSettings[p.id])p.settings=m.partSettings[p.id];
    renderParts();selectParts([...selectedParts]);
    if(m.settingsChanged){viewer.clearIslandFrame();dirty();}
  }
  if(m.parts){
    tableTools.partsChanged();
    if(m.repairApplyRequest!==repairRequest)clearRepairReports();
    forgetLayers();parts=m.parts;carryPoints=m.carryPoints;carryDrains=m.carryDrains??[];carrySupportLinks=m.carrySupportLinks??[];layoutResult=m.layoutResult??"";viewer.placement(m.plateOffset);
    document.body.classList.toggle('empty',!parts.length);
    if(!parts.length)tableTools.orbit();
    renderParts();
    selectParts(m.selection??(m.selected?[m.selected]:[]));
    get('layoutWarning').hidden=!m.layoutWarning;get('layoutWarning').textContent=m.layoutWarning;
  }
  if(m.repairReport && m.repairApplyRequest===repairRequest && (!m.repairModel || m.repairModel===get('model').value))reportRepair(m.repairReport,m.repairEdges,m.repairTotal);
  if(m.repairPreviewRequest===repairRequest && m.repairPreviewScene===viewer.token)showRepairPreview(m.repairPreview);
  if(m.externalOpened){
    forgetLayers();externalLayers=true;layerToken=m.layerToken;desiredLayer=m.startLayer??1;
    get('layersPage').classList.remove('without-job');
    get('externalLayerNote').hidden=false;get('ownLayers').hidden=!ready;
    layerPage(true);layerBusy(true);get('layerMessage').textContent='Чтение внешнего файла…';
  }
  if(m.layerToken&&m.layerToken===layerToken){
    if(m.layerExport){
      exportingLayer=false;
      get('exportLayer').disabled=!displayedLayer || waitingLayer || !mask.complete;
    }
    if((m.layerFrame || m.layerImage || m.layerError) && Number.isInteger(m.index)){
      waitingLayer=false;
      if(m.index+1!==desiredLayer || !!m.difference!==compareLayers || (m.threshold??null)!==maskThreshold()){requestLayer(desiredLayer);return;}
      if(m.layerError && compareLayers){
        compareLayers=false;
        get('compareLayers').setAttribute('aria-pressed','false');
        status('Ошибка сравнения слоёв. '+m.layerError);
        requestLayer(desiredLayer);return;
      }
    }
    if(m.layerError){
      stopLayerPlayback();clearMaskInspection();
      nativeMaskFrame=0;displayedLayer=0;get('differenceLegend').hidden=true;get('exportLayer').disabled=true;get('editLayerMask').disabled=true;get('editCtbParameters').disabled=true;
      get('islandList').disabled=true;get('islandMarks').setAttribute('hidden','');
      sourceBounds=sourceHistogram=null;
      get('histogramPanel').hidden=true;
      get('layersPage').classList.add('without-job');
      get('layerMessage').textContent=m.layerError+' Откройте файл нарезки ещё раз.';
      get('layerMask').hidden=true;get('maskTools').hidden=true;
      layerBusy(true);layerToken=null;waitingLayer=false;
    }
    if(m.fileAnalysis){
      setIslandReport(m.fileAnalysis);
      get('islandList').disabled=waitingLayer;
      rebuildIslandMarkers();drawIslandMarker();updateCupControls();
    }
    if(m.layerCups!==undefined){
      setCupReport(m.layerCups);
      if(!externalLayers)ownIslandReport={...(ownIslandReport??{}),cups:m.layerCups};
      rebuildIslandMarkers();drawIslandMarker();updateCupControls();
    }
    if(m.cupAnalysis){
      cupScanning=m.cupAnalysis==='running';
      if(cupScanning)get('cupStatus').textContent=externalLayers?'Проверка слоёв…':'Анализ присосок…';
      else if(m.cupAnalysis==='error' || m.cupAnalysis==='cancelled')get('cupStatus').textContent=m.cupAnalysis==='cancelled'?'Проверка отменена':'Ошибка проверки: '+(m.text||'ошибка');
      updateCupControls();
    }
    if(m.layerCount){
      if(m.fileGeometry&&(externalLayers||!layerGeometry))layerGeometry=m.fileGeometry;
      get('editCtbParameters').hidden=!m.layerName.toLowerCase().endsWith('.ctb');
      layerCount=m.layerCount;get('layerName').textContent=get('layerName').title=m.layerName;
      get('islandList').disabled=false;layerBusy(false);requestLayer(externalLayers?desiredLayer:modelLayer);
    }
    if(m.layerFrame || m.layerImage){
      if(displayedLayer!==m.index+1)clearMeasurement();
      displayedLayer=m.index+1;displayedDifference=!!m.difference;
      sourceBounds=m.layerBounds??null;sourceHistogram=m.layerHistogram??null;
      if(externalLayers&&!layerGeometry)layerGeometry={pixels:m.layerPixels};
      renderSourceHistogram();get('fitSection').disabled=!sourceBounds;
      get('fitSection').title=sourceBounds?'Подогнать вид под ненулевые исходные пиксели':'Исходный слой пуст';
      get('islandMarks').setAttribute('hidden','');
      get('layerMessage').textContent=sourceBounds?'':'Исходный слой пуст: ненулевых пикселей нет.';
      nativeMaskFrame=m.layerFrame || 0;
      mask.hidden=false;
      if(nativeMaskFrame){
        post({cmd:'mask_frame',token:layerToken,serial:nativeMaskFrame,pitch:analysisPitch()});
        get('maskTools').hidden=false;get('measureMask').disabled=false;
        get('exportLayer').disabled=exportingLayer;
        get('editLayerMask').disabled=false;get('editCtbParameters').disabled=false;
        updateAnalysisFrame();
        scheduleLayerPlayback();
      }else{
        loadMaskInspection(m.layerOriginal||(!m.difference&&m.threshold==null?m.layerImage:null));
        mask.src='data:image/png;base64,'+m.layerImage;
      }
      layerHeight='Z слоя '+m.z.toLocaleString('ru',{maximumFractionDigits:4})+' мм';
      layerExposure='Засветка '+m.exposure.toLocaleString('ru')+' с';
    }
    syncLayerNavigation();
  }
  desktopControls();
});

const viewport=get('maskViewport'), mask=get('layerMask');
let nativeMaskFrame=0;
let sourceHistogram=null, sourceBounds=null, sectionFit=false, sectionZoom=null;
const zoomLevels=[1,2,4,8,16];
let zoomIndex=0, panX=0, panY=0, drag=null;
let measuring=false, measureStart=null, measureEnd=null, measureHover=null;
const ruler=get('maskRuler'), measureInfo=get('maskMeasureInfo');
function clearMeasurement(){
  measureStart=measureEnd=measureHover=null;
  drawMeasurement();
}
function setMeasuring(enabled){
  measuring=enabled;
  if(enabled)setPixelPicking(false);
  get('measureMask').setAttribute('aria-pressed',String(enabled));
  viewport.classList.toggle('measuring',enabled);
  if(!enabled)clearMeasurement();else drawMeasurement();
}
function drawMeasurement(){
  const visible=measuring&&!mask.hidden&&showingLayers;
  const end=measureEnd||measureHover;
  ruler.toggleAttribute('hidden',!visible||!measureStart||!end);
  measureInfo.hidden=!visible;
  get('clearMaskMeasure').hidden=!visible||!measureStart;
  if(!visible)return;
  if(!measureStart||!end){measureInfo.textContent=measureStart?'Укажите вторую точку · Esc — выход':'Укажите две точки · Shift + перетаскивание для сдвига';return;}
  const scale=parseFloat(mask.style.width)/mask.naturalWidth;
  const left=parseFloat(mask.style.left),top=parseFloat(mask.style.top);
  const a=[left+measureStart[0]*scale,top+measureStart[1]*scale];
  const b=[left+end[0]*scale,top+end[1]*scale];
  const line=ruler.querySelector('line'),circles=ruler.querySelectorAll('circle');
  for(const [key,value] of Object.entries({x1:a[0],y1:a[1],x2:b[0],y2:b[1]}))line.setAttribute(key,value);
  [a,b].forEach((p,i)=>{circles[i].setAttribute('cx',p[0]);circles[i].setAttribute('cy',p[1]);});
  const spec=layerGeometry;
  const dx=end[0]-measureStart[0],dy=end[1]-measureStart[1];
  const valid=spec?.bed?.slice(0,2).every(v=>Number.isFinite(v)&&v>0)&&spec?.pixels?.slice(0,2).every(v=>Number.isFinite(v)&&v>0);
  measureInfo.textContent=(valid?mm.format(Math.hypot(dx*spec.bed[0]/spec.pixels[0],dy*spec.bed[1]/spec.pixels[1]))+' мм':'Размер в мм недоступен')+' · '+mm.format(Math.hypot(dx,dy))+' пкс · Esc — выход';
}
function measurementPoint(e){
  const rect=mask.getBoundingClientRect();
  const x=(e.clientX-rect.left)*mask.naturalWidth/rect.width;
  const y=(e.clientY-rect.top)*mask.naturalHeight/rect.height;
  return x>=0&&y>=0&&x<=mask.naturalWidth&&y<=mask.naturalHeight?[x,y]:null;
}
// Pan offsets are in source pixels so resizing the viewport preserves the inspected point.
function maskFit(){
  return Math.min(Math.max(1,viewport.clientWidth-32)/mask.naturalWidth,
                  Math.max(1,viewport.clientHeight-32)/mask.naturalHeight);
}
function maskScale(){return maskFit()*(sectionZoom??zoomLevels[zoomIndex]);}
function drawMask(){
  if(mask.hidden||!mask.naturalWidth||!viewport.clientWidth||!viewport.clientHeight)return;
  const w=viewport.clientWidth,h=viewport.clientHeight;
  const scale=maskScale();
  const width=mask.naturalWidth*scale,height=mask.naturalHeight*scale;
  const boundX=Math.max(0,(width-w)/(2*scale)),boundY=Math.max(0,(height-h)/(2*scale));
  if(!sectionFit&&sectionZoom==null){panX=Math.max(-boundX,Math.min(boundX,panX));panY=Math.max(-boundY,Math.min(boundY,panY));}
  mask.style.width=width+'px';mask.style.height=height+'px';
  mask.style.left=((w-width)/2+panX*scale)+'px';mask.style.top=((h-height)/2+panY*scale)+'px';
  drawIslandMarker();
  drawMeasurement();
  viewport.classList.toggle('can-pan',boundX>0||boundY>0);
  get('zoomFit').textContent=mm.format(sectionZoom??zoomLevels[zoomIndex])+'×';
  get('zoomOut').disabled=sectionZoom==null&&zoomIndex===0;get('zoomIn').disabled=sectionZoom==null&&zoomIndex===zoomLevels.length-1;
}
function resetMask(){
  if(nativeMaskFrame)post({cmd:'mask_camera',token:layerToken,serial:nativeMaskFrame});
  sectionFit=false;sectionZoom=null;zoomIndex=0;panX=panY=0;drawMask();}
function fitMaskSection(){
  if(!sourceBounds||mask.hidden||!mask.naturalWidth){get('layerMessage').textContent='Слой пуст: ненулевых пикселей нет.';return;}
  const [x0,y0,x1,y1]=sourceBounds;
  sectionFit=true;
  sectionZoom=Math.min(Math.max(1,viewport.clientWidth-48)/(x1-x0),Math.max(1,viewport.clientHeight-48)/(y1-y0))/maskFit();
  panX=mask.naturalWidth/2-(x0+x1)/2;panY=mask.naturalHeight/2-(y0+y1)/2;
  drawMask();
}
get('fitSection').onclick=fitMaskSection;
function zoomMask(step,x=0,y=0){
  if(mask.hidden || !mask.naturalWidth)return;
  const previous=maskScale();
  if(sectionZoom!=null){sectionZoom=Math.max(1,sectionZoom*Math.pow(2,step));sectionFit=false;}
  else zoomIndex=Math.max(0,Math.min(zoomLevels.length-1,zoomIndex+step));
  const shift=1/maskScale()-1/previous;
  panX+=x*shift;panY+=y*shift;drawMask();
}
mask.onload=()=>{
  if(mask.hidden)return;
  get('maskTools').hidden=false;get('measureMask').disabled=false;
  get('exportLayer').disabled=waitingLayer||exportingLayer;
  get('editLayerMask').disabled=waitingLayer;get('editCtbParameters').disabled=waitingLayer;
  get('differenceLegend').hidden=!displayedDifference;
  get('differenceLayers').textContent=displayedLayer===1?'Пустая маска → 1':'Слои '+(displayedLayer-1)+' → '+displayedLayer;
  if(sectionFit){if(sourceBounds)fitMaskSection();else resetMask();}else drawMask();scheduleLayerPlayback();
};
mask.onerror=()=>{stopLayerPlayback();clearMaskInspection();};
new ResizeObserver(()=>{if(sectionFit&&sourceBounds)fitMaskSection();else drawMask();}).observe(viewport);
get('zoomIn').onclick=()=>zoomMask(1);get('zoomOut').onclick=()=>zoomMask(-1);
get('zoomFit').onclick=resetMask;
get('measureMask').onclick=()=>{setMeasuring(!measuring);viewport.focus();};
get('clearMaskMeasure').onclick=()=>{clearMeasurement();viewport.focus();};
new MutationObserver(()=>{if(mask.hidden)setMeasuring(false);}).observe(mask,{attributes:true,attributeFilter:['hidden']});
viewport.onwheel=e=>{
  if(mask.hidden||!e.deltaY)return;
  e.preventDefault();
  const rect=viewport.getBoundingClientRect();
  zoomMask(-Math.sign(e.deltaY),e.clientX-rect.left-rect.width/2,e.clientY-rect.top-rect.height/2);
};
viewport.onpointerdown=e=>{
  if(mask.hidden)return;
  if(e.button===0&&pixelPicking&&!e.shiftKey){inspectMaskPixel(e);e.preventDefault();return;}
  if(e.button===0&&measuring&&!e.shiftKey){
    const point=measurementPoint(e);
    viewport.focus();
    if(!point)return;
    if(!measureStart||measureEnd){measureStart=point;measureEnd=null;measureHover=null;}
    else{measureEnd=point;measureHover=null;}
    drawMeasurement();e.preventDefault();return;
  }
  if((e.button!==0&&e.button!==1)||!viewport.classList.contains('can-pan'))return;
  viewport.focus();viewport.setPointerCapture(e.pointerId);
  drag=[e.clientX,e.clientY];
};
viewport.onpointermove=e=>{
  if(pixelPicking)inspectMaskPixel(e);
  if(drag){
    const scale=maskScale();
    panX+=(e.clientX-drag[0])/scale;panY+=(e.clientY-drag[1])/scale;
    drag=[e.clientX,e.clientY];drawMask();
  }
  else if(measuring&&measureStart&&!measureEnd){measureHover=measurementPoint(e);drawMeasurement();}
};
viewport.onpointerup=e=>{if(viewport.hasPointerCapture(e.pointerId))viewport.releasePointerCapture(e.pointerId);drag=null;};
viewport.onpointercancel=()=>{drag=null;};
viewport.onpointerleave=()=>{if(!drag){measureHover=null;drawMeasurement();}};
viewport.onlostpointercapture=()=>{drag=null;};
viewport.onkeydown=e=>{
  if(mask.hidden)return;
  switch(e.key){
    case 'Home':case 'End':requestLayer(e.key==='Home'?1:layerCount);break;
    case 'PageUp':case 'PageDown':requestLayer(desiredLayer+(e.key==='PageDown'?1:-1));break;
    case ' ':if(!e.repeat)toggleLayerPlayback();break;
    case 'Escape':stopLayerPlayback();setPixelPicking(false);setMeasuring(false);break;
    case 'Delete':case 'Backspace':if(!measuring)return;clearMeasurement();break;
    case '+':case '=':zoomMask(1);break;
    case '-':zoomMask(-1);break;
    case '0':resetMask();break;
    case 'ArrowLeft':panX+=48/maskScale();drawMask();break;
    case 'ArrowRight':panX-=48/maskScale();drawMask();break;
    case 'ArrowUp':panY+=48/maskScale();drawMask();break;
    case 'ArrowDown':panY-=48/maskScale();drawMask();break;
    default:return;
  }
  e.preventDefault();
};

// Inspection is display-only. Retain at most the current original mask; never
// sample comparison colors, thresholded pixels or a scaled rendering.
let pixelPicking=false,binaryMask=false,sourceMask=null,sourceCanvas=null;
let inspectionGeneration=0,playingLayers=false,playbackTimer=null;
function clearMaskInspection(){
  inspectionGeneration++;
  if(sourceMask){sourceMask.onload=sourceMask.onerror=null;sourceMask.src='';}
  sourceMask=null;
  if(sourceCanvas){sourceCanvas.width=sourceCanvas.height=0;sourceCanvas=null;}
  get('maskPixelInfo').textContent='Наведите на исходный пиксель · X/Y от 0';
}
function loadMaskInspection(encoded){
  clearMaskInspection();
  if(!encoded)return;
  const generation=inspectionGeneration,image=new Image();
  sourceMask=image;
  image.onload=()=>{
    if(generation!==inspectionGeneration)return;
    scheduleLayerPlayback();
  };
  image.onerror=()=>{if(generation===inspectionGeneration){stopLayerPlayback();clearMaskInspection();}};
  image.src='data:image/png;base64,'+encoded;
}
function originalMaskCanvas(){
  if(!sourceMask?.complete||!sourceMask.naturalWidth||waitingLayer)return null;
  if(!sourceCanvas){
    sourceCanvas=document.createElement('canvas');
    sourceCanvas.width=sourceCanvas.height=1;
  }
  return sourceCanvas;
}
function setPixelPicking(enabled){
  pixelPicking=enabled;
  if(enabled)setMeasuring(false);
  get('pickMaskPixel').setAttribute('aria-pressed',String(enabled));
  get('maskPixelInfo').hidden=!enabled;
  viewport.classList.toggle('pixel-picking',enabled);
}
function inspectMaskPixel(e){
  const canvas=originalMaskCanvas(),point=measurementPoint(e);
  if(!canvas||!point){get('maskPixelInfo').textContent='Вне исходной маски';return;}
  const x=Math.floor(point[0]),y=Math.floor(point[1]);
  if(x>=sourceMask.naturalWidth||y>=sourceMask.naturalHeight){get('maskPixelInfo').textContent='Вне исходной маски';return;}
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  ctx.imageSmoothingEnabled=false;
  ctx.drawImage(sourceMask,x,y,1,1,0,0,1,1);
  const value=ctx.getImageData(0,0,1,1).data[0];
  get('maskPixelInfo').textContent=`X ${x} · Y ${y} · ${value}/255 (${mm.format(value/255*100)} %)`;
}
function setBinaryMask(enabled){
  binaryMask=enabled;
  get('binaryMaskToggle').setAttribute('aria-pressed',String(enabled));
  get('binaryThresholdLabel').hidden=!enabled;
}
function maskThreshold(){
  if(!binaryMask)return null;
  const n=Number(get('binaryThreshold').value);
  return Math.max(0,Math.min(255,Number.isFinite(n)?Math.round(n):128));
}
function renderBinaryMask(){
  get('binaryThreshold').value=maskThreshold();
  if(binaryMask&&layerToken&&layerCount)requestLayer(desiredLayer);
}
function stopLayerPlayback(){
  playingLayers=false;clearTimeout(playbackTimer);playbackTimer=null;
  syncLayerNavigation();
}
function scheduleLayerPlayback(){
  if(!playingLayers||playbackTimer!==null||waitingLayer)return;
  if(!nativeMaskFrame && (!mask.complete||!sourceMask?.complete||!sourceMask.naturalWidth))return;
  if(!showingLayers||!layerToken||displayedLayer>=layerCount){stopLayerPlayback();return;}
  const token=layerToken,index=displayedLayer;
  playbackTimer=setTimeout(()=>{
    playbackTimer=null;
    if(!playingLayers||token!==layerToken||!showingLayers){stopLayerPlayback();return;}
    requestLayer(index+1,true);
  },250);
}
get('pickMaskPixel').onclick=()=>{setPixelPicking(!pixelPicking);viewport.focus();};
get('binaryMaskToggle').onclick=()=>{
  const enabled=!binaryMask;
  if(enabled&&compareLayers){compareLayers=false;get('compareLayers').setAttribute('aria-pressed','false');}
  setBinaryMask(enabled);
  if(layerToken&&layerCount)requestLayer(desiredLayer);
};
get('binaryThreshold').oninput=renderBinaryMask;
function toggleLayerPlayback(){
  if(playingLayers){stopLayerPlayback();return;}
  if(!showingLayers||!layerToken||!layerCount)return;
  playingLayers=true;syncLayerNavigation();
  if(displayedLayer>=layerCount)requestLayer(1,true);else scheduleLayerPlayback();
}
// Native tab switches and new jobs both stop a pending playback timer.
if(typeof document!=='undefined')document.addEventListener('visibilitychange',()=>{if(document.hidden)stopLayerPlayback();});

// All counts describe the original codec grayscale, independent of display mode.
function renderSourceHistogram(){
  get('histogramPanel').hidden=!sourceHistogram;
  if(typeof window!=='undefined' && window.syncLayerHistogram){window.syncLayerHistogram();return;}
  if(!sourceHistogram)return;
  const peak=Math.max(...sourceHistogram,1), scale=76/Math.log1p(peak);
  const bars=sourceHistogram.map((n,i)=>{const y=80-Math.log1p(n)*scale;return `M${i*2} 80V${y}h1.7V80Z`;}).join('');
  get('histogramBars').setAttribute('d',bars);updateHistogramLevel();
}
function updateHistogramLevel(){
  if(!sourceHistogram)return;
  const level=Math.max(0,Math.min(255,Math.round(Number(get('histogramLevel').value)||0)));
  get('histogramLevel').value=level;
  const count=sourceHistogram[level],total=sourceHistogram.reduce((a,b)=>a+b,0);
  get('histogramValue').textContent=level+'/255 · '+count.toLocaleString('ru')+' пикселей · '+mm.format(total?count/total*100:0)+' %';
}
get('histogramLevel').oninput=updateHistogramLevel;
get('histogramChart').onpointermove=e=>{
  const box=e.currentTarget.getBoundingClientRect();
  get('histogramLevel').value=Math.max(0,Math.min(255,Math.floor((e.clientX-box.left)/box.width*256)));
  updateHistogramLevel();
};

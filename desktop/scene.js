const host=window.liquidDesktop;
const get=id=>document.getElementById(id),post=m=>host.postMessage(m);
let machines={},db,transfer,active=false,ready=false;
let drainPlugOptions=0, cavityBlockKey;
let selectedSupportStem=null;
let contactBatchSelectionKey=null;
function syncFooter(){
  get('workspaceStatus').hidden=!get('state').textContent && !get('dimensions').textContent;
}
function status(text){get('state').textContent=text;syncFooter();}
function controls(){
  get('settings').disabled=active;
  get('cavitySpacingField').hidden=!get('cavitySupports').checked;
  viewer.refreshView();
  const calibration=parts.length && calibrationPlateActive();
  const supportMode=get('mode').value;
  get('slice').disabled=active||!db||!viewer.token||(!calibration&&supportMode==='manual'&&!viewer.points.length);
  get('preview').hidden=!!calibration||supportMode==='none';
  get('preview').disabled=get('slice').disabled||get('preview').hidden;
  get('preview').textContent=viewer.showsSupports?'Скрыть опоры':viewer.hasSupports?'Показать опоры':'Рассчитать опоры';
  get('preview').setAttribute('aria-pressed',String(viewer.showsSupports));
  get('upload').disabled=active||!ready;
  get('undo').disabled=active||!viewer.points.length;
  desktopControls();
  get('count').textContent='Точек опоры: '+viewer.points.length;
  get('manualSupportHint').hidden=!viewer.token||supportMode!=='manual'||!!viewer.points.length||viewer.hasIslandFrame;
  get('drainCount').hidden=!viewer.drains.length;
  get('drainCount').textContent='Отверстия: '+viewer.drains.length;
  get('clearDrains').hidden=get('clearDrains').disabled=!viewer.drains.length;
  get('drainMode').disabled=!viewer.token||window.plateLocked;
  if(window.plateLocked)for(const id of ['undo','clearDrains','bakeCavity'])get(id).disabled=true;
  const cavityPart=selectedCavityPart();
  const cavityLocked=!cavityPart||window.plateLocked||active||!!transfer||layoutPending||fieldEdits||showingLayers||tableTools.dragging()||!viewer.token;
  get('bakeCavity').disabled=cavityLocked;
  syncCavityBlocks(cavityPart,cavityLocked);
  get('drainHint').hidden=!viewer.draining;
  get('drainMode').textContent=viewer.draining?'Завершить разметку':'Поставить отверстия';
  get('drainMode').setAttribute('aria-pressed',String(viewer.draining));
  const plug=get('drainPlug'),count=viewer.drains.length;
  get('drainPlugFields').hidden=!count;
  if(drainPlugOptions!==count){
    const selected=plug.selectedIndex;
    plug.replaceChildren(...viewer.drains.map((_,i)=>new Option('Отверстие '+(i+1),i)));
    plug.selectedIndex=Math.min(Math.max(0,selected),count-1);
    drainPlugOptions=count;
  }
  syncDrainPreview();
}
function invalidateSlice(){
  if(ready||externalLayers)post({cmd:'invalidate_slice'});
  ready=false;
  forgetLayers();
}
function dirty(){window.geometryDiagnostics?.clearCavities();invalidateSlice();if(viewer.hasSupports)status('Параметры изменились. Пересчитайте опоры.');viewer.discardSupports(true);controls();}
const viewer=meshEditor(get('view'),dirty,(points,drains,token,previousMode,supportLinks)=>{
  post({cmd:'remember_marks',token,previousMode,selection:[...selectedParts],points,drains,supportLinks});
},trySelectSupportStem);
function model(){
  transfer=null;viewer.clear();dirty();get('dimensions').textContent='';syncFooter();
  if(!get('model').value){status('');return;}
  status('Загрузка геометрии…');post({cmd:'model',model:get('model').value});
}
get('model').onchange=model;
function refreshModels(){if(!active&&!transfer)post({cmd:'models'});}
get('fitBed').onclick=()=>viewer.fitBed();
function setOverhangs(on){
  viewer.showOverhangs(on);get('overhangs').setAttribute('aria-pressed',String(on));
  contactEditorControls();
}
get('overhangs').onclick=()=>setOverhangs(get('overhangs').getAttribute('aria-pressed')!=='true');
get('islandContact').onclick=()=>{
  window.supportRegionTools?.reset();
  viewer.addIslandContact(get('mode').value);
  get('mode').value='manual';get('diameter').dataset.edited='true';applySupportMode(true);
  status('Щёлкните поверхность модели в отмеченной области, затем нарежьте ещё раз.');
  get('view').focus();
};
get('store').onclick=()=>{if(viewer.token&&get('diameter').reportValidity())
  post({cmd:'save_points',token:viewer.token,diameter:get('diameter').value,points:viewer.points});};
get('iso').onclick=()=>viewer.view(false);get('under').onclick=()=>viewer.view(true);get('undo').onclick=()=>viewer.undo();
function applySupportMode(placePoints=false){
  const m=get('mode').value;viewer.mode(m,placePoints);get('contacts').hidden=m!=='manual';
  get('densityField').hidden=m!=='auto';get('supportSettings').hidden=m==='none';
  get('supportPasses').hidden=m!=='auto';
  if(m!=='auto')get('supportPasses').open=false;
  if(!get('diameter').dataset.edited)get('diameter').value=m==='manual'?.6:.4;
  dirty();
}
function profileStemDiameter(){
  return Number(get('owPillar').value || get('pillarDiameter').value);
}
function contactStemDiameter(mark){
  return mark?.[8] || profileStemDiameter();
}
function profileContactDiameter(mark){
  const face=mark?.[0],part=parts.find(p=>face>=p.first && face<p.end);
  return Number(part?.settings?.diameter??(get('owContact').value || get('diameter').value));
}
function selectedSupportStemIndex(){
  if(!selectedSupportStem || selectedSupportStem.token!==viewer.token)return -1;
  return viewer.points.findIndex(p=>selectedSupportStem.anchor.every((value,i)=>value===p[i]));
}
function closeSupportStemEditor(){
  selectedSupportStem=null;viewer.highlightSupportStem(-1);get('supportStemEditor').hidden=true;
}
function focusSupportScene(){
  const view=get('view');
  view.focus();window.focusPrepareField?.(view);
}
function supportStemControls(locked){
  const pillar=get('supportStyle').value==='pillar', mode=get('mode').value;
  const available=pillar && !viewer.draining && !viewer.editingContacts;
  const canPick=available && mode==='manual' && viewer.hasVisibleSupportStems;
  const index=selectedSupportStemIndex();
  get('editAutoSupportStems').hidden=!available || mode!=='auto' || !viewer.hasAutoContacts;
  get('editAutoSupportStems').disabled=locked;
  get('supportStemHint').hidden=!canPick || index>=0;
  if(!available || mode!=='manual' || index<0){closeSupportStemEditor();return;}
  viewer.highlightSupportStem(index);
  const mark=viewer.points[index],local=mark[8],profile=profileStemDiameter();
  const field=get('supportStemDiameter');
  field.disabled=get('applySupportStem').disabled=get('closeSupportStem').disabled=locked;
  get('resetSupportStem').disabled=locked || !local;
  field.min=mark[3] || profileContactDiameter(mark);
  const value=local || profile;
  if(selectedSupportStem.diameter!==value){
    selectedSupportStem.diameter=value;field.value=value;
  }
  get('supportStemSource').textContent=local
    ? 'Индивидуальный диаметр. В профиле '+profile.toLocaleString('ru-RU')+' мм.'
    : 'Диаметр из действующего профиля.';
  get('supportStemEditor').hidden=false;
}
function trySelectSupportStem(x,y){
  if((get('supportStemHint').hidden && get('supportStemEditor').hidden) || get('sideSupports').hidden ||
    get('supportStyle').value!=='pillar' || !viewer.hasVisibleSupportStems)return false;
  const index=viewer.pickSupportStem(x,y,i=>viewer.points[i][8]||profileStemDiameter());
  if(index<0){if(selectedSupportStem){closeSupportStemEditor();controls();}return false;}
  selectedSupportStem={token:viewer.token,anchor:viewer.points[index].slice(0,3)};
  const field=get('supportStemDiameter');
  controls();window.focusPrepareField?.(field);
  return true;
}
function applySupportStem(reset=false){
  const index=selectedSupportStemIndex(),field=get('supportStemDiameter');
  if(index<0 || field.disabled)return;
  if(reset && profileStemDiameter()<Number(field.min)){
    status('Сначала уменьшите диаметр контакта до диаметра стойки из профиля.');
    return;
  }
  if(!reset && !field.reportValidity())return;
  const value=reset?0:field.valueAsNumber;
  if(viewer.setSupportStem(index,value)){focusSupportScene();prepare('preview');}
}
get('applySupportStem').onclick=()=>applySupportStem();
get('resetSupportStem').onclick=()=>applySupportStem(true);
get('closeSupportStem').onclick=()=>{closeSupportStemEditor();controls();focusSupportScene();};
get('supportStemDiameter').addEventListener('keydown',e=>{
  if(e.key==='Enter'){e.preventDefault();applySupportStem();}
});
get('editAutoSupportStems').onclick=()=>{
  if(!viewer.adoptAutoContacts())return;
  window.supportRegionTools?.reset();
  tableTools.orbit();
  get('mode').value='manual';get('diameter').dataset.edited='true';
  applySupportMode();focusSupportScene();prepare('preview');
};
const contactSelectionHints={
  box:'Растяните рамку левой кнопкой мыши.',
  polygon:'Щелчками поставьте минимум три вершины. Щёлкните первую вершину или нажмите Enter, чтобы замкнуть контур.',
  lasso:'Обведите участок, удерживая левую кнопку мыши. Отпустите кнопку, чтобы замкнуть контур.'
};
function contactBatchControls(locked){
  const shape=get('contactSelectionShape'), hint=get('contactBatchHint');
  shape.disabled=locked;
  shape.value=viewer.contactSelectionShape;
  const instruction=contactSelectionHints[shape.value];
  if(hint.textContent!==instruction)hint.textContent=instruction;
  const indices=viewer.selectedContacts, input=get('contactBatchTip');
  const key=indices.join(',');
  if(contactBatchSelectionKey!==key){
    contactBatchSelectionKey=key;
    input.value='';
    input.setCustomValidity('');
    get('contactSelectionCount').textContent='Выбрано контактов: '+indices.length;
    get('contactBatchNotice').textContent='';
  }
  input.max=indices.reduce((max,index)=>Math.min(max,contactStemDiameter(viewer.points[index])),2);
  const disabled=locked || !indices.length;
  input.disabled=get('applyContactBatchTip').disabled=get('deleteContactBatch').disabled=get('clearContactSelection').disabled=disabled;
  get('resetContactBatchTip').disabled=disabled || !indices.some(index=>viewer.points[index]?.[3]);
}
function contactEditorControls(locked){
  const open=viewer.editingContacts, index=viewer.selectedContact, button=get('editSupportContacts');
  const add=get('islandContact');
  add.hidden=!viewer.hasIslandFrame;
  const needsPreview=get('mode').value==='auto' && !viewer.knownAutoContacts;
  const place=get('placeSupportPoints');
  place.hidden=get('mode').value!=='manual' || open || viewer.hasIslandFrame;
  if(locked!==undefined)place.disabled=locked || !viewer.token;
  if(locked!==undefined)add.disabled=locked || needsPreview;
  add.title=needsPreview?'Сначала рассчитайте опоры':get('mode').value==='none'?'Включить ручные опоры с подъёмом из профиля печати':'Поставить ручную точку, сохранив существующие контакты';
  const canEdit=get('mode').value==='auto'?viewer.hasAutoContacts:get('mode').value==='manual' && viewer.points.length>0;
  button.hidden=!open && !canEdit;
  if(locked!==undefined)button.disabled=locked;
  button.setAttribute('aria-expanded',String(open));
  button.textContent=open?'Завершить правку':'Править контакты…';
  get('contactEditor').hidden=!open;
  const batch=open && viewer.contactBatch, toggle=get('contactBatchMode');
  toggle.setAttribute('aria-pressed',String(batch));
  get('contactBatchEditor').hidden=!batch;
  get('singleContactEditor').hidden=batch;
  if(!batch)contactBatchSelectionKey=null;
  if(!open)return;
  const disabled=button.disabled || !viewer.points.length;
  toggle.disabled=disabled;
  if(batch){contactBatchControls(button.disabled);return;}
  for(const id of ['contactIndex','contactTip','moveContact','deleteContact','lowerContactShape','lowerContactDiameter','lowerContactDepth','lowerContactCount']){
    get(id).disabled=disabled;
  }
  get('contactIndex').max=viewer.points.length;
  get('contactIndex').value=index+1;
  get('contactTip').value=viewer.points[index]?.[3]||'';
  get('lowerContactFields').hidden=get('supportStyle').value!=='pillar' || get('buildPlateOnly').value==='1';
  const mark=viewer.points[index],lower=mark?.[4]?mark.slice(4,8):[];
  get('lowerContactShape').value=lower[0]??0;
  for(const [i,id] of ['lowerContactDiameter','lowerContactDepth','lowerContactCount'].entries()){
    const field=get(id),preset=get('profile'+id[0].toUpperCase()+id.slice(1));
    field.value=lower[i+1]??preset.value;
    field.closest('label').hidden=!lower.length;
  }
  get('contactTip').placeholder=profileContactDiameter(mark);
  const moving=viewer.movingContact;
  get('moveContact').setAttribute('aria-pressed',String(moving));
  get('contactHint').textContent=moving?'Щёлкните новое место контакта на модели.':'Выберите точку на модели или укажите её номер.';
}
get('editSupportContacts').onclick=()=>{
  window.supportRegionTools?.reset();
  if(viewer.editingContacts){
    viewer.endContactEdit();tableTools.orbit();controls();return;
  }
  if(!viewer.beginContactEdit())return;
  get('mode').value='manual';get('diameter').dataset.edited='true';
  applySupportMode(true);if(!viewer.hasIslandFrame)viewer.view(true);controls();
};
get('contactBatchMode').onclick=()=>{
  viewer.setContactBatch(!viewer.contactBatch);
  focusSupportScene();
};
get('contactSelectionShape').onchange=e=>{
  viewer.setContactSelectionShape(e.target.value);
  contactEditorControls();
  focusSupportScene();
};
function applyContactBatchTip(reset=false){
  const action=get(reset?'resetContactBatchTip':'applyContactBatchTip');
  if(!viewer.contactBatch || action.disabled)return;
  const input=get('contactBatchTip'), notice=get('contactBatchNotice');
  notice.textContent='';
  const marks=viewer.selectedContacts.map(index=>viewer.points[index]);
  if(reset){
    if(marks.some(mark=>contactStemDiameter(mark)<profileContactDiameter(mark))){
      notice.textContent='Диаметр из профиля больше диаметра стойки у одного или нескольких контактов.';
      return;
    }
  }else{
    input.max=marks.reduce((max,mark)=>Math.min(max,contactStemDiameter(mark)),2);
    if(!input.reportValidity())return;
    if(input.value===''){
      notice.textContent='Введите диаметр наконечника.';
      input.focus();window.focusPrepareField?.(input);
      return;
    }
  }
  if(viewer.setSelectedContactTip(reset?undefined:input.valueAsNumber)){
    input.value='';
    focusSupportScene();
  }
}
get('applyContactBatchTip').onclick=()=>applyContactBatchTip();
get('resetContactBatchTip').onclick=()=>applyContactBatchTip(true);
get('contactBatchTip').addEventListener('keydown',e=>{
  if(e.key==='Enter'){e.preventDefault();applyContactBatchTip();}
});
get('deleteContactBatch').onclick=()=>{viewer.deleteSelectedContacts();focusSupportScene();};
get('clearContactSelection').onclick=()=>{viewer.clearContactSelection();focusSupportScene();};
get('placeSupportPoints').onclick=()=>{
  tableTools.manual(true,true);
  const view=get('view');
  view.focus();
  window.focusPrepareField?.(view);
};
get('contactIndex').onchange=e=>{
  if(viewer.contactBatch)return;
  if(!e.target.value || !e.target.reportValidity()){contactEditorControls();return;}
  viewer.selectContact(e.target.valueAsNumber-1);
};
get('contactTip').onchange=e=>{
  if(viewer.contactBatch)return;
  const input=e.target;
  const mark=viewer.points[viewer.selectedContact];
  const shaft=contactStemDiameter(mark);
  input.max=Math.min(2,shaft);
  if(input.value==='' && shaft<profileContactDiameter(mark)){
    status('Диаметр контакта из профиля больше диаметра этой стойки.');
    contactEditorControls();return;
  }
  if(!input.reportValidity()){contactEditorControls();return;}
  viewer.setContactTip(input.value===''?undefined:input.valueAsNumber);
};
for(const id of ['lowerContactShape','lowerContactDiameter','lowerContactDepth','lowerContactCount']){
  get(id).onchange=()=>{
    if(viewer.contactBatch)return;
    const shape=Number(get('lowerContactShape').value);
    const fields=['lowerContactDiameter','lowerContactDepth','lowerContactCount'].map(get);
    if(shape && !fields.every(field=>field.reportValidity()))return;
    viewer.setLowerContact(shape?[shape,...fields.map(field=>field.valueAsNumber)]:null);
  };
}
get('moveContact').onclick=()=>{viewer.toggleContactMove();get('view').focus();};
get('deleteContact').onclick=()=>viewer.deleteContact();
get('view').addEventListener('keydown',e=>{
  if(e.key==='Escape' && viewer.movingContact){
    viewer.toggleContactMove();e.preventDefault();
  }
});
get('mode').onchange=()=>applySupportMode(true);
get('drainMode').onclick=()=>{
  window.geometryDiagnostics?.clearFaces();
  if(viewer.draining)viewer.mode(get('mode').value);
  else{
    selectParameterTab(get('sideHollowTab'));
    if(ready){modelSectionZ=null;viewer.setSection(null);}
    else viewer.discardSupports(true);
    viewer.drainMode(true);
    get('drainMode').focus();
  }
  controls();
};
get('clearDrains').onclick=()=>{viewer.clearDrains();controls();};
get('drainPlug').onchange=()=>viewer.refreshView();
function drainGeometry(){
  const rotation=get('drainRotation'),tip=get('drainTip'),count=get('drainCustomSides');
  if(!rotation.validity.valid || !tip.validity.valid)throw Error('Проверьте поворот и диаметр дренажа.');
  if(!count.disabled && !count.validity.valid)throw Error('Укажите целое число сторон от 3 до 64.');
  const sides=count.disabled ? Number(get('drainSides').value)||20 : count.valueAsNumber;
  const through=get('drainThrough').checked;
  return {sides,rotation:rotation.valueAsNumber||0,
          tip_diameter:tip.value===''?null:tip.valueAsNumber,through,limit_depth:through && get('drainLimitDepth').checked};
}
function drainDepthIgnored(){
  return get('drainThrough').checked && !get('drainLimitDepth').checked;
}
function drainDepthValue(){
  const field=get('drainDepth');
  return drainDepthIgnored() && !field.validity.valid ? 6 : field.valueAsNumber;
}
function syncDrainGeometryFields(){
  const count=get('drainCustomSides');
  count.closest('label').hidden=count.disabled=get('drainSides').value!=='0';
  get('drainLimitDepth').disabled=!get('drainThrough').checked;
  get('drainDepth').closest('label').hidden=drainDepthIgnored();
}
get('drainSides').oninput=get('drainSides').onchange=syncDrainGeometryFields;
get('drainThrough').onchange=get('drainLimitDepth').onchange=syncDrainGeometryFields;
function drainPlugAction(cmd){
  const fields=['drainDiameter','drainDepth','hollow','hollowQuality','plugClearance','cavityClose'].map(get);
  if(!fields.every(field=>field.id==='drainDepth' && drainDepthIgnored() || field.reportValidity()))return;
  const [diameter,,wall,quality,plugClearance,close]=fields.map(field=>field.valueAsNumber);
  try{edit(cmd,{token:viewer.token,index:get('drainPlug').selectedIndex,diameter,depth:drainDepthValue(),wall,quality,close,plugClearance,drainGeometry:drainGeometry()});}
  catch(error){status(error.message);}
}
get('addDrainPlug').onclick=()=>drainPlugAction('add_drain_plug');
get('exportDrainPlug').onclick=()=>drainPlugAction('export_drain_plug');
function selectedCavityPart(){
  return typeof selectedParts!=='undefined' && selectedParts.size===1?parts.find(part=>selectedParts.has(part.id)&&!part.hidden):undefined;
}
function cavityBlockInputs(){
  return ['X','Y','Z','Width','Depth','Height'].map(suffix=>get('cavityBlock'+suffix));
}
function loadCavityBlock(){
  const part=selectedCavityPart(), picker=get('cavityBlock');
  const row=part?.settings?.cavityBlocks?.[picker.value]??[0,0,0,5,5,5];
  cavityBlockInputs().forEach((field,i)=>{field.value=row[i];});
  get('saveCavityBlock').textContent=picker.value===''?'Добавить блок':'Сохранить блок';
  get('removeCavityBlock').disabled=picker.value==='';
}
function syncCavityBlocks(part,locked){
  const editor=get('cavityBlockEditor');
  editor.hidden=!part;
  editor.disabled=locked;
  const blocks=part?.settings?.cavityBlocks??[];
  const key=JSON.stringify([part?.id,blocks]);
  if(key===cavityBlockKey)return;
  cavityBlockKey=key;
  get('cavityBlockHint').textContent=part
    ? 'Координаты от начала габарита исходной модели, до поворота и масштаба.'
    : 'Выберите одну видимую модель на столе.';
  if(!part)return;
  get('cavityBlock').replaceChildren(new Option('Новый блок',''),
    ...blocks.map((row,i)=>new Option('Блок '+(i+1)+' · '+row.slice(0,3).join(' / '),i)));
  loadCavityBlock();
}
function applyCavityBlock(remove=false){
  const part=selectedCavityPart();
  if(!part)return;
  const blocks=[...(part.settings?.cavityBlocks??[])], selected=get('cavityBlock').value;
  const fields=cavityBlockInputs();
  if(remove){
    if(selected==='')return;
    blocks.splice(Number(selected),1);
  }else{
    if(!fields.every(field=>field.reportValidity()))return;
    if(selected==='' && blocks.length>=32){status('Для модели можно задать до 32 сплошных блоков.');return;}
    blocks[selected===''?blocks.length:Number(selected)]=fields.map(field=>field.valueAsNumber);
  }
  edit('part_settings',{token:viewer.token,settings:{cavityBlocks:blocks.length?blocks:null}});
}
get('cavityBlock').onchange=loadCavityBlock;
get('saveCavityBlock').onclick=()=>applyCavityBlock();
get('removeCavityBlock').onclick=()=>applyCavityBlock(true);
get('bakeCavityMode').onchange=()=>{
  const mode=get('bakeCavityMode').value;
  get('cellularFields').hidden=!['grid','honeycomb'].includes(mode);
  get('bakePitchField').hidden=!['lattice','grid','honeycomb'].includes(mode);
  get('bakeCavityMainField').hidden=mode==='outer';
  get('bakeCavityPlugsField').hidden=mode==='outer';
};
get('bakeCavity').onclick=()=>{
  const part=selectedCavityPart();
  if(!part)return;
  const wall=part.settings?.hollow ?? get('hollow').valueAsNumber;
  if(!wall){status('Укажите толщину стенки выбранной модели.');return;}
  const fields=['hollowQuality','bakeCavityPitch','drainDiameter','drainDepth','cavityClose'].map(get);
  if(!fields.every(field=>field.id==='drainDepth' && drainDepthIgnored() || field.id==='bakeCavityPitch' && get('bakePitchField').hidden || field.reportValidity()))return;
  const [quality,pitch,diameter,,close]=fields.map(field=>field.valueAsNumber);
  const plugs=get('bakeCavityPlugs').checked && get('bakeCavityMode').value!=='outer';
  if(plugs && !get('plugClearance').reportValidity())return;
  const cell={};
  if(!get('cellularFields').hidden){
    for(const key of ['cellWeb','cellGateStart','cellGateDiameter','cellGateSpacing']){
      const f=get(key);if(!f.reportValidity())return;
      if(f.value!=='')cell[key]=f.valueAsNumber;
    }
  }
  let geometry;try{geometry=drainGeometry();}catch(error){status(error.message);return;}
  edit('bake_cavity',{token:viewer.token,spec:{...cell,drainGeometry:geometry,mode:get('bakeCavityMode').value,wall,quality,close,pitch:get('bakePitchField').hidden?5:pitch,diameter,depth:drainDepthValue(),
    auto:get('autoDrain').checked,main:!get('bakeCavityMainField').hidden && get('bakeCavityMain').checked,plugs,plugClearance:get('plugClearance').valueAsNumber}});
};
function selectList(id,rows,preferred){
  const select=get(id);
  select.replaceChildren();
  rows.forEach(p=>select.add(new Option(p.name,p.name)));
  select.add(new Option('＋ Новый профиль',''));
  const found=rows.find(p=>p.name===preferred)||rows[0];select.value=found?found.name:'';return found;
}
function fill(id,keys,p){
  get(id).value=p.name;
  for(const k of keys){const field=get(k);if(field.type==='checkbox')field.checked=!!p[k];else field.value=p[k]??'';}
}
let ctbKeys={};
function selectedFormat(){
  const spec=machines[get('machine').value];
  return spec?.dual_format ? get('outputFormat').value : spec?.format || 'ctb';
}
function showCtbKey(){
  const model=get('machine').value, spec=machines[model], key=ctbKeys[model];
  get('outputFormatRow').hidden=!spec?.dual_format;
  get('ctbKeyGroup').hidden=!spec?.needs_ctb_key;
  get('clearCtbKey').hidden=!key?.saved;
  get('ctbKeyHint').textContent=key?.available ? (key.saved ? 'Ключ CTB привязан к модели принтера.' : 'Ключ CTB задан через окружение.') :
    key?.configured ? 'Файл ключа недоступен или имеет неверный размер.' :
    (spec?.dual_format ? 'Для GOO ключ не нужен. ' : '')+'Для CTB v4 выберите файл ключа (32 байта).';
}
function loadOutputFormat(profile){
  get('outputFormat').value=profile?.outputFormat==='ctb'?'ctb':'goo';
  get('ctbKeyError').hidden=true;
}
get('chooseCtbKey').onclick=()=>post({cmd:'ctb_key',model:get('machine').value});
get('clearCtbKey').onclick=()=>post({cmd:'ctb_key',model:get('machine').value,clear:true});
function summaries(){
  const spec=machines[get('machine').value];
  if(!spec)return;
  showCtbKey();
  const exposureSupported=['ctb','gktwo.ctb'].includes(selectedFormat());
  get('addExposureCalibration').dataset.unsupported=String(!exposureSupported);
  get('calibrationDose').disabled=!exposureSupported;
  get('exposureCalibrationHint').textContent=exposureSupported
    ? 'Пять доз от 70 до 130 % базовой. CTB кодирует дозы яркостью маски при общей экспозиции слоя.'
    : 'Для нескольких доз на одном столе выберите принтер CTB.';
  viewer.setBed(spec.bed.slice(0,2));
  const dims=spec.bed.map(n=>n.toLocaleString('ru',{useGrouping:false})).join(' × ');
  const sdcp=!!spec.sdcp?.length;
  get('ip').closest('label').hidden=!sdcp;
  const connection=sdcp?(get('ip').value || 'По сети'):({octoprint:'OctoPrint',share:'Сетевая папка'}[spec.transfer] || 'На носитель');
  get('printerName').textContent=get('printers').value || 'Новый профиль';
  get('pickPrinter').title='Выбрать принтер · '+get('printerName').textContent;
  get('deviceBed').textContent=dims+' мм';
  get('devicePixels').textContent=spec.pixels.join(' × ')+' пкс';
  get('deviceFormat').textContent=spec.dual_format ? (selectedFormat()==='goo'?'GOO V3.0':'Encrypted CTB v4') : spec.format_label;
  get('deviceLink').textContent=connection;
  for(const [override,key] of Object.entries(materialOverrides)){
    get(override).placeholder=get(key).value || 'Авто';
  }
  const contact=get('owContact').value;
  get('resinContactValue').hidden=!contact;
  get('resinContactValue').textContent=contact?'Для этой смолы диаметр контакта — '+Number(contact).toLocaleString('ru')+' мм.':'';
  showPartSources();
  for(const key of ['outer_compensation','hole_compensation']){
    get('bottom_'+key).placeholder=get(key).value || '0';
  }
  get('activePrintName').textContent=get('prints').value || 'Новый профиль';
  get('prints').title='Выбрать профиль печати · '+get('activePrintName').textContent;
  get('resins').title=get('rname').value;
  const reference=db.resins.find(p=>p.name===get('resins').value)?.reference;
  get('materialReference').hidden=!reference;
  get('materialReference').textContent=reference || '';
}
function device(p){
  fill('pname',['ip'],p||{name:'',ip:''});
  loadScreenGain(p?.screenGain);
  loadOutputFormat(p);
  get('machine').value=p?p.model:'mars5-ultra';if(!p)showProfile('printers');
  loadPrintPreset();
}
get('printers').onchange=()=>{
  const selected=db.printers.find(p=>p.name===get('printers').value);
  device(selected);dirty();
  if(selected)post({cmd:'choose_printer',name:selected.name});
};
get('machine').onchange=()=>{loadOutputFormat(null);loadScreenGain();loadPrintPreset();summaries();dirty();};
get('outputFormat').onchange=()=>{summaries();controls();};
get('diameter').oninput=()=>{get('diameter').dataset.edited='true';};
get('settings').addEventListener('input',e=>{
  if(e.target.id==='supportDisplayMode')return;
  if(e.target.closest('#contactEditor,#supportStemEditor,#supportRegions,#supportLinksPanel,#mirrorSupportPanel,#drainDirection,#drainPlug,#sceneMeasureKind,#bakeCavityFields,#cavityBlockFields,[data-fields=texture]'))return;
  if(e.target.matches('#calibrationPredicted,#calibrationActual,#calibrationLayers'))return;
  if(e.target.closest('#resinAppearance')){editResinAppearance(e.target);return;}
  if(e.target.matches('input,select') && !e.target.closest('#modelTools,#cutFields')){
    // Changing only the destination is also useful after a successful slice.
    if(e.target.id!=='ip'&&!e.target.closest('#partsPane'))dirty();
    summaries();
  }
});
get('savePrinter').onclick=()=>{
  try {post({cmd:'save',kind:'printers',data:desktopJobProfile('printers')});} catch(e){status(e.message);}
};
function desktopJobRequest(){
  const device=desktopJobProfile('printers'),mode=calibrationPlateActive()?'none':get('mode').value;
  const {resin,support}=desktopJobSettings();
  const geometry=drainGeometry();
  device.rest=resin.rest;
  device.bottom_rest=resin.bottom_rest;
  return {token:viewer.token,device,resin,mode,...support,points:viewer.points,supportLinks:viewer.supportLinks,
    drains:viewer.drains,drainDiameter:get('drainDiameter').value,drainDepth:drainDepthValue(),drainGeometry:geometry,
    autoDrain:get('autoDrain').checked};
}
function prepare(cmd,options={}){try{
  const job=desktopJobRequest();
  if(cmd==='slice'||cmd==='slice_all'){invalidateSlice();viewer.setHollowSurface();}
  active=true;controls();status(job.mode==='none'?'Подготовка задания…':'Расчёт опор…');
  post({cmd,...options,...job});
}catch(e){status(e.message);}}
get('slice').onclick=()=>prepare('slice');
get('preview').onclick=()=>{if(viewer.hasSupports){viewer.toggleSupports();controls();}else prepare('preview');};
get('upload').onclick=()=>{active=true;controls();status('Выбор получателя…');post({cmd:'upload',model:get('machine').value,profile:get('printers').value,ip:get('ip').value.trim()});};
// Coalesce cavity edits while the native preview is being built or transferred.
let drainKey=null,drainRevision=0,drainSent=0,drainBusy=false,drainTransfer=null;
function syncDrainPreview(){
  let request=null;
  const profileSpacing=get('cavitySupports').checked?get('cavitySpacing').valueAsNumber:0;
  const lattice=parts.some(p=>(p.settings?.hollow ?? get('hollow').valueAsNumber)>0 &&
    (p.settings?.cavitySpacing ?? profileSpacing)>0);
  if(viewer.token && (viewer.drains.length || lattice) && !active && !ready && !transfer && !layoutPending && !tableTools.dragging()){
    const fields=['drainDiameter','drainDepth','hollow','hollowQuality','cavityClose'].map(get);
    const shapeFields=['drainRotation','drainTip','drainCustomSides'].map(get);
    if(fields.every(field=>field.id==='drainDepth' && drainDepthIgnored() || field.validity.valid)
      && shapeFields.every(field=>field.disabled || field.validity.valid)
      && (!get('cavitySupports').checked || get('cavitySpacing').validity.valid)){
      const [diameter,,wall,quality,close]=fields.map(field=>field.valueAsNumber);
      request={token:viewer.token,marks:viewer.drains,diameter,depth:drainDepthValue(),wall,quality,close,drainGeometry:drainGeometry(),
        spacing:profileSpacing,autoDrain:lattice && get('autoDrain').checked};
    }
  }
  const key=request?JSON.stringify([request,parts.map(p=>[p.settings?.hollow,p.settings?.cavitySpacing,p.settings?.cavityBlocks])]):null;
  if(key!==drainKey){
    drainKey=key;drainRevision++;
    viewer.clearDrainPreview(!!request,lattice);
  }
  if(request && !drainBusy && drainSent!==drainRevision){
    drainBusy=true;drainSent=drainRevision;
    post({cmd:'prepare_drains',revision:drainRevision,...request});
  }
}
function finishDrainPreview(token){
  if(token)post({cmd:'release_drain_mesh',token});
  drainBusy=false;drainTransfer=null;syncDrainPreview();
}
function readMeshChunk(m,t){
  const target=t[m.stream].subarray(m.offset);
  let written;
  if(target.setFromBase64){
    written=target.setFromBase64(m.chunk).written;
  }else{
    const bytes=atob(m.chunk);
    for(let i=0;i<bytes.length;i++)target[i]=bytes.charCodeAt(i);
    written=bytes.length;
  }
  const next=m.offset+written;
  if(written<target.length)return {stream:m.stream,offset:next};
  if(m.stream==='vertices')return {stream:'faces',offset:0};
  return null;
}
function requestChunk(stream,offset){post({cmd:'chunk',token:transfer.token,stream,offset});}
host.onMessage(m=>{
  if(m.drainRevision!==undefined){
    if(m.drainRevision!==drainRevision || m.scene!==viewer.token){finishDrainPreview(m.token);return;}
    if(m.error){viewer.clearDrainPreview();status(m.error);finishDrainPreview(m.token);return;}
    if(!m.drilledParts){finishDrainPreview(m.token);return;}
    drainTransfer={token:m.token,drilled:m.drilledParts,revision:m.drainRevision,
      nv:m.cavityVertices*3,nf:m.cavityFaces*3,latticeParts:m.latticeParts,
      vertices:new Uint8Array(m.vertices),faces:new Uint8Array(m.faces)};
    if(m.vertices){post({cmd:'drain_chunk',token:m.token,stream:'vertices',offset:0});return;}
    viewer.setHollowSurface(new Float32Array(),new Uint32Array(),m.drilledParts,true);
    finishDrainPreview(m.token);return;
  }
  if(m.chunk && drainTransfer?.token===m.token){
    if(drainTransfer.revision!==drainRevision){finishDrainPreview(m.token);return;}
    const next=readMeshChunk(m,drainTransfer);
    if(next){post({cmd:'drain_chunk',token:m.token,...next});return;}
    const {nv,nf,drilled,latticeParts}=drainTransfer;
    const v=new Float32Array(drainTransfer.vertices.buffer),f=new Uint32Array(drainTransfer.faces.buffer);
    viewer.setHollowSurface(v.subarray(0,nv),f.subarray(0,nf),drilled,true,
      f.length>nf?{xyz:v.subarray(nv),faces:f.subarray(nf),parts:latticeParts}:null);
    finishDrainPreview(m.token);return;
  }
  if(m.preferences){
    document.documentElement.dataset.bedGrid=m.preferences.grid?'on':'off';
    get('sceneScale').hidden=!m.preferences.ruler;
    viewer.refreshView();
  }
  if(m.loading){active=true;controls();}
  if(m.done){
    active=!!(m.supportMesh||m.cavityFaces);
    if(m.job==='preview' && m.scene===viewer.token && !m.supportMesh && Array.isArray(m.autoMarks))
      viewer.setSlicedContacts(m.autoMarks);
    if(m.job!=='preview' && typeof m.ready==='boolean')ready=m.ready;
    controls();
  }
  if(m.newFile){
    ['angleX','angleY','angleZ'].forEach(id=>get(id).value=0);scaleFields.forEach(input=>input.value=100);
  }
  if(m.models&&!active&&!transfer){
    const select=get('model'), current=select.value;
    select.replaceChildren(...m.models.map(([id,name])=>new Option(name,id)));
    if(m.models.some(([id])=>id===current))select.value=current;
    if(current&&current===select.value&&viewer.token)post({cmd:'model',model:current,token:viewer.token});
    else model();
  }
  if(m.ctbKeys)ctbKeys=m.ctbKeys;
  if(m.ctbKey){
    ctbKeys[m.ctbKey.model]=m.ctbKey;
    get('ctbKeyError').hidden=true;
    showCtbKey();
  }
  if(m.ctbKeyError && m.keyModel===get('machine').value){
    get('ctbKeyError').textContent=m.ctbKeyError;
    get('ctbKeyError').hidden=false;
  }
  if(m.profiles){
    if(m.machines){
      machines=m.machines;
      get('machine').replaceChildren(...Object.entries(machines).map(([key,p])=>new Option(p.name,key)));
    }
    db=m.profiles;
    if(!m.saved){
      applyDesktopPreset('resins',presetList('resins'));
      device(selectList('printers',db.printers,db.selected_printers));
    }
    else if(m.saved==='printers'){selectList('printers',db.printers,get('pname').value.trim());summaries();}
    else desktopPresetSaved(m);
    controls();
  }
  if(m.text && (!m.layerToken || m.layerToken===layerToken))status(m.text);
  if((m.mesh&&m.model===get('model').value)||((m.supportMesh||m.cavityFaces)&&m.scene===viewer.token)){
    if(m.mesh){viewer.clear();dirty();}
    transfer={generated:!m.mesh,hasSupports:!!m.supportMesh,cavityVertices:m.cavityVertices||0,cavityFaces:m.cavityFaces||0,drilledParts:m.drilledParts||[],sliced:m.job==='slice'||m.job==='slice_all',model:m.model,text:m.text,autoMarks:m.autoMarks,manualMarks:m.manualMarks,stems:m.supportStems,token:m.token,size:m.size,saved:m.saved_points||{},vertices:new Uint8Array(m.vertices),faces:new Uint8Array(m.faces),
      supportDisplay:{topRanges:m.supportTopRanges,exteriorFaces:m.supportExteriorFaces,branchMarks:m.supportBranchMarks}};
    requestChunk('vertices',0);
  }
  if(m.chunk&&transfer&&m.token===transfer.token){
    const next=readMeshChunk(m,transfer);
    if(next)requestChunk(next.stream,next.offset);
    else if(transfer.generated){
      const v=new Float32Array(transfer.vertices.buffer), f=new Uint32Array(transfer.faces.buffer);
      const nv=transfer.cavityVertices*3, nf=transfer.cavityFaces*3;
      if(transfer.sliced)viewer.setHollowSurface(v.subarray(0,nv),f.subarray(0,nf),transfer.drilledParts);
      if(transfer.hasSupports)viewer.setSupports(v.subarray(nv),f.subarray(nf),transfer.autoMarks,
        transfer.sliced || selectedSupportStemIndex()>=0,transfer.stems,transfer.manualMarks,transfer.supportDisplay);
      status(transfer.text||'');transfer=null;active=false;controls();
    }else{
      viewer.load(new Float32Array(transfer.vertices.buffer),new Uint32Array(transfer.faces.buffer),m.token,transfer.size,carryPoints??transfer.saved.points??[],carryDrains,carrySupportLinks);
      carryDrains=[];carrySupportLinks=[];
      if(carryPoints!==null){carryPoints=null;}
      else if(transfer.saved.points?.length){
        get('diameter').value=transfer.saved.diameter;get('diameter').dataset.edited='true';
        get('mode').value='manual';applySupportMode();
      }
      get('dimensions').textContent=transfer.size.map(v=>Number(v.toFixed(2))).join(' × ')+' мм';
      window.loadedPlateModel=transfer.model;
      transfer=null;status(layoutResult);layoutResult='';controls();window.startPreparedBatch?.();
    }
  }
});
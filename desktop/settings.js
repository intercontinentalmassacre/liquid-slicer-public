const materialOverrides={owDensity:'supportDensity',owPillar:'pillarDiameter',owContact:'diameter',
  owPenetration:'penetration',owHeadWidth:'headWidth',owFaded:'transition_layers'};
const layoutKeys=['layoutScope','layoutShape','layoutGap','layoutX','layoutY','layoutRotate','layoutRaftOverlap'];
const batchKeys=['batchScale','batchAngleX','batchAngleY','batchAngleZ','batchOrient','batchArrange','batchProject','batchScope','batchMesh'];
const braceKeys=['braceDiameter','braceStartHeight','braceXyInterval','braceZInterval'];
const routeKeys=['supportClearance','maxTipOffset'];
const cavityBakeKeys=['bakeCavityMode','bakeCavityPitch','bakeCavityMain','bakeCavityPlugs','cellWeb','cellGateStart','cellGateDiameter','cellGateSpacing'];
const printKeys=[...layoutKeys,...batchKeys,...cavityBakeKeys,'layer','aaBlur','aaMin','aaMax','shrinkage','timeCalibration','gammaCorrection','transition_layers','mode','supportStyle','bracing',...braceKeys,...routeKeys,'hollowStems','stemMinDiameter','stemWall','stemDrainSize','raftStyle','raftThickness','raftMargin','raftSlope','raftArea','gridOpening','gridSpacing','hollow','hollowQuality','cavityClose','drainDiameter','drainDepth','drainSides','drainCustomSides','drainRotation','drainTip','drainThrough','drainLimitDepth','plugClearance','autoDrain','supportDensity','pillarDiameter','diameter','elevation','penetration','profileLowerContactShape','profileLowerContactDiameter','profileLowerContactDepth','profileLowerContactCount','baseDiameter','baseHeight','headWidth','buildPlateOnly','cavitySupports','cavitySpacing'];
const materialKeys=['outer_compensation','hole_compensation','bottom_outer_compensation','bottom_hole_compensation','firstLayer','normal','bottom','bottom_layers','rest','bottom_rest','materialDensity','bottleVolume','bottleCost',...Object.keys(materialOverrides)];
const presetKinds={
  prints:{keys:printKeys,name:'printName'},
  resins:{keys:materialKeys,name:'rname'}
};
function showProfileLowerContact(){
  const tree=get('supportStyle').value!=='pillar';
  const hidden=tree || get('buildPlateOnly').value==='1';
  for(const field of document.querySelectorAll('.straight-support-param'))field.hidden=tree;
  get('profileLowerContactShape').closest('label').hidden=hidden;
  for(const field of document.querySelectorAll('.lower-contact-param'))field.hidden=hidden || get('profileLowerContactShape').value==='0';
}
for(const id of ['supportStyle','buildPlateOnly','profileLowerContactShape'])
  get(id).addEventListener('change',showProfileLowerContact);
const raftMargin=get('raftMargin'), raftMarginSlider=get('raftMarginSlider');
raftMarginSlider.oninput=()=>{raftMargin.value=raftMarginSlider.value;};
raftMargin.oninput=()=>{
  if(raftMargin.validity.valid)raftMarginSlider.value=raftMargin.value;
};
get('raftStyle').onchange=()=>{
  for(const field of document.querySelectorAll('.raft-param'))field.hidden=get('raftStyle').value==='none' ||
    (field.dataset.raftStyles && !field.dataset.raftStyles.split(' ').includes(get('raftStyle').value));
  dirty();
};
function showStemParameters(){
  for(const field of document.querySelectorAll('.stem-param'))field.hidden=!get('hollowStems').checked;
}
get('hollowStems').onchange=showStemParameters;
const supportPassList=get('supportPassList');
function updateSupportPassOrder(){
  const rows=Array.from(supportPassList.children);
  get('supportPassesEmpty').hidden=rows.length>0;
  rows.forEach((row,index)=>{
    row.querySelector('h3').textContent='Проход '+(index+1);
    row.querySelector('[data-pass=up]').disabled=index===0;
    row.querySelector('[data-pass=down]').disabled=index===rows.length-1;
  });
}
const passNumberFields=['density','diameter','angle','pillarDiameter','penetration','baseDiameter','baseHeight','headWidth',...routeKeys];
function passValues(profile={}){
  const current=(key,fallback)=>profile[key]??(get(key).value || fallback);
  return {density:current('supportDensity',100),diameter:current('diameter',.4),
    angle:45,supportStyle:current('supportStyle','pillar'),
    buildPlateOnly:String(current('buildPlateOnly',0))==='1',
    pillarDiameter:current('pillarDiameter',1),penetration:current('penetration',.12),
    baseDiameter:current('baseDiameter',0),baseHeight:'baseHeight'in profile?profile.baseHeight:current('baseHeight',''),
    headWidth:'headWidth'in profile?profile.headWidth:current('headWidth',''),
    bracing:'bracing'in profile?!!profile.bracing:get('bracing').checked};
}
function appendSupportPass(pass){
  const row=get('supportPassTemplate').content.firstElementChild.cloneNode(true);
  const field=key=>row.querySelector('[data-pass='+key+']');
  const apply=values=>{
    for(const key of [...passNumberFields,'supportStyle','buildPlateOnly'])field(key).value=values[key]??'';
    field('bracing').checked=!!values.bracing;
  };
  field('target').value=pass.target??'overhangs';
  apply({...passValues(),...pass});
  const source=field('profile');
  const profiles=()=>db?.prints?.filter(p=>p.model===get('machine').value)??[];
  const fillSource=selected=>{
    const choices=profiles();
    source.replaceChildren(new Option('Скопировать текущие',''),...choices.map(p=>new Option(p.name,p.name)));
    if(selected && !choices.some(p=>p.name===selected))source.add(new Option(selected,selected));
    source.value=selected;
  };
  fillSource(pass.profile??'');
  source.onfocus=()=>fillSource(source.value);
  source.oninput=()=>{
    const profile=profiles().find(p=>p.name===source.value);
    const values=passValues(profile);
    values.angle=field('angle').value;
    for(const key of routeKeys)values[key]=profile?.[key]??get(key).value;
    apply(values);
  };
  const showFields=()=>{
    for(const key of ['angle','density'])field(key).parentElement.hidden=field('target').value==='islands';
    for(const key of routeKeys)field(key).parentElement.hidden=field('supportStyle').value!=='pillar';
  };
  field('target').oninput=showFields;
  field('supportStyle').oninput=showFields;
  source.addEventListener('input',showFields);
  showFields();
  field('up').onclick=()=>{
    supportPassList.insertBefore(row,row.previousElementSibling);
    updateSupportPassOrder();dirty();
  };
  field('down').onclick=()=>{
    supportPassList.insertBefore(row.nextElementSibling,row);
    updateSupportPassOrder();dirty();
  };
  field('remove').onclick=()=>{
    row.remove();updateSupportPassOrder();dirty();
    focusPrepareField(get('addSupportPass'));
  };
  supportPassList.append(row);
  return field('target');
}
get('addSupportPass').onclick=()=>{
  const target=appendSupportPass({});
  updateSupportPassOrder();dirty();focusPrepareField(target);
};
function loadSupportPasses(passes){
  supportPassList.replaceChildren();
  passes.forEach(appendSupportPass);
  updateSupportPassOrder();
}
function readSupportPasses(quiet=false){
  return Array.from(supportPassList.children,row=>{
    const field=key=>row.querySelector('[data-pass='+key+']');
    const fail=(input,text)=>{
      if(!quiet){
        for(let container=input.closest('details');container;container=container.parentElement.closest('details'))container.open=true;
        revealPresetField('prints',input);
      }
      throw Error(text);
    };
    const target=field('target').value, supportStyle=field('supportStyle').value;
    const pass={target,supportStyle,profile:field('profile').value,
      buildPlateOnly:field('buildPlateOnly').value==='true',bracing:field('bracing').checked};
    for(const key of passNumberFields){
      const input=field(key);
      if(routeKeys.includes(key) && (supportStyle!=='pillar' || input.value===''))continue;
      const hidden=target==='islands' && ['density','angle'].includes(key);
      if(!hidden && !input.checkValidity())
        fail(input,'Проверьте «'+settingLabel(input)+'» в настройках прохода.');
      pass[key]=input.validity.valid ? (input.value===''?null:input.valueAsNumber) : (key==='angle'?45:100);
    }
    if(pass.diameter>pass.pillarDiameter)
      fail(field('diameter'),'Диаметр контакта в проходе не должен превышать диаметр стойки.');
    if(supportStyle==='tree' && pass.headWidth!=null && pass.headWidth<=.01)
      fail(field('headWidth'),'Для дерева длина наконечника должна быть больше 0,01 мм.');
    return pass;
  });
}
function selectParameterTab(tab) {
  if(tab.id!=='sideObjectsTab')window.geometryDiagnostics?.clearFaces();
  if(tab.id!=='sideSupportsTab'){
    window.supportRegionTools?.reset();window.supportConnectionTools?.close();closeSupportStemEditor();
  }
  if(tab.id!=='sideSupportsTab' && viewer.editingContacts){
    viewer.endContactEdit();tableTools.orbit();controls();
  }
  if(!get('printerDetails').hidden || !get('resinEditor').hidden ||
     (tab.id==='sideObjectsTab' && !get('printEditor').hidden))showProfile(null);
  if(tab.id!=='sideHollowTab' && viewer.draining){viewer.mode(get('mode').value);controls();}
  get('preparePanels').scrollTop=0;
  for(const item of tab.parentElement.querySelectorAll('[role="tab"]')){
    const selected=item===tab;
    item.setAttribute('aria-selected',String(selected));
    item.tabIndex=selected?0:-1;
    get(item.getAttribute('aria-controls')).hidden=!selected;
  }
  window.supportConnectionTools?.drawPlane();
  window.solidTools?.sync();
  viewer.refreshView();
}

const prepareTabs=Array.from(get('prepareTabs').querySelectorAll('[role="tab"]'));
for(const [i,tab] of prepareTabs.entries()){
  tab.onclick=()=>selectParameterTab(tab);
  tab.onkeydown=e=>{
    let target;
    if(e.key==='ArrowLeft')target=prepareTabs[(i+prepareTabs.length-1)%prepareTabs.length];
    else if(e.key==='ArrowRight')target=prepareTabs[(i+1)%prepareTabs.length];
    else if(e.key==='Home')target=prepareTabs[0];
    else if(e.key==='End')target=prepareTabs[prepareTabs.length-1];
    else return;
    e.preventDefault();selectParameterTab(target);focusPrepareField(target);
  };
}

function revealPresetField(kind,field){
  setSidebarExpanded(true);
  const panel=field.closest('[role="tabpanel"]');
  if(panel)selectParameterTab(get(panel.getAttribute('aria-labelledby')));
  else showProfile(kind);
  focusPrepareField(field);
}

function settingLabel(field){
  const ids=field.getAttribute('aria-labelledby');
  if(ids)return ids.split(' ').map(id=>get(id).textContent).join(' · ');
  return field.labels[0]?.querySelector('span')?.firstChild.textContent || field.labels[0]?.textContent.trim();
}

function showResinFinish(swatch,caption,{resinColor:color,resinClear:clear,colorName:name}){
  swatch.style.backgroundColor=color;
  swatch.classList.toggle('clear',clear);
  const finish=clear?'Прозрачная':'Непрозрачная';
  caption.textContent=name?name+' · '+finish:finish;
  swatch.title=name || 'Цвет смолы '+color.toUpperCase();
  swatch.setAttribute('aria-label',swatch.title);
}
let resinPalette=[];
function currentResinColor(){
  return {resinColor:get('resinColor').value,resinClear:get('resinClear').checked};
}
function namedResinColor(){
  return {...currentResinColor(),colorName:get('resinColorName').value.trim()};
}
function sameResinColor(a,b){
  return a.resinColor===b.resinColor && a.resinClear===b.resinClear;
}
function setResinColor(color){
  get('resinColor').value=color.resinColor;
  get('resinClear').checked=color.resinClear;
  get('resinColorName').value=color.colorName ?? resinPalette.find(entry=>sameResinColor(entry,color))?.colorName ?? '';
  previewResin();
}
function chooseResinColor(color){
  setResinColor(color);
  const row=db.resins.find(p=>p.name===get('resins').value);
  if(row && row.name===get('rname').value && !sameResinColor(row,color) && row.resinPalette.some(entry=>sameResinColor(entry,color))){
    const appearance=currentResinColor();
    Object.assign(row,appearance);
    post({cmd:'choose_preset',kind:'resins',name:row.name,appearance});
  }
}
function previewResin(){
  const color=namedResinColor();
  showResinFinish(get('activeResinSwatch'),get('activeResinFinish'),color);
  viewer.setResin(color.resinColor,color.resinClear);
  const selected=resinPalette.findIndex(entry=>sameResinColor(entry,color));
  Array.from(get('resinPalette').children).forEach((button,i)=>button.setAttribute('aria-pressed',String(i===selected)));
  get('addResinColor').disabled=selected>=0;
  get('removeResinColor').disabled=selected<0 || resinPalette.length<=1;
}
function drawResinPalette(){
  const buttons=resinPalette.map((color,i)=>{
    const button=document.createElement('button'),swatch=document.createElement('span');
    button.type='button';
    button.title=(color.colorName || 'Цвет '+(i+1))+' · '+(color.resinClear?'Прозрачная':'Непрозрачная');
    button.setAttribute('aria-label',button.title);
    swatch.className='resin-swatch';
    swatch.style.backgroundColor=color.resinColor;
    swatch.classList.toggle('clear',color.resinClear);
    button.append(swatch);button.onclick=()=>chooseResinColor(color);
    return button;
  });
  get('resinPalette').replaceChildren(...buttons);
  previewResin();
}
function editResinAppearance(field){
  const color=namedResinColor();
  const i=resinPalette.findIndex(entry=>sameResinColor(entry,color));
  if(field.id==='resinColorName'){
    if(i>=0){resinPalette[i]=color;drawResinPalette();return;}
  }else if(i>=0 || get('resinPalette').querySelector('[aria-pressed="true"]')){
    get('resinColorName').value=resinPalette[i]?.colorName || '';
  }
  previewResin();
}
get('addResinColor').onclick=()=>{
  resinPalette.push(namedResinColor());
  drawResinPalette();focusPrepareField(get('resinPalette').lastElementChild);
};
get('removeResinColor').onclick=()=>{
  const i=resinPalette.findIndex(entry=>sameResinColor(entry,currentResinColor()));
  if(i<0 || resinPalette.length<2)return;
  resinPalette.splice(i,1);
  const next=Math.min(i,resinPalette.length-1);
  setResinColor(resinPalette[next]);drawResinPalette();
  focusPrepareField(get('resinPalette').children[next]);
};

let projectPrint=null;
let usingProjectPrint=false;

get('prints').onclick=()=>{
  const model=get('machine').value, current=get('prints').value;
  const rows=db.prints.filter(p=>p.model===model).sort((a,b)=>a.name.localeCompare(b.name,'ru'));
  if(projectPrint?.model===model)rows.unshift(projectPrint);
  const profiles=rows.map(row=>{
    const project=row===projectPrint;
    const selected=current===row.name && project===usingProjectPrint;
    const layer=selected?get('layer').valueAsNumber:row.layer;
    const mode=selected?get('mode').value:row.mode;
    const support={auto:'Автоопоры',manual:'Ручные точки',none:'Без опор'}[mode];
    const detail=[Number.isFinite(layer)?'Слой '+layer.toLocaleString('ru',{maximumFractionDigits:6})+' мм':'',support].filter(Boolean).join(' · ');
    return {name:row.name,project,current:selected,detail};
  });
  post({cmd:'pick_print',model,profiles});
};

function applyPickedPrint({model,name,project}){
  const picker=get('prints');
  if(model!==get('machine').value)return;
  if(name===picker.value && project===usingProjectPrint){
    if(!name){showProfile('prints');focusPrepareField(get('printName'));}
    return;
  }
  if(project && (projectPrint?.model!==model || projectPrint.name!==name))return;
  if(!project && name && !db.prints.some(p=>p.model===model && p.name===name))return;
  picker.value=name;
  usingProjectPrint=project;
  if(project){
    applyDesktopPreset('prints',projectPrint);
    summaries();dirty();
  }else{
    selectDesktopPreset('prints');
  }
}
get('resins').onclick=()=>{
  const current=get('resins').value,active=namedResinColor();
  const profiles=db.resins.slice().sort((a,b)=>Number(!!a.source)-Number(!!b.source) || a.name.localeCompare(b.name,'ru'));
  if(current && !profiles.some(row=>row.name===current))profiles.unshift({name:current,project:true});
  const choices=profiles.map(row=>{
    const colors=(row.name===current?resinPalette:row.resinPalette).slice();
    if(row.name===current){
      const index=colors.findIndex(entry=>sameResinColor(entry,active));
      if(index<0)colors.push(active);
      else colors[index]=active;
    }
    return {name:row.name,colors,section:row.project?'В проекте':row.source?'Каталог смол':'Свои профили'};
  });
  post({cmd:'pick_resin',profiles:choices,current,active});
};
function applyPickedResin({name,appearance}){
  const picker=get('resins');
  if(appearance && picker.value===name){
    chooseResinColor(appearance);
    return;
  }
  picker.value=name;
  get('activeResinName').textContent=name || 'Новый профиль';
  selectDesktopPreset('resins',appearance && {resinColor:appearance.resinColor,resinClear:appearance.resinClear});
}
function presetRow(kind,forJob=false,quiet=false){
  const {keys,name}=presetKinds[kind];
  const row={name:get(name).value.trim()};
  if(kind==='prints')row.model=get('machine').value;
  if(!row.name){if(!quiet)revealPresetField(kind,get(name));throw Error('Введите название профиля.');}
  for(const key of keys){
    if(forJob && [...layoutKeys,...batchKeys,...cavityBakeKeys,'plugClearance'].includes(key))continue;
    const field=get(key);
    if(cavityBakeKeys.includes(key) && field.closest('[hidden]:not(#sideHollow)') && !field.validity.valid)continue;
    // Inactive raft fields cannot be edited. Keep valid values in the preset,
    // and let the profile defaults replace incomplete values on save.
    if(key==='cavitySpacing' && !get('cavitySupports').checked && (forJob || !field.validity.valid))continue;
    if(field.closest('.raft-param[hidden],.stem-param[hidden],.lower-contact-param[hidden]') && (forJob || !field.validity.valid))continue;
    if(field.closest('.straight-support-param[hidden]') && !field.validity.valid)continue;
    if(forJob && field.closest('#supportSettings') && (get('mode').value==='none' || (key==='supportDensity' && get('mode').value==='manual')))continue;
    if(key==='drainCustomSides' && field.disabled){row[key]=Number(field.defaultValue);continue;}
    if(key==='drainDepth' && drainDepthIgnored() && !field.checkValidity()){row[key]=6;continue;}
    if(key==='firstLayer')field.setCustomValidity(field.valueAsNumber>0 && field.valueAsNumber<.01
      ? 'Укажите от 0,01 до 0,2 мм или 0 для обычной высоты.' : '');
    if(!field.checkValidity()){
      if(!quiet){revealPresetField(kind,field);field.reportValidity();}
      throw Error('Проверьте поле «'+settingLabel(field)+'».');
    }
    if(key==='mode'||key==='bakeCavityMode')row[key]=field.value;
    else if(key==='supportStyle')row[key]=field.value||'pillar';
    else if(key==='raftStyle')row[key]=field.value||'none';
    else if(['layoutScope','layoutX','layoutY','batchMesh','batchScope'].includes(key))row[key]=field.value;
    else if(field.type==='checkbox')row[key]=field.checked?1:0;
    else row[key]=field.value===''?null:Number(field.value);
  }
  if(kind==='prints' && !forJob && row.diameter>row.pillarDiameter){
    if(!quiet)revealPresetField(kind,get('diameter'));
    throw Error('Диаметр контакта должен быть не больше диаметра стойки.');
  }
  if(kind==='prints'){
    if(row.aaMin>row.aaMax){
      if(!quiet)revealPresetField(kind,get('aaMin'));
      throw Error('Нижняя граница полутонов выше верхней.');
    }
    row.layerRules=readLayerRules(quiet);row.motion=readMotionSettings();row.adaptiveLift=readAdaptiveLift(quiet);row.modelDoseProfiles=readModelDoses(quiet);
  }
  if(kind==='prints' && (!forJob || row.mode==='auto'))
    row.supportPasses=readSupportPasses(quiet);
  if(kind==='resins' && !forJob){
    const color=namedResinColor();
    row.resinColor=color.resinColor;row.resinClear=color.resinClear;
    row.resinPalette=resinPalette.some(entry=>sameResinColor(entry,color))?resinPalette:[...resinPalette,color];
  }
  return row;
}
function modelDoseValues(row){
  const dose={};
  for(const field of row.querySelectorAll('[data-dose]')){
    if(!field.checkValidity())return null;
    const key=field.dataset.dose;
    if(field.value!=='')dose[key]=field.type==='text'?field.value.trim():field.valueAsNumber;
  }
  return dose.name?dose:null;
}
function modelDoseChoices(){
  const choices=new Map();
  for(const row of get('modelDoseList').children){
    const dose=modelDoseValues(row);
    if(dose && !choices.has(dose.name))choices.set(dose.name,dose);
  }
  return Array.from(choices.values());
}
function addModelDose(dose){
  const row=get('modelDoseTemplate').content.firstElementChild.cloneNode(true);
  for(const field of row.querySelectorAll('[data-dose]'))field.value=dose[field.dataset.dose]??'';
  const name=row.querySelector('[data-dose=name]');
  row.addEventListener('input',refreshPartDoseChoices);
  row.querySelector('button').onclick=()=>{
    row.remove();refreshPartDoseChoices();dirty();focusPrepareField(get('addModelDose'));
  };
  get('modelDoseList').append(row);
  return name;
}
function loadModelDoses(doses){
  get('modelDoseList').replaceChildren();
  doses.forEach(addModelDose);
  refreshPartDoseChoices();
}
function readModelDoses(quiet=false){
  const names=new Set();
  return Array.from(get('modelDoseList').children,row=>{
    const dose=modelDoseValues(row);
    if(!dose || names.has(dose.name)){
      const field=row.querySelector(':invalid')??row.querySelector('[data-dose=name]');
      if(!quiet)revealPresetField('prints',field);
      throw Error('Проверьте уникальность названия и параметры профиля дозы.');
    }
    names.add(dose.name);
    return dose;
  });
}
get('addModelDose').onclick=()=>{
  focusPrepareField(addModelDose({name:'',bottom:100,normal:100}));dirty();
};
get('calculateTimeCalibration').onclick=()=>{
  const fields=['calibrationPredicted','calibrationActual','calibrationLayers'].map(get);
  if(!fields.every(field=>field.reportValidity()))return;
  const [predicted,actual,layers]=fields.map(field=>field.valueAsNumber);
  const correction=(actual-predicted)/layers;
  if(Math.abs(correction)>300){
    fields[1].setCustomValidity('Поправка должна быть от −300 до 300 секунд на слой.');
    fields[1].reportValidity();fields[1].setCustomValidity('');return;
  }
  const field=get('timeCalibration');
  field.value=Number(correction.toPrecision(12));dirty();focusPrepareField(field);
};
function applyDesktopPreset(kind,p){
  const {keys,name}=presetKinds[kind];
  if(!p){get(name).value='';return;} // New preset starts from the values currently displayed.
  fill(name,keys,kind==='resins'?{firstLayer:0,...p}:{bakeCavityMode:'closed',bakeCavityPitch:5,bakeCavityPlugs:1,cellGateStart:0,cellGateDiameter:1.5,cellGateSpacing:4,cavityClose:0,drainSides:20,drainCustomSides:5,drainRotation:0,raftArea:100,supportClearance:0,maxTipOffset:0,profileLowerContactShape:0,profileLowerContactDiameter:.5,profileLowerContactDepth:.12,profileLowerContactCount:1,...p});
  if(kind==='resins'){
    resinPalette=p.resinPalette.slice();
    get('resinColor').value=p.resinColor;
    get('resinClear').checked=p.resinClear;
    get('resinColorName').value=resinPalette.find(entry=>sameResinColor(entry,p))?.colorName || '';
    drawResinPalette();
  }
  if(kind==='prints'){
    loadLayerRules(p.layerRules??[]);
    loadModelDoses(p.modelDoseProfiles??[]);
    loadMotionSettings(p.motion,p.adaptiveLift);
    loadSupportPasses(p.supportPasses??[]);
    get('supportStyle').value=get('supportStyle').value||'pillar';
    showStemParameters();
    showProfileLowerContact();
    syncDrainGeometryFields();
    get('bakeCavityMode').onchange();
    raftMarginSlider.value=raftMargin.value;
    get('raftStyle').value=get('raftStyle').value||'none';
    get('raftStyle').onchange();
  }
  if(kind==='prints'){
    get('diameter').dataset.edited='true';
    applySupportMode();
  }
}
function presetList(kind){
  if(kind==='resins'){
    const row=db.resins.find(p=>p.name===db.chosen.resins) || db.resins[0];
    get('resins').value=row?.name || '';
    get('resins').disabled=false;
    get('activeResinName').textContent=row?.name || 'Новый профиль';
    return row;
  }
  const model=get('machine').value;
  const rows=db.prints.filter(p=>p.model===model);
  const row=rows.find(p=>p.name===db.chosen.prints[model]) || rows[0];
  usingProjectPrint=false;
  get('prints').value=row?.name || '';
  return row;
}
function restoreProjectSettings({printer,prints,resins}){
  const local=db.printers.find(p=>p.name===printer.name && p.model===printer.model);
  selectList('printers',db.printers,printer.name);
  const printerList=get('printers');
  if(!db.printers.some(p=>p.name===printer.name))printerList.add(new Option(printer.name,printer.name),0);
  printerList.value=printer.name;
  fill('pname',['ip'],{...printer,ip:local?.ip || ''});
  loadScreenGain(printer.screenGain);
  get('machine').value=printer.model;
  loadOutputFormat(printer);
  const saved=db.prints.find(p=>p.model===printer.model && p.name===prints.name);
  const matches=saved && printKeys.every(key=>saved[key]===prints[key])
    && JSON.stringify(saved.motion??null)===JSON.stringify(prints.motion??null)
    && JSON.stringify(saved.adaptiveLift??null)===JSON.stringify(prints.adaptiveLift??null)
    && ['layerRules','supportPasses','modelDoseProfiles'].every(key=>JSON.stringify(saved[key]??[])===JSON.stringify(prints[key]??[]));
  projectPrint=matches?null:prints;
  usingProjectPrint=!!projectPrint;
  get('prints').value=prints.name;
  applyDesktopPreset('prints',prints);
  get('resins').value=resins.name;
  get('activeResinName').textContent=resins.name;
  applyDesktopPreset('resins',resins);
  summaries();controls();
}
function loadPrintPreset(){
  applyDesktopPreset('prints',presetList('prints'));
  summaries();
}
function desktopPresetSaved(m){
  const kind=m.saved;
  if(kind==='prints' && m.presetModel!==get('machine').value)return;
  const row=presetList(kind);
  if(m.imported){applyDesktopPreset(kind,row);dirty();}
  else if(kind==='resins' && row){resinPalette=row.resinPalette.slice();drawResinPalette();}
  summaries();
}
function selectDesktopPreset(kind,appearance=null){
  const name=get(kind).value,model=get('machine').value;
  const row=db[kind].find(p=>p.name===name && (kind==='resins' || p.model===model));
  if(row && appearance)Object.assign(row,appearance);
  applyDesktopPreset(kind,row);
  if(row){
    if(kind==='resins')db.chosen.resins=name;
    else db.chosen.prints[model]=name;
    post({cmd:'choose_preset',kind,model:row.model,name,appearance});
  }else{showProfile(kind);focusPrepareField(get(presetKinds[kind].name));}
  summaries();dirty();
}
for(const [kind,saveId,importId] of [['prints','savePrint','importPrint'],['resins','saveResin','importResin']]){
  get(kind).onchange=()=>selectDesktopPreset(kind);
  get(saveId).onclick=()=>{
    try {post({cmd:'save',kind,data:presetRow(kind)});} catch(e){status(e.message);}
  };
  get(importId).onclick=()=>post({cmd:'import_preset',kind,model:kind==='prints'?get('machine').value:undefined});
}
function desktopJobProfile(kind){
  const model=get('machine').value;
  if(kind==='printers'){
    const name=get('pname').value.trim();
    if(!name)throw Error('Введите название профиля принтера.');
    const stored=db.printers.find(p=>p.name===get('printers').value);
    return {name,model,...(machines[model]?.dual_format?{outputFormat:selectedFormat()}:{}),ip:get('ip').value.trim(),rest:stored?.rest??1,bottom_rest:stored?.bottom_rest??2,screenGain:readScreenGain()};
  }
  return presetRow('resins',true);
}
function desktopJobSettings(){
  const material=desktopJobProfile('resins'), print=presetRow('prints',true);
  for(const [override,key] of Object.entries(materialOverrides)){
    if(material[override]!=null)print[key]=material[override];
  }
  if(print.mode!=='none' && print.diameter>print.pillarDiameter){
    const fromResin=material.owContact!=null || material.owPillar!=null;
    if(fromResin)revealPresetField('resins',get(material.owContact!=null?'owContact':'owPillar'));
    else revealPresetField('prints',get('diameter'));
    throw Error('С учётом настроек смолы диаметр контакта превышает диаметр стойки.');
  }
  if(print.mode!=='none' && print.supportStyle==='tree' && print.headWidth!=null && print.headWidth<=.01){
    const fromResin=material.owHeadWidth!=null;
    revealPresetField(fromResin?'resins':'prints',get(fromResin?'owHeadWidth':'headWidth'));
    throw Error('Для дерева длина наконечника должна быть больше 0,01 мм.');
  }
  const resin={...material,layer:print.layer,gammaCorrection:print.gammaCorrection,aaBlur:print.aaBlur,aaMin:print.aaMin,aaMax:print.aaMax,shrinkage:print.shrinkage,timeCalibration:print.timeCalibration,transition_layers:print.transition_layers,
               hollow:print.hollow??0,hollowQuality:print.hollowQuality??.5,cavityClose:print.cavityClose??0};
  const support={cavitySupports:print.cavitySupports,cavitySpacing:print.cavitySpacing,firstLayer:material.firstLayer,materialDensity:material.materialDensity,
                 bottleVolume:material.bottleVolume,bottleCost:material.bottleCost};
  if(print.mode!=='none'){
    for(const key of ['supportStyle','bracing',...braceKeys,'hollowStems','stemMinDiameter','stemWall','stemDrainSize','raftStyle','raftThickness','raftMargin','raftSlope','raftArea','gridOpening','gridSpacing','pillarDiameter','diameter','penetration','headWidth','elevation','baseDiameter','baseHeight','buildPlateOnly']){
      if(print[key]!=null)support[key]=print[key];
    }
    for(const key of ['profileLowerContactShape','profileLowerContactDiameter','profileLowerContactDepth','profileLowerContactCount']){
      if(print[key]!=null)support[key]=print[key];
    }
    if(print.supportStyle==='pillar' || print.supportPasses?.some(pass=>pass.supportStyle==='pillar')){
      for(const key of routeKeys)if(print[key]!=null)support[key]=print[key];
    }
    if(print.mode==='auto'){
      support.supportDensity=print.supportDensity;
      if(print.supportPasses?.length){
        support.supportPasses=print.supportPasses;
      }
    }
  }
  if(print.motion)support.motion=print.motion;
  if(print.adaptiveLift)support.adaptiveLift=print.adaptiveLift;
  if(print.layerRules?.length)support.layerRules=print.layerRules;
  return {resin,support};
}
window.supportRegionTools=(()=>{
  const modes={face:get('faceContacts'),edge:get('edgeContacts'),zone:get('findOverhangRegions'),
    section:get('sectionContacts'),projection:get('projectionContacts')};
  const spacing=get('regionSpacing'),angle=get('regionAngle'),apply=get('regionApply');
  const previous=get('regionPrevious'),next=get('regionNext'),focus=get('regionFocus');
  const view=get('view'),statusLine=get('regionStatus');
  const height=get('regionHeight');
  const contour=get('projectionContour'),fill=get('projectionFill');
  const contourStep=get('projectionContourStep'),fillStep=get('projectionFillStep');
  let mode=null,token=null,geometry=null,region=[],zones=[],index=0,cache=null,locked=false,sectionPart=null;
  let printFace=null,projectionBottom=Infinity,projectionParts='';
  const selected=()=>parts.find(p=>selectedParts.size===1 && selectedParts.has(p.id) && !p.hidden);
  const hasRegion=()=>mode==='section'?!!region.lines?.length:!!region.length;
  const projectionKey=()=>JSON.stringify(parts.map(p=>[p.id,p.first,p.end,p.hidden,p.printEnabled]));
  const projectionValid=()=> (contour.checked || fill.checked) &&
    (!contour.checked || contourStep.validity.valid) && (!fill.checked || fillStep.validity.valid);

  function reset(){
    if(!mode)return;
    mode=null;token=null;region=[];zones=[];index=0;cache=null;geometry=null;sectionPart=null;
    viewer.setSupportRegion();
    render();
  }

  function proposal(){
    const projection=mode==='projection';
    const supportMode=get('mode').value;
    const plateOnly=get('buildPlateOnly').value==='1';
    const steps=projection?[contour.checked?contourStep.valueAsNumber:0,fill.checked?fillStep.valueAsNumber:0]:[spacing.valueAsNumber];
    const valid=projection?projectionValid():spacing.validity.valid;
    const key=[...steps,valid].join(',');
    const raft=get('raftStyle').value==='none'?0:(get('raftThickness').valueAsNumber || 0);
    const elevation=get('elevation').valueAsNumber || 0;
    const floor=projection?projectionBottom-elevation+raft:viewer.supportRegionFloor(elevation,raft);
    const known=supportMode!=='auto' || viewer.knownAutoContacts;
    const base=viewer.regionContactBase(supportMode);
    if(cache && cache.region===region && cache.key===key && cache.plateOnly===plateOnly &&
       cache.floor===floor && cache.known===known && cache.base.length===base.length && base.every((mark,i)=>mark===cache.base[i]))return cache.result;
    let result;
    if(valid && hasRegion()){
      if(projection){
        result=geometry.projection(region,{contourStep:steps[0],fillStep:steps[1]},base,plateOnly,floor,printFace);
      }else{
        result=geometry.sample(region,mode,steps[0],base,plateOnly,floor);
      }
    }else{
      result={marks:[],edges:mode==='section'?[]:geometry.boundary(region),limited:false,unreachable:0};
    }
    viewer.setSupportRegion(result.edges.map(geometry.edgeVertices),result.marks,
      mode==='face' || mode==='edge' || projection,region.lines);
    cache={region,key,plateOnly,floor,known,base,result};
    return result;
  }

  function render(){
    for(const [key,button] of Object.entries(modes)){
      button.disabled=locked || !viewer.token || viewer.draining ||
        (key==='section' && !selected()) || (key==='projection' && !parts.some(p=>!p.hidden && p.printEnabled!==false));
      button.setAttribute('aria-pressed',String(key===mode));
    }
    get('regionOptions').hidden=!mode;
    if(!mode)return;
    const projection=mode==='projection',zone=mode==='zone' || projection;
    get('regionAngleField').hidden=!zone;
    get('regionHeightField').hidden=mode!=='section';
    get('regionSpacingField').hidden=projection;
    get('projectionOptions').hidden=!projection;
    contour.disabled=fill.disabled=locked;
    contourStep.disabled=locked || !contour.checked;
    fillStep.disabled=locked || !fill.checked;
    get('regionNavigation').hidden=!zone || !zones.length;
    previous.disabled=next.disabled=locked || zones.length<2;
    focus.disabled=locked || !zones.length;
    const result=proposal(),{marks,limited,unreachable}=result;
    const autoPending=get('mode').value==='auto' && !viewer.knownAutoContacts;
    apply.disabled=locked || !marks.length || limited || autoPending;
    get('regionCalculate').hidden=!autoPending;
    get('regionCalculate').disabled=locked || get('preview').disabled;
    const messages=[];
    if(zone){
      if(!angle.validity.valid)messages.push('Укажите угол от 1 до 89°.');
      else if(!zones.length)messages.push('При заданном угле нависаний нет.');
      else messages.push(`Зона ${index+1} из ${zones.length}.`);
      if(projection && zones.length>1)messages.push('Нажмите на нависание или выберите зону кнопками.');
    }else if(mode==='section'){
      if(!height.validity.valid)messages.push('Укажите высоту в пределах выбранной модели.');
      else if(!hasRegion())messages.push('На этой высоте нет контура.');
    }else if(!hasRegion())messages.push('Выберите поверхность на модели. Enter выбирает в центре вида.');
    if(projection && !projectionValid()){
      messages.push(!contour.checked && !fill.checked?'Включите контур или заполнение.':'Укажите шаг от 0,5 до 30 мм.');
    }else if(!projection && !spacing.validity.valid)messages.push('Укажите шаг от 0,5 до 30 мм.');
    else if(limited)messages.push('Слишком много точек. Увеличьте шаг.');
    else if(hasRegion()){
      if(marks.length)messages.push(projection?`Контур — ${result.contour}, заполнение — ${result.fill}.`:`Новых контактов — ${marks.length}.`);
      else if(!unreachable)messages.push('На участке уже есть контакты с таким шагом.');
      else messages.push('Для выбранных параметров здесь нет доступных мест.');
      if(marks.length && unreachable)messages.push(`Пропущено недоступных мест — ${unreachable}.`);
    }
    if(autoPending)messages.push('Рассчитайте автоопоры, чтобы сохранить их контакты, или выберите ручные точки.');
    const message=messages.join(' ');
    if(statusLine.textContent!==message)statusLine.textContent=message;
  }

  function selectZone(selected,zoom){
    index=selected;region=zones[index]?.region??[];
    if(zoom && region.length)viewer.focusSupportRegion(zones[index]);
    render();
  }
  function scan(){
    let include;
    if(mode==='projection'){
      const printable=parts.filter(p=>p.printEnabled!==false);
      const lowest=printable.reduce((lowest,p)=>!lowest || p.bottom<lowest.bottom?p:lowest,null);
      projectionBottom=lowest?viewer.modelBottom(lowest):Infinity;
      const membership=new Uint8Array(parts.at(-1)?.end??0);
      for(const p of printable)membership.fill(p.hidden?1:2,p.first,p.end);
      printFace=face=>membership[face]>0;
      include=face=>membership[face]===2;
      projectionParts=projectionKey();
    }
    zones=angle.validity.valid?geometry.overhangs(angle.valueAsNumber,include):[];
    selectZone(0,true);
  }
  function section(){
    region=height.validity.valid && sectionPart
      ?geometry.section(sectionPart.first,sectionPart.end,viewer.supportSectionHeight(sectionPart,height.valueAsNumber))
      :{chains:[],lines:[]};
    render();
  }
  height.oninput=section;
  for(const [key,button] of Object.entries(modes))button.onclick=()=>{
    if(mode===key){reset();return;}
    reset();tableTools.orbit();
    if(viewer.showsSupports)viewer.toggleSupports();
    if(key!=='zone' && key!=='projection')viewer.view(key!=='section');
    mode=key;token=viewer.token;geometry=viewer.supportRegionGeometry();
    if(mode==='zone' || mode==='projection'){
      scan();
      if(mode==='projection')focusControl(contour.checked?contourStep:fill.checked?fillStep:angle);
    }
    else if(mode==='section'){
      sectionPart=selected();
      height.min=sectionPart.bottom;
      height.max=sectionPart.bottom+sectionPart.size[2];
      height.value=(Number(height.min)+Number(height.max))/2;
      section();focusControl(height);
    }else {render();view.focus();}
  };
  function selectFace(face){
    if(locked || !mode || mode==='zone' || mode==='section')return;
    if(mode==='projection'){
      const picked=zones.findIndex(({region})=>region.includes(face));
      if(picked!==-1)selectZone(picked,false);
      return;
    }
    region=geometry.planar(face);
    render();
  }
  view.addEventListener('pickregion',e=>selectFace(e.detail));
  view.addEventListener('keydown',e=>{
    if(e.key!=='Enter' || !mode || mode==='zone' || mode==='section' || locked)return;
    selectFace(viewer.centerSupportFace());
    e.preventDefault();
  });
  spacing.oninput=render;
  angle.oninput=()=>{if(mode==='zone' || mode==='projection')scan();};
  for(const field of [contour,fill,contourStep,fillStep])field.oninput=render;
  previous.onclick=()=>selectZone((index+zones.length-1)%zones.length,true);
  next.onclick=()=>selectZone((index+1)%zones.length,true);
  focus.onclick=()=>viewer.focusSupportRegion(zones[index]);
  function focusControl(button){
    if(!button)return;
    button.focus();
    window.focusPrepareField?.(button);
  }
  get('regionCancel').onclick=()=>{
    const button=modes[mode];
    reset();focusControl(button);
  };
  get('regionCalculate').onclick=()=>get('preview').click();
  apply.onclick=()=>{
    const {marks,limited}=proposal(),prior=get('mode').value;
    if(locked || limited || (prior==='auto' && !viewer.knownAutoContacts))return;
    if(!viewer.appendRegionContacts(marks,prior))return;
    const retain=mode==='zone' || mode==='projection',button=modes[mode];
    if(!retain)reset();
    get('mode').value='manual';get('diameter').dataset.edited='true';
    applySupportMode();
    focusControl(retain?focus:button);
    status(`Добавлено контактов — ${marks.length}.`);
  };
  get('mode').addEventListener('change',reset);
  get('supportRegions').addEventListener('toggle',()=>{
    if(!get('supportRegions').open)reset();
  });
  window.addEventListener('keydown',e=>{
    if(e.defaultPrevented || !mode || e.key!=='Escape')return;
    const button=modes[mode];
    reset();focusControl(button);e.preventDefault();
  });
  return {
    reset,
    get selecting(){return !!mode;},
    sync(disabled){
      locked=disabled;
      if(mode && (viewer.token!==token || showingLayers || viewer.draining || (mode==='section' && selected()?.id!==sectionPart?.id)))reset();
      if(mode==='projection' && projectionParts!==projectionKey()){scan();return;}
      render();
    }
  };
})();

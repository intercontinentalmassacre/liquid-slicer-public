(() => {
  const toolbar=get('modelTools'), canvas=get('view');
  const buttons=Array.from(toolbar.querySelectorAll('[data-tool]'));
  const camera=document.querySelector('.camera-tools'), panel=get('orientation'), form=nativeForm();
  const modelButton=get('modelingToggle'), modelPanel=get('modelingEditor'), modelFields=get('modelingFields');
  const inspectorToggle=get('closeModeling');
  const modelForm=nativeForm(), outline=get('modelingOutline');
  const sketchToolbar=get('sketchToolbar');
  const drawingTools=['line','arc','circle','rectangle','slot'];
  const sketchActions=[['newSketch','cadToolSketch','modelingStartSketch','Эскиз','edit'],
    ['faceSketch','cadToolFaceSketch',null,'Эскиз на грани','face'],
    ['tangentPlane','cadToolTangentPlane',null,'Касательная плоскость','tangentplane'],
    ['wrap','cadToolWrap',null,'Обёртка','cadwrap'],
    ['orbit','cadToolOrbit',null,'Обзор','orbit'],['move','cadToolMove',null,'Переместить','move'],['rotate','cadToolRotate',null,'Повернуть','rotate'],
    ['scale','cadToolScale',null,'Масштаб','scale'],
    ['chamfer','cadToolChamfer',null,'Фаска','cadchamfer'],['fillet','cadToolFillet',null,'Скругление','cadfillet'],
    ['pattern','cadToolPattern','modelingStartPattern','Линейный массив','cadpattern'],
    ['circularPattern','cadToolCircularPattern','modelingStartCircularPattern','Круговой массив','cadcircularpattern'],
    ['hole','cadToolHole',null,'Отверстие','cadhole'],
    ['line','sketchToolLine','modelingPolygonLine','Отрезок','sketchline'],
    ['arc','sketchToolArc','modelingPolygonArc','Дуга','sketcharc'],
    ['circle','sketchToolCircle','modelingPolygonCircle','Окружность','sketchcircle'],
    ['rectangle','sketchToolRectangle','modelingPolygonRectangle','Прямоугольник','sketchrectangle'],
    ['slot','sketchToolSlot','modelingPolygonSlot','Паз','sketchslot'],
    ['distance','sketchToolDistance','modelingDistanceStart','Расстояние между точками','sketchdistance'],
    ['angle','sketchToolAngle','modelingAngleStart','Угловой размер','sketchangle'],
    ['grid','sketchToolGrid','sketchGridEnabled','Сетка','sketchgrid'],
    ['advance','sketchToolAdvance','modelingContinueExtrusion','К выдавливанию','sketchadvance'],
    ['back','cadToolBack','modelingSketchBack','К эскизу','undopoint'],
    ['pickEdge','cadToolPickEdge','pickModelEdge','Выбрать рёбра','cadchamfer'],
    ['apply','cadToolApply',null,'Применить','check'],
    ['closeEdge','cadToolCloseEdge',null,'Закрыть','sketchcancel'],
    ['cancel','sketchToolCancel','modelingCancelFeature','Отменить','sketchcancel']];
  const objectEditor=modelingObjectEditor(), featureEditor=modelingFeatureEditor();
  const historyTip=modelingHistoryTip(featureEditor.featureTitle);
  const sizeEditor=modelingSizeEditor(), holeEditor=modelingHoleEditor();
  window.modelingEdge=modelingEdgeEditor();
  if(window.webkit?.messageHandlers?.liquid)document.documentElement.classList.add('native-scene-tools');
  let revision=0;
  let modelSession=0, modelRevision=0;
  let previous='', queued=false;
  function modelToken(){
    return JSON.stringify([modelSession,get('plateSelect').value,viewer.token,[...selectedParts]]);
  }
  function sync(){
    queued=false;
    const rect=canvas.getBoundingClientRect();
    const modelAvailable=!get('modelingTab').disabled, modelOpen=workspacePage==='modelingTab';
    if(modelPanel.hidden===modelOpen){
      modelPanel.hidden=!modelOpen;
      modelSession++;
    }
    const inspectorOpen=modelOpen && !(modelPanel.classList.contains('collapsed') && inspectorToggle.getClientRects().length);
    objectEditor.sync(modelOpen);
    featureEditor.sync(modelOpen);
    historyTip.sync(modelOpen);
    const otherToolsOpen=inspectorOpen && !get('modelingFeatureStart').hidden;
    sizeEditor.sync(otherToolsOpen);
    window.syncSolidPreviews?.(otherToolsOpen);
    holeEditor.sync(otherToolsOpen);
    window.modelingEdge.sync(inspectorOpen);
    const sketchActive=modelOpen && !get('modelingSketchFields').hidden;
    const extrudeActive=modelOpen && !get('modelingExtrudeFields').hidden;
    const editEdge=modelOpen && !get('modelingEdgeFeatureFields').hidden;
    const patternActive=modelOpen && !get('modelingPatternFields').hidden;
    const wrapSetup=modelOpen && !get('modelingWrapSetup').hidden;
    const createEdge=modelOpen && !sketchActive && !extrudeActive && !editEdge && !patternActive && !wrapSetup && !!get('modelingEdge').open && !get('modelingEdge').hidden;
    const facePicking=modelOpen && !!window.sketchFacePick?.active;
    const tangentPicking=facePicking && window.sketchFacePick.tangent;
    const modelStage=sketchActive?'sketch':extrudeActive?'extrusion':patternActive?'pattern':wrapSetup?'wrapSetup':editEdge || createEdge?'edge':facePicking?'facePick':'idle';
    const dimensionTool=sketchActive && (window.sketchDistancePick?.open ? 'distance' : window.sketchAnglePick?.open ? 'angle' : null);
    let modelTitle='Параметры';
    if(dimensionTool)modelTitle=dimensionTool==='angle' ? 'Угловой размер' : 'Расстояние между точками';
    else if(facePicking)modelTitle=tangentPicking ? 'Касательная плоскость' : 'Эскиз на грани';
    else if(wrapSetup)modelTitle='Обёртка';
    else if(sketchActive && featureEditor.wraps)modelTitle='Эскиз обёртки';
    else if(sketchActive && get('modelingSketchPlane').value==='face')modelTitle=get('modelingSketchPlane').dataset?.linked==='true' ? 'Эскиз на плоскости' : 'Эскиз на грани';
    else if(sketchActive)modelTitle='Эскиз';
    else if(extrudeActive)modelTitle=featureEditor.featureTitle({operation:get('modelingExtrudeOperation').value});
    else if(patternActive)modelTitle=get('modelingPatternFields').dataset?.kind==='circularPattern' ? 'Круговой массив' : 'Линейный массив';
    else if(editEdge || createEdge){
      const fillet=createEdge ? get('edgeOperation').value==='fillet' : get('modelingEdgeFeatureLabel').textContent?.startsWith('Радиус');
      modelTitle=fillet ? 'Скругление' : 'Фаска';
    }
    const shape=get('modelingSketchShape'), profile=window.sketchProfileState?.();
    const gridLocked=!sketchActive || shape.disabled;
    for(const id of ['sketchGridEnabled','sketchGridSize'])if(get(id).disabled!==gridLocked)get(id).disabled=gridLocked;
    const hasScene=!!viewer.token && !showingLayers && parts.length>0;
    const selected=parts.filter(p=>selectedParts.has(p.id)), part=selected.length===1 ? selected[0] : null;
    const modelLocked=!modelOpen || get('modelingToggle').matches(':disabled');
    const state={page:workspacePage,visible:hasScene && !modelOpen,
      cameraVisible:!showingLayers && (modelOpen || !!viewer.token || viewer.multiplePlates),
      enabled:!toolbar.inert && !get('settings').disabled, cameraEnabled:!get('settings').disabled,
      width:Math.round(rect.width),
      height:Math.round(rect.height), revision, camera:[], fields:[], footer:[],
      bottom:Math.max(0,Math.round(innerHeight-rect.bottom)),active:'orbit',tools:[],
      modelAvailable,modelOpen,modelEnabled:modelAvailable && !modelButton.matches(':disabled'),
      modelFields:[],modelToken:modelOpen ? modelToken() : null,modelRevision,
      modelStage,modelTitle,modelContext:createEdge || facePicking ? part?.name || '' : modelStage==='idle' ? '' : featureEditor.draftContext(),
      sketchVisible:modelOpen,sketchTools:[]};
    sketchToolbar.hidden=!modelOpen;
    const dimensionForm=dimensionTool==='distance' ? 'modelingDistance' : 'modelingAngle';
    const stageActions={idle:['newSketch','faceSketch','tangentPlane','wrap','orbit','move','rotate','scale','chamfer','fillet','pattern','circularPattern','hole'],
      facePick:[tangentPicking ? 'tangentPlane' : 'faceSketch'],wrapSetup:['cancel'],
      sketch:dimensionTool ? [dimensionTool,'apply','cancel'] : [...drawingTools,'distance','angle','grid','advance','cancel'],extrusion:['back','apply','cancel'],
      edge:createEdge?['pickEdge','apply','closeEdge']:['apply','cancel'],pattern:['apply','cancel']};
    const allowed=modelOpen ? stageActions[modelStage] : [];
    for(const [name,id,target,defaultLabel,icon] of sketchActions){
      const label=name==='advance' && featureEditor.wraps ? 'К обёртке' : defaultLabel;
      const button=get(id), visible=allowed.includes(name), isTool=drawingTools.includes(name);
      button.hidden=!visible;
      if(!visible)continue;
      if(name==='advance'){
        const caption=button.querySelector('span');
        if(caption && caption.textContent!==label)caption.textContent=label;
        if(button.getAttribute('aria-label')!==label)button.setAttribute('aria-label',label);
      }
      let source=target ? get(target) : null;
      if(dimensionTool && name==='cancel')source=get(dimensionForm+'Cancel');
      if(name==='apply')source=get(dimensionTool?dimensionForm+'Apply':patternActive?'modelingApplyPattern':extrudeActive?'modelingApplyExtrusion':createEdge?'applyModelEdge':'modelingApplyEdgeFeature');
      const transform=['orbit','move','rotate','scale'].includes(name) ? buttons.find(b=>b.dataset.tool===name) : null;
      const canUsePart=!!part && !part.hidden && !!viewer.token && !modelLocked;
      const history=part?.features || [], tip=Number.isInteger(part?.featureTip) ? part.featureTip : history.length-1;
      const canPattern=canUsePart && history.some((step,index)=>index<=tip && step.operation==='difference' && ['polygon','rectangle','circle'].includes(step.shape));
      const faceAction=name==='faceSketch' || name==='tangentPlane';
      const active=faceAction ? facePicking : (name==='distance' || name==='angle') ? name===dimensionTool : name==='grid' ? !!get('sketchGridEnabled').checked : isTool &&
        (shape.value==='polygon' ? (profile?.drawingCurve || (!profile?.linePaused ? 'line' : ''))===name : shape.value==='circle' && name==='circle') ||
        !!transform && transform.getAttribute('aria-pressed')==='true' || name==='pickEdge' && !!window.modelingEdge.picking;
      const disabled=name==='newSketch' ? modelLocked : faceAction ? !canUsePart || !!part.cutter || window.sketchFacePick?.available===false :
        name==='wrap' ? !canUsePart || !!part.cutter || window.sketchFacePick?.available===false :
        (name==='pattern' || name==='circularPattern') ? !canPattern : name==='chamfer' || name==='fillet' ? !canUsePart : name==='hole' ? !canUsePart || !!part.cutter :
        transform ? modelLocked || transform.disabled : name==='closeEdge' ? modelLocked :
        isTool && shape.value!=='polygon' ? shape.disabled : modelLocked || !!source?.disabled;
      button.disabled=disabled;
      if(isTool || faceAction || name==='grid' || name==='angle' || name==='distance' || transform || name==='pickEdge')button.setAttribute('aria-pressed',String(!!active));
      const hint=name==='grid' ? 'Привязка к сетке: '+(active?'вкл.':'выкл.')+' · шаг '+String(get('sketchGridSize').value || '1').replace('.',',')+' мм' :
        ({faceSketch:facePicking ? 'Отменить выбор грани (Esc)' : 'Выберите плоскую грань детали для эскиза',
          tangentPlane:facePicking ? 'Отменить выбор точки касания (Esc)' : 'Создать касательную плоскость к цилиндру',
          wrap:'Нанести профиль на цилиндрическую поверхность',
          line:'Отрезок (L)',circle:'Окружность (C)',rectangle:'Прямоугольник по двум углам',
          slot:'Прямой паз по двум центрам и радиусу торцов',advance:'Перейти '+(featureEditor.wraps?'к обёртке':'к выдавливанию')+' (Enter)',
          apply:source?.textContent?.trim() || 'Применить изменения',
          cancel:dimensionTool ? 'Отменить ввод размера' : source?.textContent?.trim(),
          closeEdge:'Закрыть обработку рёбер'})[name] || label;
      if(button.title!==hint)button.title=hint;
      state.sketchTools.push({name,label,hint,icon:'liquid-'+icon+'-symbolic',enabled:!disabled,active:!!active});
    }
    window.syncModelingPanes?.(modelStage,modelTitle,state.modelContext,state.sketchTools);
    if(toolbar.hidden===state.visible)toolbar.hidden=!state.visible;
    for(const button of buttons){
      if(button.hidden || !workspaceAllowsTool(button.dataset.tool))continue;
      const name=button.dataset.tool;
      const symbol=button.querySelector('use').getAttribute('href').slice(1).replace(/Icon$/, '').toLowerCase();
      state.tools.push({name,icon:'liquid-'+symbol+'-symbolic',label:button.getAttribute('aria-label'),
        hint:button.title,enabled:!button.disabled});
      if(button.getAttribute('aria-pressed')==='true')state.active=name;
    }
    for(const button of camera.querySelectorAll('button')){
      state.camera.push({id:button.id,active:button.getAttribute('aria-pressed')==='true',
        label:button.querySelector('span').textContent, hint:button.title});
    }
    form.targets.clear();
    modelForm.targets.clear();
    state.modelOutline=modelOpen ? modelForm.rows(outline) : [];
    if(modelOpen)state.modelFields=modelForm.rows(modelFields);
    if(hasScene && !panel.hidden){
      const page=panel.querySelector('[data-fields]:not([hidden])');
      if(page){
        state.token=JSON.stringify([viewer.token,[...selectedParts],page.dataset.fields]);
        state.fields=form.rows(page);
        state.footer=form.rows(panel.querySelector('.transform-actions'));
      }
    }
    const serialized=JSON.stringify(state);
    if(serialized!==previous){previous=serialized;post({cmd:'scene_tools',state});}
  }
  function schedule(){if(!queued){queued=true;queueMicrotask(sync);}}
  window.syncSceneTools=schedule;
  new MutationObserver(schedule).observe(toolbar,{attributes:true,subtree:true,
    attributeFilter:['aria-pressed','disabled','inert','hidden']});
  new MutationObserver(schedule).observe(panel,{attributes:true,subtree:true,childList:true,characterData:true,
    attributeFilter:['hidden','disabled','open','min','max','aria-pressed']});
  new MutationObserver(schedule).observe(camera,{attributes:true,subtree:true,childList:true,attributeFilter:['aria-pressed','aria-label']});
  new MutationObserver(schedule).observe(outline,{subtree:true,attributes:true,childList:true,characterData:true});
  new MutationObserver(schedule).observe(modelFields,{attributes:true,subtree:true,childList:true,characterData:true,
    attributeFilter:['hidden','disabled','open','min','max','aria-pressed']});
  for(const event of ['input','change'])modelFields.addEventListener(event,schedule);
  new ResizeObserver(schedule).observe(canvas);
  inspectorToggle.onclick=()=>{
    const collapsed=modelPanel.classList.toggle('collapsed');
    const label=collapsed?'Показать инспектор':'Свернуть инспектор';
    inspectorToggle.setAttribute('aria-expanded',String(!collapsed));
    inspectorToggle.setAttribute('aria-label',label);
    inspectorToggle.title=label;
    if(collapsed){
      window.modelingEdge.cancel?.();
      window.holeEdgePicker?.cancel();
    }
    schedule();
  };
  window.modelingFieldAction=({id,action,value,token,revision:serial})=>{
    const node=modelForm.targets.get(id);
    const currentRevision=Number.isSafeInteger(serial) && serial>=modelRevision;
    if(currentRevision){
      modelRevision=serial;
      previous='';
    }
    if(workspacePage==='modelingTab' && !modelPanel.hidden && !modelButton.matches(':disabled') &&
       token===modelToken() && node && !node.matches(':disabled') && currentRevision){
      if(action==='click')node.click();
      else if(action==='section')node.open=value;
      else if(action==='enter')node.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
      else if(action==='sketch')node.dispatchEvent(new CustomEvent('sketchprofile',{detail:value}));
      else applyNativeField(node,action,value);
    }
    schedule();
  };
  window.sceneFieldAction=({id,action,value,token,revision:serial})=>{
    revision=serial;
    const page=panel.querySelector('[data-fields]:not([hidden])');
    const node=form.targets.get(id);
    if(page && token===JSON.stringify([viewer.token,[...selectedParts],page.dataset.fields]) && node &&
       !showingLayers && !panel.hidden && !node.matches(':disabled') && !get('settings').disabled){
      if(action==='click')node.click();
      else if(action==='section')node.open=value;
      else if(action==='enter')node.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
      else applyNativeField(node,action,value);
    }
    schedule();
  };
  function showModelingField(id){
    window.showModelingFields?.();
    if(modelPanel.classList.contains('collapsed'))inspectorToggle.click();
    if(window.webkit?.messageHandlers?.liquid)post({cmd:'modeling_inspector_show',field:id});
    else get(id).focus();
  }
  window.focusModelingField=showModelingField;
  window.sceneSketchAction=name=>{
    const action=sketchActions.find(item=>item[0]===name);
    if(!action || get(action[1]).hidden || get(action[1]).disabled || workspacePage!=='modelingTab')return;
    if(['orbit','move','rotate','scale'].includes(name)){window.selectSceneTool(name);return;}
    if(name==='grid'){window.sketchGridToggle?.();schedule();return;}
    const distanceOpen=window.sketchDistancePick?.open;
    const dimensionPick=distanceOpen ? window.sketchDistancePick : window.sketchAnglePick;
    if(dimensionPick?.open && ['distance','angle','cancel','apply'].includes(name)){
      if(name==='apply')get(distanceOpen?'modelingDistanceApply':'modelingAngleApply').click();
      else dimensionPick.cancel();
      schedule();return;
    }
    if(name==='angle' || name==='distance'){
      const id=action[2],button=get(id);
      if(!button.disabled){button.click();showModelingField(id);}
      schedule();return;
    }
    if(name==='newSketch'){
      get('modelingFeatures').open=true;featureEditor.sync(true);
      if(!get('modelingStartSketch').disabled){get('modelingStartSketch').click();showModelingField('modelingSketchPlane');}
      schedule();return;
    }
    if(name==='wrap'){
      const id=featureEditor.startWrap();
      if(id)showModelingField(id);
      schedule();return;
    }
    if(name==='faceSketch' || name==='tangentPlane'){
      const picking=window.sketchFacePick?.toggle(name==='tangentPlane');
      schedule();
      if(picking)queueMicrotask(()=>showModelingField('modelingFaceSketchHint'));
      return;
    }
    if(name==='pattern' || name==='circularPattern'){
      get('modelingFeatures').open=true;featureEditor.sync(true);
      const target=get(name==='pattern'?'modelingStartPattern':'modelingStartCircularPattern');
      if(!target.disabled){target.click();showModelingField('modelingPatternSource');}
      schedule();return;
    }
    if(name==='closeEdge'){window.modelingEdge.cancel?.();get('modelingEdge').open=false;schedule();return;}
    if(name==='chamfer' || name==='fillet'){
      get('modelingEdge').open=true;get('edgeOperation').value=name;
      get('edgeOperation').dispatchEvent(new Event('input',{bubbles:true}));
      showModelingField('edgeSize');
      window.modelingEdge.sync(true);
      if(!window.modelingEdge.picking)get('pickModelEdge').click();
      schedule();return;
    }
    if(name==='hole'){
      get('primitiveKind').closest('details').open=true;
      get('primitiveKind').value='cylinder';get('primitiveOperation').value='cutter';
      get('primitiveOperation').dispatchEvent(new Event('input',{bubbles:true}));
      showModelingField('primitiveX');schedule();return;
    }
    if(drawingTools.includes(name) && get('modelingSketchShape').value!=='polygon'){
      if(!window.convertSketchToPolygon?.())return;
    }
    const target=name==='apply' ? get(!get('modelingPatternFields').hidden?'modelingApplyPattern':!get('modelingExtrudeFields').hidden?'modelingApplyExtrusion':
      !get('modelingEdgeFeatureFields').hidden?'modelingApplyEdgeFeature':'applyModelEdge') : get(action[2]);
    if(!target.disabled)target.click();
    schedule();
  };
  for(const [name,id] of sketchActions)get(id).onclick=()=>window.sceneSketchAction(name);
  window.sceneCamera=id=>{
    const button=get(id);
    if(camera.contains(button) && !get('settings').disabled && !showingLayers)button.click();
    previous='';schedule();
  };
  window.selectSceneTool=name=>{
    const button=buttons.find(b=>b.dataset.tool===name);
    if(button && !button.hidden && !button.disabled && !toolbar.inert && workspaceAllowsTool(name) && !get('settings').disabled){
      button.click();
    }
    previous='';schedule();
  };
  schedule();
})();

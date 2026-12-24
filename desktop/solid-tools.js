// Solid operations share the plate transaction and the source-mesh face IDs.
(() => {
  const base = get('booleanBase'), operation = get('booleanOperation');
  const pick = get('pickSurfaceText'), apply = get('applySurfaceText');
  const fields = {text:get('surfaceText'), style:get('surfaceTextStyle'), align:get('surfaceTextAlign'), mode:get('surfaceTextMode'),
    height:get('surfaceTextHeight'), depth:get('surfaceTextDepth'), angle:get('surfaceTextAngle'),
    fit:get('surfaceTextFit')};
  const surface = () => fields.fit.value==='follow' ? 'поверхности' : 'плоской площадке';
  const anchor = {left:'левый край', center:'центр', right:'правый край'};
  let options='', selection='', picking=false, placement=null;

  function stopPicking(){
    picking=false;
    pick.setAttribute('aria-pressed','false');
  }
  function sync(locked = active || !!transfer || layoutPending || fieldEdits || tableTools.dragging() || showingLayers){
    const selected = parts.filter(p=>selectedParts.has(p.id));
    const models = selected.map(p=>[p.id,partSelector.children[parts.indexOf(p)]?.querySelector('strong')?.textContent || p.name]);
    const key = JSON.stringify(models);
    if(key !== options){
      const previous = base.value;
      base.replaceChildren(...models.map(([id,name])=>new Option(name,id)));
      if(models.some(([id])=>id===previous))base.value=previous;
      options=key;
    }
    // Suggest subtraction once per selection, leaving later manual choices intact.
    const selectionKey=JSON.stringify(selected.map(p=>[p.id,!!p.cutter,p.printEnabled!==false]).sort((a,b)=>String(a[0]).localeCompare(String(b[0]))));
    if(selectionKey!==selection){
      selection=selectionKey;
      const solids=selected.filter(p=>!p.cutter && p.printEnabled!==false);
      if(solids.length===1 && selected.length>1 && selected.every(p=>p===solids[0] || p.cutter)){
        base.value=solids[0].id;
        operation.value='difference';
      }
    }
    const multiple = selected.length >= 2;
    const ready = !locked && !!viewer.token;
    get('applyBoolean').disabled=base.disabled=operation.disabled=!ready || !multiple;
    get('booleanHint').textContent=!multiple?'Выберите минимум две модели.':
      operation.value==='difference'?'Остальные выбранные модели вычитаются из основной.':
      'Настройки результата берутся из основной модели.';
    const single = !!selectedPartId && selected.length===1;
    pick.disabled=!ready || !single;
    for(const field of Object.values(fields))field.disabled=pick.disabled;
    if(placement && (placement.token!==viewer.token || placement.part!==selectedPartId)){
      placement=null;
      viewer.refreshView();
    }
    if(pick.disabled || !visible()){
      if(picking)stopPicking();
    }
    apply.disabled=pick.disabled || picking || !placement || !fields.text.value.trim() ||
      !Object.values(fields).every(field=>field.validity.valid);
    const edge = anchor[fields.align.value];
    get('surfaceTextHint').textContent=!single?'Выберите одну модель.':
      picking?`Щёлкните по ${surface()}, чтобы указать ${edge} надписи.`:
      placement?`В выбранной точке будет ${edge} надписи.`:`Укажите ${edge} надписи на ${surface()}.`;
  }
  function visible(){
    return !get('sideObjects').hidden && !get('preparePanels').hidden &&
      !get('settingsSidebar').hidden && get('surfaceTextTools').open;
  }
  pick.onclick=()=>{
    if(picking){stopPicking();sync();return;}
    if(viewer.draining)viewer.mode(get('mode').value);
    tableTools.orbit();
    picking=true;
    pick.setAttribute('aria-pressed','true');
    get('view').focus();
    sync();
  };
  apply.onclick=()=>{
    if(!placement || apply.disabled)return;
    tableTools.preserveCamera();
    status('Построение надписи…');
    edit('surface_text',{token:placement.token,mark:placement.mark,
      spec:{text:fields.text.value.trim(),style:fields.style.value,align:fields.align.value,
        mode:fields.mode.value,height:fields.height.valueAsNumber,
        depth:fields.depth.valueAsNumber,angle:fields.angle.valueAsNumber,follow:fields.fit.value==='follow'}});
  };
  get('applyBoolean').onclick=()=>{
    tableTools.preserveCamera();
    status('Расчёт булевой операции…');
    window.cadPreview?.clear('booleanTools');
    edit('boolean',{operation:operation.value,base:base.value});
  };
  operation.oninput=()=>sync();
  for(const field of Object.values(fields))field.oninput=()=>sync();
  get('surfaceTextTools').addEventListener('toggle',()=>{sync();viewer.refreshView();});
  window.addEventListener('keydown',e=>{
    if(picking && e.key==='Escape'){stopPicking();sync();e.preventDefault();}
  });
  window.solidTools={
    sync,
    cancelPick(){if(picking){stopPicking();sync();}},
    get picking(){return picking;},
    get mark(){return placement && placement.token===viewer.token && visible() ? placement.mark : null;},
    pickFace(hit){
      const part=parts.find(p=>p.id===selectedPartId);
      if(!part || !hit || hit[0]<part.first || hit[0]>=part.end){
        get('surfaceTextHint').textContent=`Щёлкните по ${surface()} выбранной модели.`;
        return;
      }
      placement={token:viewer.token,part:part.id,mark:hit};
      stopPicking();sync();viewer.refreshView();
    }
  };
})();

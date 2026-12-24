(() => {
  const pick = get('pickSurfaceText'), apply = get('applySurfaceText');
  const fields = {text:get('surfaceText'), style:get('surfaceTextStyle'), align:get('surfaceTextAlign'), mode:get('surfaceTextMode'),
    height:get('surfaceTextHeight'), depth:get('surfaceTextDepth'), angle:get('surfaceTextAngle'),
    fit:get('surfaceTextFit')};
  const surface = () => fields.fit.value==='follow' ? 'поверхности' : 'плоской площадке';
  const anchor = {left:'левый край', center:'центр', right:'правый край'};
  let picking=false, placement=null;

  function stopPicking(){
    picking=false;
    pick.setAttribute('aria-pressed','false');
  }
  function sync(locked = active || !!transfer || layoutPending || fieldEdits || tableTools.dragging() || showingLayers){
    const selected = parts.filter(p=>selectedParts.has(p.id));
    const ready = !locked && !!viewer.token;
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
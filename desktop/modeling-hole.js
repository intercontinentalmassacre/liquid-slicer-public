function modelingHoleEditor(){
  const section=get('modelingHole'), reference=get('modelingHoleReference'), baseField=get('modelingHoleBase');
  const axes=['X','Y'];
  const sides=axes.map(axis=>get('modelingHole'+axis+'Side'));
  const inputs=axes.map(axis=>get('modelingHole'+axis+'Offset'));
  const boundaries=axes.map(axis=>get('modelingHole'+axis+'Boundary'));
  const labels=axes.map(axis=>get('modelingHole'+axis+'Label'));
  const picks=axes.map(axis=>get('pickHoleEdge'+axis));
  const apply=get('applyModelingHole'), hint=get('modelingHoleHint');
  const edges=createHoleEdgeReferences();
  let open=false, locked=true, usingEdges=false, cutter=null, base=null, current=null, refs=null;
  let choicesKey, choiceScope, geometryKey;
  const edited=[false,false];

  function setText(node,text){
    if(node.textContent!==text)node.textContent=text;
  }
  function setFlag(node,attribute,value){
    if(node[attribute]!==value)node[attribute]=value;
  }
  function display(axis,value){
    edited[axis]=false;
    inputs[axis].value=Number.isFinite(value) ? String(Number(value.toFixed(5))) : '';
    inputs[axis].setCustomValidity('');
  }
  function targetOffsets(){
    return inputs.map((input,axis)=>edited[axis] ? input.valueAsNumber : current?.[axis]);
  }
  function holeSpec(){
    return {base:base.id,cutter:cutter.id,offsets:targetOffsets(),
      ...(usingEdges ? {refs,token:viewer.token} : {sides:sides.map(field=>field.value)})};
  }
  function updateApply(){
    const target=targetOffsets();
    setFlag(apply,'disabled',locked || !current || (usingEdges && !refs) ||
      target.some(value=>!Number.isFinite(value) || value<0) ||
      !target.some((value,axis)=>Math.abs(value-current[axis])>1e-8));
    globalThis.window?.updateModelingPreview?.(section.id,'position_hole',apply.disabled ? null : holeSpec());
  }
  function boundsOffsets(){
    return base.size.slice(0,2).map((extent,axis)=>{
      const direction=sides[axis].value==='min' ? 1 : -1;
      const offset=extent/2+direction*(cutter.xy[axis]-base.xy[axis]);
      return Math.abs(offset)<=1e-8 ? 0 : offset;
    });
  }
  function sync(panelOpen){
    open=panelOpen;
    const picked=parts.filter(part=>selectedParts.has(part.id));
    const cutters=picked.filter(part=>part.cutter);
    const paired=cutters.length===1 && picked.length===2;
    const solo=cutters.length===1 && picked.length===1;
    cutter=paired || solo ? cutters[0] : null;
    const models=paired ? picked.filter(part=>!part.cutter) : solo ? parts.filter(part=>!part.cutter) : [];
    const scope=JSON.stringify([get('plateSelect').value,cutter?.id,paired]);
    const options=JSON.stringify([scope,models.map(part=>[part.id,part.name])]);
    if(options!==choicesKey){
      const chosen=paired ? models[0].id : scope===choiceScope ? baseField.value : '';
      const items=models.map(part=>new Option(part.name,part.id));
      if(!paired)items.unshift(new Option('Выберите модель',''));
      baseField.replaceChildren(...items);
      baseField.value=models.some(part=>part.id===chosen) ? chosen : '';
      choicesKey=options;
      choiceScope=scope;
    }
    base=models.find(part=>part.id===baseField.value) ?? null;
    locked=!open || !section.open || get('modelingToggle').matches(':disabled');
    setFlag(baseField,'disabled',locked || !solo || !models.length);
    setFlag(reference,'disabled',locked || !base);
    usingEdges=reference.value==='edges';
    const pairValid=!!(base && cutter);
    edges.sync(base,cutter,!locked && pairValid && usingEdges);
    refs=usingEdges && pairValid ? edges.payload() : null;
    current=pairValid ? (usingEdges ? (refs && edges.current()) : boundsOffsets()) : null;
    const key=JSON.stringify([scope,base && [base.id,base.xy,base.bottom,base.size],
      cutter && [cutter.xy,cutter.bottom,cutter.size],usingEdges,refs,usingEdges ? current : null]);
    if(key!==geometryKey){
      geometryKey=key;
      inputs.forEach((_,axis)=>display(axis,current?.[axis]));
    }
    for(const [axis,name] of axes.entries()){
      setFlag(picks[axis],'hidden',!usingEdges);
      setFlag(boundaries[axis],'hidden',usingEdges);
      setFlag(sides[axis],'disabled',locked || !pairValid || usingEdges);
      setFlag(inputs[axis],'disabled',locked || !current);
      setText(labels[axis],usingEdges ? (axis===0 ? 'До первого ребра, мм' : 'До второго ребра, мм') : 'Отступ по '+name+', мм');
    }
    const distance=current?.map(value=>fieldNumber(value).toLocaleString('ru-RU',{maximumFractionDigits:3}));
    setText(hint,!cutter ? 'Выберите заготовку отдельно или вместе с моделью-основой.' :
      !models.length ? 'Добавьте модель-основу на стол.' :
      !base ? 'Выберите модель-основу на активном столе.' :
      !current ? 'Выберите два прямых ребра модели.' :
      usingEdges ? 'Сейчас до рёбер: '+distance.join(' мм и ')+' мм.' :
      'Сейчас от выбранных габаритных границ: X '+distance[0]+' мм, Y '+distance[1]+' мм.');
    updateApply();
  }

  baseField.oninput=reference.oninput=()=>sync(open);
  for(const [axis,input] of inputs.entries()){
    input.oninput=()=>{edited[axis]=true;updateApply();};
    input.onkeydown=event=>{if(event.key==='Enter')apply.click();};
    sides[axis].oninput=()=>{
      if(!base || !cutter || usingEdges)return;
      display(axis,boundsOffsets()[axis]);
      sync(open);
    };
  }
  apply.onclick=()=>{
    sync(!get('modelingEditor').hidden && !showingLayers);
    if(apply.matches(':disabled'))return;
    if(usingEdges && !refs)return;
    globalThis.window?.cadPreview?.clear(section.id);
    tableTools.preserveCamera();
    edit('position_hole',holeSpec());
  };
  return {sync};
}

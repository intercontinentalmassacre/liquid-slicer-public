// The table-aligned bounds come from the posed meshes, not their local dimensions.
function modelingPlateBounds(items){
  if(!items.length)return null;
  const low=[Infinity,Infinity,Infinity],high=[-Infinity,-Infinity,-Infinity];
  for(const part of items){
    const corner=[part.xy[0]-part.size[0]/2,part.xy[1]-part.size[1]/2,part.bottom];
    for(let axis=0;axis<3;axis++){
      low[axis]=Math.min(low[axis],corner[axis]);
      high[axis]=Math.max(high[axis],corner[axis]+part.size[axis]);
    }
  }
  const size=items.length===1 ? items[0].size.slice() : high.map((value,axis)=>value-low[axis]);
  if(![...low,...high,...size].every(Number.isFinite) || size.some(value=>value<0))return null;
  // Match the engine's flat-axis tolerance after a right-angle rotation.
  const flatTolerance=8*Number.EPSILON*2**Math.floor(Math.log2(Math.max(1,...size)));
  return {bounds:[low,high],size:size.map(length=>length<=flatTolerance ? 0 : length)};
}

function modelingSizeEditor(){
  const section=get('modelingDimensions');
  const inputs=['X','Y','Z'].map(axis=>get('modelingSize'+axis));
  const link=get('modelingKeepProportions'), apply=get('applyModelingSize'), hint=get('modelingSizeHint');
  let context, baseline=null, target=[], lastAxis=null;
  let overlay=null, sourceBounds=null;

  function setDisabled(node,disabled){
    if(node.disabled!==disabled)node.disabled=disabled;
  }
  function display(axis,value){
    const input=inputs[axis];
    input.setCustomValidity('');
    input.value=Number.isFinite(value) ? String(fieldNumber(value)) : '';
  }
  function validSize(value,axis){
    return Number.isFinite(value) && (baseline[axis]===0 ? value===0 : value>0);
  }
  function linkAxes(axis){
    const factor=target[axis]/baseline[axis];
    for(let i=0;i<3;i++){
      if(i===axis)continue;
      target[i]=baseline[i]===0 ? 0 : baseline[i]*factor;
      display(i,target[i]);
    }
  }
  function refreshApply(locked){
    const valid=baseline && target.every(validSize);
    const changed=valid && target.some((value,axis)=>value!==baseline[axis]);
    setDisabled(apply,locked || !changed);
    globalThis.window?.updateModelingPreview?.(section.id,'size_selection',apply.disabled ? null : {dimensions:target.slice()});
    let bounds=sourceBounds;
    if(bounds && !locked && changed){
      const [low,high]=bounds;
      const start=low.map((value,axis)=>axis===2 ? value : (value+high[axis]-target[axis])/2);
      bounds=[start,start.map((value,axis)=>value+target[axis])];
    }
    const overlayKey=bounds && JSON.stringify(bounds);
    if(overlayKey!==overlay){
      overlay=overlayKey;
      viewer.setModelDimensions?.(bounds);
    }
    const text=!baseline ? 'Выберите модели на столе.' :
      !baseline.some(value=>value>0) ? 'У выделения нулевые габариты.' :
      !valid ? 'Укажите положительный размер для каждой ненулевой оси.' : '';
    if(hint.textContent!==text)hint.textContent=text;
    if(hint.hidden!==!text)hint.hidden=!text;
  }
  function sync(open){
    const items=parts.filter(part=>selectedParts.has(part.id));
    const frame=modelingPlateBounds(items);
    const key=JSON.stringify([get('plateSelect').value,items.map(part=>
      [part.id,part.xy,part.bottom,part.size,part.angles,part.scale,part.mirrored])]);
    if(key!==context){
      context=key;
      baseline=frame?.size ?? null;
      target=baseline?.slice() ?? [];
      lastAxis=null;
      inputs.forEach((_,axis)=>display(axis,target[axis]));
    }
    const locked=!open || !section.open || get('modelingToggle').matches(':disabled') || !baseline;
    for(const [axis,input] of inputs.entries()){
      setDisabled(input,locked || baseline[axis]===0);
    }
    setDisabled(link,locked || !baseline.some(value=>value>0));
    sourceBounds=open && section.open ? frame?.bounds ?? null : null;
    refreshApply(locked);
  }
  inputs.forEach((input,axis)=>{
    input.oninput=()=>{
      if(input.matches(':disabled'))return;
      target[axis]=input.valueAsNumber;
      lastAxis=axis;
      if(link.checked && validSize(target[axis],axis))linkAxes(axis);
      refreshApply(false);
    };
    input.onkeydown=event=>{
      if(event.key==='Enter')apply.click();
    };
  });
  link.oninput=()=>{
    if(link.checked && lastAxis!==null && validSize(target[lastAxis],lastAxis))linkAxes(lastAxis);
    refreshApply(false);
  };
  apply.onclick=()=>{
    sync(!get('modelingEditor').hidden && !showingLayers);
    if(apply.matches(':disabled'))return;
    tableTools.preserveCamera();
    globalThis.window?.cadPreview?.clear(section.id);
    edit('size_selection',{dimensions:target.slice()});
  };
  return {sync};
}

// The viewer resolves a nearby geometric edge. Keep its original indices for the engine.
const MAX_MODELLING_EDGE_PICKS=64;

function toggleModellingEdge(edges,key,edge){
  if(edges.delete(key))return true;
  if(edges.size>=MAX_MODELLING_EDGE_PICKS)return false;
  edges.set(key,edge);
  return true;
}

function modelingEdgePickList(select,count,remove,clear){
  let key;
  return function sync(picks,locked){
    const labels=picks.map(({face,edge},i)=>
      (i+1)+'. Ребро '+(edge+1)+' грани '+(face+1));
    const signature=JSON.stringify(labels);
    if(key!==signature){
      const index=Number(select.value);
      select.replaceChildren(...labels.map((label,i)=>new Option(label,String(i))));
      if(labels.length)select.value=String(Number.isInteger(index) && index>=0 ? Math.min(index,labels.length-1) : 0);
      key=signature;
    }
    const label='Выбрано рёбер: '+picks.length;
    if(count.textContent!==label)count.textContent=label;
    for(const node of [select,remove,clear]){
      const disabled=locked || !picks.length;
      if(node.disabled!==disabled)node.disabled=disabled;
    }
  };
}

function modelingEdgeEditor(){
  const section=get('modelingEdge'), operation=get('edgeOperation'), size=get('edgeSize');
  const pickButton=get('pickModelEdge'), apply=get('applyModelEdge'), hint=get('edgeHint');
  const list=get('modelingEdgeSelections'), remove=get('removeModelEdge'), clearButton=get('clearModelEdges');
  const syncList=modelingEdgePickList(list,get('modelingEdgeCount'),remove,clearButton);
  const marks=new Map();
  const previewOwner='modeling-edge';
  const refreshPreviewStatus=()=>window.cadPreview &&
    showCadPreviewStatus(get('edgeCadPreviewStatus'),previewOwner);
  window.addEventListener('cadpreviewchange',refreshPreviewStatus);
  let picking=false, context='', open=false, pickError='';
  const selected=()=>parts.filter(part=>selectedParts.has(part.id));
  const local=(part,mark)=>({face:mark.face-part.first,edge:mark.edge});
  function edgeArgs(part,picks){
    return {part:part.id,token:viewer.token,picks,operation:operation.value,size:size.valueAsNumber};
  }
  function stop(){
    const changed=picking;
    picking=false;
    pickError='';
    if(changed)viewer.refreshView();
  }
  function clear(){
    window.cadPreview?.clear(previewOwner);
    stop();
    if(marks.size){
      marks.clear();
      viewer.refreshView();
    }
  }
  function sync(isOpen){
    open=isOpen;
    const chosen=selected(), part=chosen[0];
    const next=JSON.stringify([viewer.token,chosen.map(p=>p.id)]);
    if(next!==context){context=next;clear();}
    const hasTarget=open && !get('modelingFeatureStart').hidden && section.open && !section.hidden && !showingLayers && chosen.length===1 && !part.hidden && !!viewer.token;
    const locked=!hasTarget || get('modelingToggle').matches(':disabled');
    if(!hasTarget)clear();
    else if(locked && picking)stop();
    for(const node of [operation,size,pickButton])if(node.disabled!==locked)node.disabled=locked;
    const pressed=String(picking);
    if(pickButton.getAttribute('aria-pressed')!==pressed)pickButton.setAttribute('aria-pressed',pressed);
    const caption=picking ? 'Завершить выбор' : 'Выбрать рёбра';
    if(pickButton.textContent!==caption)pickButton.textContent=caption;
    const picks=part ? [...marks.values()].map(mark=>local(part,mark)) : [];
    syncList(picks,locked);
    const disabled=locked || !picks.length || !size.validity.valid || !(size.valueAsNumber>0);
    if(apply.disabled!==disabled)apply.disabled=disabled;
    if(!disabled && !picking)window.cadPreview?.request(previewOwner,{action:'finish_edge',...edgeArgs(part,picks)});
    else window.cadPreview?.clear(previewOwner);
    const message=chosen.length!==1 ? 'Выберите одну модель.' :
      picking ? pickError || 'Щёлкайте по рёбрам, чтобы добавить или снять их. Esc завершает выбор.' :
      picks.length ? 'Размер применяется ко всем выбранным рёбрам.' : 'Укажите рёбра модели.';
    if(hint.textContent!==message)hint.textContent=message;
  }
  pickButton.onclick=()=>{
    if(pickButton.disabled)return;
    if(picking){stop();sync(open);return;}
    window.holeEdgePicker?.cancel();window.solidTools?.cancelPick();window.supportConnectionTools?.close();
    window.geometryDiagnostics?.clearFaces();
    tableTools.orbit();picking=true;
    viewer.refreshView();
    get('view').focus();sync(open);
  };
  function pick(x,y){
    if(window.modelingEdgeFeaturePick?.picking){
      window.modelingEdgeFeaturePick.pick(x,y);
      return;
    }
    sync(open);
    if(!picking)return;
    const part=selected()[0],edge=viewer.pickModelEdge(x,y,part);
    if(!edge){pickError='Щёлкните ближе к ребру между двумя гранями.';sync(open);return;}
    const key=edge.key ?? (edge.points ? JSON.stringify(edge.points.map(p=>JSON.stringify(p)).sort()) :
      edge.face+':'+edge.edge);
    pickError=toggleModellingEdge(marks,key,{...edge,token:viewer.token,part:part.id}) ? '' :
      'Можно выбрать не более '+MAX_MODELLING_EDGE_PICKS+' рёбер.';
    viewer.refreshView();sync(open);
  }
  operation.oninput=()=>{
    get('edgeSizeLabel').textContent=operation.value==='fillet'?'Радиус, мм':'Ширина, мм';sync(open);
  };
  size.oninput=()=>sync(open);
  remove.onclick=()=>{
    if(remove.disabled)return;
    marks.delete([...marks.keys()][Number(list.value)]);
    viewer.refreshView();sync(open);
  };
  clearButton.onclick=()=>{
    if(clearButton.disabled)return;
    marks.clear();pickError='';
    viewer.refreshView();sync(open);
  };
  apply.onclick=()=>{
    sync(open);
    if(apply.disabled)return;
    const part=selected()[0], picks=[...marks.values()].map(mark=>local(part,mark));
    stop();
    window.cadPreview?.clear(previewOwner);
    tableTools.preserveCamera();
    edit('finish_edge',edgeArgs(part,picks));
    sync(open);
  };
  section.addEventListener('toggle',()=>sync(open));
  window.addEventListener('keydown',event=>{
    if(event.key!=='Escape' || (!picking && !window.modelingEdgeFeaturePick?.picking))return;
    if(window.modelingEdgeFeaturePick?.picking)window.modelingEdgeFeaturePick.pause();
    else{stop();sync(open);}
    event.preventDefault();event.stopImmediatePropagation();
  },true);
  return {sync,pick,cancel:()=>{clear();sync(open);},
    get picking(){return picking || !!window.modelingEdgeFeaturePick?.picking;},
    get target(){return picking ? selected()[0] : null;},
    get marks(){return [...marks.values()];},
    get mark(){return marks.values().next().value ?? null;}};
}

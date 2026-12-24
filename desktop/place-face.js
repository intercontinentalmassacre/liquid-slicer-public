// Native hull polygons arrive in the selected part's oriented, centred frame.
function placementFaces(scene,apply){
  const group=get('placementFaces'), note=get('faceHint');
  const message=get('faceMessage'), lowest=get('lowestFace');
  let key=null, planes=[], hovered=null, best=null;
  lowest.onclick=()=>{
    if(best && key===viewer.token+'/'+selectedPartId && !fieldEdits && !layoutPending && !active && !transfer)apply(best);
  };
  function hover(face){
    hovered?.element.classList.remove('over');
    hovered=face;
    face?.element.classList.add('over');
    get('view').classList.toggle('face-hover',!!face);
  }
  function clear(){
    best=null;lowest.hidden=true;key=null;planes=[];group.replaceChildren();hover(null);note.hidden=true;
  }
  function draw(part,center,shapes){
    const request=viewer.token+'/'+part.id;
    if(key!==request){
      clear();key=request;
      message.textContent='Поиск площадок…';
      post({cmd:'placement_planes',part:part.id,faceRequest:request});
    }
    note.hidden=false;
    lowest.disabled=fieldEdits || layoutPending || active || !!transfer;
    const origin=scene.project(center);
    for(const [index,plane] of planes.entries()){
      const tip=scene.project(center.map((v,i)=>v+plane.normal[i]));
      plane.visible=tip[2]>origin[2]+.0001;
      plane.element.style.display=plane.visible?'':'none';
      if(!plane.visible)continue;
      const points=plane.polygon.map(p=>scene.project(p.map((v,i)=>v+center[i])));
      if(shapes)shapes.push({kind:'face',points:points.map(p=>p.slice(0,2)),hit:'face'+index});
      else plane.element.setAttribute('points',points.map(p=>p[0]+','+p[1]).join(' '));
    }
  }
  function receive(m){
    if(!m.faceRequest || m.faceRequest!==key)return;
    planes=(m.planes || []).map(plane=>{
      const element=document.createElementNS('http://www.w3.org/2000/svg','polygon');
      return {...plane,element,visible:false};
    });
    group.replaceChildren(...planes.map(p=>p.element));
    message.textContent=m.faceError || (planes.length?'Выберите площадку на детали.':'Подходящих плоских площадок нет.');
    // For equal heights prefer a larger footprint, then the smaller rotation.
    best=null;
    for(const p of planes){
      const tied=best && Math.abs(p.height-best.height)<1e-5;
      if(!best || p.height<best.height-1e-5 || (tied && (p.area>best.area+1e-5 ||
          (Math.abs(p.area-best.area)<1e-5 && p.normal[2]<best.normal[2]))))best=p;
    }
    if(best){
      lowest.textContent='Минимальная высота · '+mm.format(best.height)+' мм';
      lowest.hidden=false;
    }
    scene.redraw();
  }
  function pick(at){
    const p=new DOMPoint(...at);
    return planes.find(plane=>plane.visible && plane.element.isPointInFill(p));
  }
  return {draw,receive,clear,pick,hover,byHandle:key=>/^face\d+$/.test(key)?planes[Number(key.slice(4))]:null};
}

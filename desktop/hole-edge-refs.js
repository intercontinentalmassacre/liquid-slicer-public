// Two straight edge references for dimensioning a cutter in the bed plane.
function createHoleEdgeReferences(){
  const buttons=['pickHoleEdgeX','pickHoleEdgeY'].map(get), guide=get('holeEdgeGuide');
  let base=null,cutter=null,enabled=false,context='',sceneToken=null,slot=null,refs=[null,null],message='';
  function line(ref){
    const [a,b]=ref.points;
    const dx=b[0]-a[0],dy=b[1]-a[1],length=Math.hypot(dx,dy);
    return length<1e-7 ? null : [-dy/length,dx/length];
  }
  function update(){
    for(const [i,button] of buttons.entries()){
      if(button.disabled===enabled)button.disabled=!enabled;
      const pressed=String(slot===i);
      if(button.getAttribute('aria-pressed')!==pressed)button.setAttribute('aria-pressed',pressed);
    }
    const note=message || (slot!==null ? 'Щёлкните по ребру основы на сцене. Esc отменяет выбор.' :
      refs.every(Boolean) ? 'Отступы измеряются перпендикулярно прямым рёбер в проекции XY, со стороны центра заготовки.' :
      'Укажите на основе два непараллельных ребра в проекции XY.');
    if(guide.textContent!==note)guide.textContent=note;
    if(guide.hidden===enabled)guide.hidden=!enabled;
  }
  function changed(){
    update();viewer.refreshView();window.syncSceneTools?.();
  }
  function cancel(){
    if(slot!==null){slot=null;message='';changed();}
  }
  function pick(edge){
    if(!enabled || slot===null)return;
    const normal=edge && line(edge),other=refs[1-slot];
    if(!normal){
      message='Щёлкните ближе к ребру основы, которое имеет длину в проекции XY.';
    }else if(other && Math.abs(normal[0]*line(other)[1]-normal[1]*line(other)[0])<1e-5){
      message='Выберите другое ребро. В проекции XY эти рёбра параллельны.';
    }else{
      refs[slot]={...edge,localFace:edge.face-base.first,token:viewer.token};
      slot=null;message='';
    }
    changed();
  }
  for(const [i,button] of buttons.entries())button.onclick=()=>{
    if(!enabled)return;
    if(slot===i){cancel();return;}
    window.modelingEdge?.cancel();window.solidTools?.cancelPick();
    tableTools.orbit();
    slot=i;message='';
    get('view').focus();
    changed();
  };
  window.addEventListener('keydown',event=>{
    if(event.key==='Escape' && slot!==null){
      cancel();event.preventDefault();event.stopImmediatePropagation();
    }
  },true);
  window.holeEdgePicker={
    get picking(){return enabled && slot!==null;},get baseId(){return base?.id;},
    get marks(){return enabled ? refs.flatMap((ref,slot)=>ref ? [{...ref,slot}] : []) : [];},
    get center(){return enabled ? [...cutter.xy,base.bottom+base.size[2]] : null;},cancel,pick,
  };
  return {
    sync(nextBase,nextCutter,active){
      const key=JSON.stringify([get('plateSelect').value,nextBase?.id,nextCutter?.id]);
      if(context!==key){context=key;slot=null;refs=[null,null];message='';}
      if(sceneToken!==viewer.token){
        sceneToken=viewer.token;slot=null;
        if(sceneToken && nextBase){
          // Moving just the cutter rebuilds the scene. Keep a reference only if
          // its source face still describes the same physical edge of the base.
          refs=refs.map(ref=>{
            if(!ref)return null;
            const now=viewer.sourceEdge(nextBase,ref.localFace,ref.edge);
            const same=now && now.points.every((p,i)=>p.every((v,k)=>Math.abs(v-ref.points[i][k])<1e-4));
            return same ? {...now,localFace:ref.localFace,token:sceneToken} : null;
          });
        }
      }
      const wasEnabled=enabled;
      base=nextBase;cutter=nextCutter;enabled=!!(active && base && cutter && viewer.token);
      if(!enabled){slot=null;message='';}
      update();
      if(wasEnabled!==enabled)viewer.refreshView();
    },
    current(){
      if(!enabled || !refs.every(Boolean))return null;
      return refs.map(ref=>{
        const [nx,ny]=line(ref),a=ref.points[0];
        return Math.abs(nx*(cutter.xy[0]-a[0])+ny*(cutter.xy[1]-a[1]));
      });
    },
    payload(){return enabled && refs.every(Boolean) ? refs.map(ref=>[ref.localFace,ref.edge]) : null;},
  };
}

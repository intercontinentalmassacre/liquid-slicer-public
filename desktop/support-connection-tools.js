window.supportConnectionTools=(()=>{
  const branch=get('buildBranch'),brace=get('buildBrace'),confirm=get('confirmSupportLink');
  const mirror=get('mirrorContacts'),axis=get('mirrorContactAxis'),index=get('supportLinkIndex');
  const cancel=get('cancelSupportLink'),hint=get('supportLinkHint'),view=get('view'),panel=get('supportLinksPanel');
  const scan=get('findSymmetryPlanes'),mirrorPanel=get('mirrorSupportPanel');
  let mode=null,first=null,pending=null,locked=false,error='',list=null;
  let planes=[],planePart=null,planeToken=null,scanned=false;
  const picked=()=>selectedParts.size===1?selectedParts.values().next().value:null;

  function drawPlane(){
    const plane=planes[Number(axis.value)-2];
    if(!viewer.showSymmetryPlane)return;
    viewer.showSymmetryPlane(mirrorPanel.open && !get('sideSupports').hidden && plane?parts.find(p=>p.id===picked()):null,plane);
  }
  function clearPlanes(){
    if(!scanned)return;
    planes=[];scanned=false;
    axis.replaceChildren(new Option('YZ через центр','0'),new Option('XZ через центр','1'));
    drawPlane();
  }
  axis.onchange=drawPlane;
  mirrorPanel.addEventListener('toggle',drawPlane);
  scan.onclick=()=>edit('find_symmetry_planes',{token:viewer.token});
  function receivePlanes(message){
    if(message.symmetryToken!==viewer.token || message.symmetryPart!==picked())return;
    planes=message.symmetryPlanes;planePart=picked();planeToken=viewer.token;scanned=true;
    const fmt=n=>(Math.abs(n)<.005?0:n).toFixed(2).replace('.',',');
    const options=planes.map(({normal},i)=>new Option('Плоскость '+(i+1)+' ('+normal.map(fmt).join(' / ')+')',String(i+2)));
    axis.replaceChildren(...options,new Option('YZ через центр','0'),new Option('XZ через центр','1'));
    axis.value=options.length?'2':'0';
    drawPlane();
    if(options.length)focus(axis);
  }

  function close(){
    if(!mode)return;
    mode=null;first=null;pending=null;error='';
    viewer.showLinkOverlay([]);
    sync(locked);
  }
  function focus(button){
    button.focus();
    window.focusPrepareField?.(button);
  }
  function interpolate([a,b],t){return a.map((n,i)=>n+(b[i]-n)*t);}
  function shaftAt(x,y){
    const project=viewer.supportLinkProjection;
    const hit=viewer.pickSupportLinkSurface(x,y);
    const occlusion=hit?project(viewer.supportLinkLocation(hit))[2]:-Infinity;
    let nearest=null;
    viewer.supportStems.forEach((stem,index)=>{
      if(!stem || (mode==='brace' && first?.index===index))return;
      const [a,b]=stem.map(project);
      const dx=b[0]-a[0],dy=b[1]-a[1],length=dx*dx+dy*dy;
      if(length<16)return;
      const at=Math.max(.05,Math.min(.95,((x-a[0])*dx+(y-a[1])*dy)/length));
      const [px,py,depth]=interpolate([a,b],at),distance=Math.hypot(px-x,py-y);
      if(distance>12 || depth+.1<occlusion ||
         (nearest && (distance>nearest.distance+.5 || Math.abs(distance-nearest.distance)<=.5 && depth<nearest.depth)))return;
      nearest={index,at,point:interpolate(stem,at),depth,distance,mark:viewer.points[index].slice(0,3)};
    });
    return nearest;
  }
  function pick(x,y){
    if(locked || !mode || pending)return;
    if(mode==='branch' && !first){
      const mark=viewer.pickSupportLinkSurface(x,y);
      if(mark){first={mark,point:viewer.supportLinkLocation(mark)};error='';}
      else error='Выберите контакт на поверхности модели.';
    }else{
      const shaft=shaftAt(x,y);
      if(!shaft)error=first && mode==='brace'?'Выберите другую видимую стойку.':'Выберите видимую стойку.';
      else if(!first){first=shaft;error='';}
      else if(mode==='branch' && first.point[2]<=shaft.point[2]+.01)error='Крепление на стойке должно быть ниже контакта.';
      else{
        pending=shaft;error='';
      }
    }
    paint();
  }
  function paint(){
    if(!mode)return;
    const lines=viewer.supportStems.flatMap(stem=>stem?[{start:stem[0],end:stem[1]}]:[]);
    if(first)lines.push({start:first.point,end:pending?.point??first.point,strong:true});
    viewer.showLinkOverlay(lines);
    describe();
  }
  function describe(){
    const messages=mode==='branch'
      ?['Щёлкните модель в месте контакта ветви.','Щёлкните стойку ниже контакта.']
      :['Щёлкните первую стойку в месте крепления.','Щёлкните вторую стойку в месте крепления.'];
    hint.textContent=error || (pending?'Подтвердите связь или выберите точки заново.':messages[first?1:0]);
    confirm.disabled=locked || !pending;
  }
  function setMode(kind){
    if(mode===kind){close();return;}
    tableTools.orbit();
    mode=kind;first=null;pending=null;error='';
    viewer.viewSupportStems();
    paint();sync(locked);view.focus();
  }
  panel.addEventListener('toggle',()=>{if(!panel.open)close();});
  branch.onclick=()=>setMode('branch');
  brace.onclick=()=>setMode('brace');
  cancel.onclick=()=>{const button=mode==='branch'?branch:brace;close();focus(button);};
  get('restartSupportLink').onclick=()=>{first=null;pending=null;error='';paint();view.focus();};
  confirm.onclick=()=>{
    if(!mode || !pending || locked)return;
    const link={kind:mode,source:first.mark,target:pending.mark,targetAt:pending.at};
    if(mode==='brace')link.sourceAt=first.at;
    const button=mode==='branch'?branch:brace;
    close();focus(button);
    if(!viewer.addSupportLink(link)){status('Эта связь уже существует или достигнут предел в 2000 связей.');return;}
    prepare('preview');
  };
  get('removeSupportLink').onclick=()=>{close();viewer.removeSupportLink(index.selectedIndex);};
  mirror.onclick=()=>{
    close();
    const mode=get('mode').value;
    const generatedPoints=mode==='auto'
      ?viewer.regionContactBase(mode).slice(viewer.points.length):[];
    const value=Number(axis.value),plane=planes[value-2];
    if(plane)edit('mirror_supports',{plane,generatedPoints});
    else edit('mirror_supports',{axis:value,generatedPoints});
  };
  view.addEventListener('keydown',e=>{
    if(e.key==='Enter' && mode && !locked){
      const rect=view.getBoundingClientRect();
      pick(rect.width/2,rect.height/2);e.preventDefault();
    }
  });
  window.addEventListener('keydown',e=>{
    if(e.key==='Escape' && mode && !e.defaultPrevented){cancel.onclick();e.preventDefault();}
  });
  function sync(disabled){
    locked=disabled;
    const supportMode=get('mode').value;
    const canLink= supportMode==='manual' && get('supportStyle').value==='pillar' &&
      viewer.supportStems.some(Boolean) && !viewer.draining && !get('sideSupports').hidden;
    if(mode && (locked || !canLink)){close();return;}
    for(const [kind,button] of [['branch',branch],['brace',brace]]){
      button.disabled=locked || !canLink;
      button.setAttribute('aria-pressed',String(mode===kind));
    }
    get('supportLinkSteps').hidden=!mode;
    get('supportLinkInstruction').hidden=canLink;
    panel.hidden=!viewer.token;
    if(mode)describe();
    const links=viewer.supportLinks;
    get('supportLinkList').hidden=!links.length;
    if(list!==links){
      const prior=index.selectedIndex;
      index.replaceChildren(...links.map((link,i)=>new Option((link.kind==='branch'?'Ветвь ':'Связь ')+(i+1),String(i))));
      index.selectedIndex=links.length?Math.max(0,Math.min(prior,links.length-1)):-1;
      list=links;
    }
    get('removeSupportLink').disabled=locked || !links.length;
    const autoPending=supportMode==='auto' && !viewer.knownAutoContacts;
    if(picked()!==planePart || viewer.token!==planeToken)clearPlanes();
    scan.disabled=axis.disabled=locked || !viewer.token || selectedParts.size!==1;
    mirror.disabled=axis.disabled || autoPending || !viewer.regionContactBase(supportMode).length;
    get('mirrorSupportInstruction').textContent=autoPending
      ?'Рассчитайте автоопоры перед отражением.'
      :scanned?(planes.length?'Выберите найденную плоскость.':'Плоскости симметрии не найдены.')
        :'Выберите одну модель для поиска.';
  }
  return {close,pick,sync,receivePlanes,drawPlane,get picking(){return !!mode;}};
})();

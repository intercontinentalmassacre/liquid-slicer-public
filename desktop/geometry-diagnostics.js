window.geometryDiagnostics=(()=>{
  const inspectFaces=get('inspectFaces'), facePanel=get('faceRepair'), issues=get('faceIssue');
  const inspectShells=get('inspectShells'), shellPanel=get('shellRepair'), shellList=get('shellIssue');
  const shellStatus=get('shellStatus'), focusShell=get('focusShell'), removeShell=get('removeShell');
  const detectErrors=get('detectMeshErrors'), errorGrouping=get('meshErrorGrouping');
  const errorReport=get('meshErrorReport'), errorStatus=get('meshErrorStatus');
  const faceMode=get('facePickMode'), brushRadius=get('faceBrushRadius');
  const cavityPanel=get('cavityDiagnostics'), cavityList=get('cavityIssue');
  const cavityStatus=get('cavityStatus');
  const check=get('inspectCavities');
  const wallThreshold=get('wallThreshold'),wallPanel=get('thinWallDiagnostics'),wallCheck=get('inspectThinWalls');
  const wallStatus=get('thinWallStatus'),wallFocus=get('focusThinWalls');
  const coveragePanel=get('supportCoverage'),coverageRadius=get('coverageRadius');
  const coverageStatus=get('coverageStatus'),coveragePreview=get('coveragePreview');
  let wallIssues=[], wallRequest=0, coverCache, coveragePatches=[];
  const visibleParts=()=>parts.filter(part=>!part.hidden);
  const format=new Intl.NumberFormat('ru',{maximumFractionDigits:3});
  let meshErrorRequest=0, meshErrorContext=null, meshErrors=[];

  function showMeshErrorStatus(text){
    errorStatus.hidden=!text;
    errorStatus.textContent=text;
  }
  function clearMeshErrors(){
    ++meshErrorRequest;
    meshErrorContext=null;
    meshErrors=[];
    errorGrouping.disabled=errorReport.hidden=true;
    errorReport.replaceChildren();
    showMeshErrorStatus('');
  }
  function renderMeshErrors(){
    const groups=new Map();
    function add(group,text){
      if(!groups.has(group))groups.set(group,[]);
      const item=document.createElement('li');
      item.textContent=text;
      groups.get(group).push(item);
    }
    for(const row of meshErrors){
      if(errorGrouping.value==='type'){
        for(const [label,count] of [...row.defects,...row.details])add(label,row.name+' ('+count+')');
        if(row.error)add('Ошибка проверки',row.name+' — '+row.error);
        else if(!row.defects.length)add('Дефекты не обнаружены в проверенной геометрии',row.name);
      }else{
        const group={title:row.name};
        for(const [label,count] of [...row.defects,...row.details])add(group,label+' ('+count+')');
        if(row.error)add(group,row.error);
        else if(!row.defects.length)add(group,'Дефекты не обнаружены в проверенной геометрии.');
      }
    }
    const sections=[];
    for(const [group,items] of groups){
      const section=document.createElement('section');
      const title=document.createElement('h4');
      const list=document.createElement('ul');
      title.textContent=group.title??group;
      list.replaceChildren(...items);
      section.replaceChildren(title,list);
      sections.push(section);
    }
    errorReport.replaceChildren(...sections);
    errorGrouping.disabled=errorReport.hidden=!sections.length;
  }
  errorGrouping.onchange=renderMeshErrors;
  detectErrors.onclick=()=>{
    if(detectErrors.disabled)return;
    clearMeshErrors();
    meshErrorContext={parts,token:viewer.token,ids:[...selectedParts]};
    showMeshErrorStatus('Проверка сетки…');
    layoutPending=true;
    controls();
    post({cmd:'detect_mesh_errors',token:meshErrorContext.token,selection:meshErrorContext.ids,meshErrorRequest});
  };
  function syncMeshErrors(locked){
    const context=meshErrorContext;
    if(context && (context.parts!==parts || context.token!==viewer.token ||
      context.ids.length!==selectedParts.size || context.ids.some(id=>!selectedParts.has(id))))clearMeshErrors();
    detectErrors.disabled=locked||!viewer.token||!selectedParts.size;
  }

  function clearWalls(){
    ++wallRequest;wallIssues=[];wallStatus.hidden=wallFocus.hidden=true;
    viewer.refreshView();
  }
  function wallResult(m){
    wallIssues=(m.wallIssues??[]).sort((a,b)=>a[1]-b[1]);
    wallFocus.hidden=!wallIssues.length;
    const messages=[];
    if(m.geometryError)messages.push(m.geometryError);
    else if(wallIssues.length)messages.push('Граней тоньше порога: '+wallIssues.length+'. Минимум по замерам — '+format.format(wallIssues[0][1])+' мм.');
    else if(visibleParts().length>(m.uncheckedWalls?.length??0))messages.push('В проверенных точках стенки тоньше порога не обнаружены.');
    if(m.uncheckedWalls?.length)messages.push('Нужна замкнутая сетка: '+m.uncheckedWalls.join(', ')+'.');
    wallStatus.textContent=messages.join(' ');
    if(wallIssues.length)window.focusPrepareField?.(wallFocus);
    viewer.refreshView();
  }
  wallThreshold.oninput=clearWalls;
  wallCheck.onclick=()=>{
    if(!wallThreshold.reportValidity())return;
    clearWalls();wallStatus.hidden=false;wallStatus.textContent='Измерение толщины…';
    edit('inspect_thin_walls',{token:viewer.token,wallRequest,wallThreshold:wallThreshold.valueAsNumber,
      visibleParts:visibleParts().map(part=>part.id)});
  };
  wallFocus.onclick=()=>{if(wallIssues.length)viewer.focusDiagnosticFaces([wallIssues[0][0]]);};
  wallPanel.ontoggle=()=>viewer.refreshView();

  function updateCoverage(locked){
    const show=coveragePanel.open && viewer.token && !showingLayers;
    coverageRadius.disabled=locked || !viewer.token;
    coveragePreview.disabled=locked || get('preview').disabled;
    if(!show){
      if(coveragePatches.length){coveragePatches=[];viewer.refreshView();}
      coverCache=null;
      return;
    }
    const mode=get('mode').value, radius=coverageRadius.valueAsNumber, current=viewer.token;
    const known=mode!=='auto' || viewer.knownAutoContacts;
    const contacts=viewer.coverageContacts(mode);
    const models=visibleParts().filter(part=>part.printEnabled!==false),ids=models.map(p=>p.id).join(',');
    const elevation=mode==='none'?0:(get('elevation').valueAsNumber||0);
    const raft=mode==='none'||get('raftStyle').value==='none'?0:(get('raftThickness').valueAsNumber||0);
    const floor=Math.min(...parts.filter(p=>p.printEnabled!==false).map(p=>viewer.modelBottom(p)))-elevation+raft;
    const pendingManual=mode==='manual' && !viewer.knownManualContacts;
    const plateOnly=get('buildPlateOnly').value==='1', straight=get('supportStyle').value==='pillar';
    const settings=[current,mode,radius,floor,plateOnly,straight,known,pendingManual,ids].join('|');
    if(coverCache?.settings===settings && contacts.length===coverCache.contacts.length &&
       contacts.every((mark,i)=>mark===coverCache.contacts[i]))return;
    coverCache={settings,contacts:contacts.slice()};
    coveragePatches=[];
    coveragePreview.hidden=known;
    if(!coverageRadius.validity.valid)coverageStatus.textContent='Укажите радиус от 0,5 до 20 мм.';
    else if(!known)coverageStatus.textContent='Рассчитайте автоопоры, чтобы проверить расставленные контакты.';
    else if(!models.length)coverageStatus.textContent='Покажите модель на столе.';
    else{
      const geometry=viewer.supportRegionGeometry();
      const results=models.map(part=>geometry.coverage(part,contacts,radius,floor,
        plateOnly,pendingManual && straight));
      coveragePatches=results.flatMap(result=>result.patches);
      const notes=[coveragePatches.length ? 'Красным отмечены нависания без близкого контакта.' :
        'Нависания без близкого контакта не обнаружены.'];
      if(pendingManual && !straight)notes.push('До предварительного расчёта дерева используются ручные метки.');
      if(results.some(result=>result.limited))notes.push('Карта неполная. Увеличьте радиус.');
      coverageStatus.textContent=notes.join(' ');
    }
    viewer.refreshView();
  }
  coveragePanel.ontoggle=()=>{
    if(coveragePanel.open && viewer.token){
      viewer.view(true);
      window.focusPrepareField?.(coverageRadius);
    }
    updateCoverage(false);
  };
  coverageRadius.oninput=()=>updateCoverage(false);
  coveragePreview.onclick=()=>get('preview').click();
  let activePart=null, faceIssues=[], selected=new Set(), faceRequest=0, cavities=[];
  let shellState=null, shellRequest=0;
  let faceLocked=false, brushUsed=false, selectionRevision=0;
  let collisions=[], collisionIndex=0;

  function clearShells(){
    if(!shellState)return;
    shellState=null;
    shellPanel.hidden=true;
    inspectShells.setAttribute('aria-pressed','false');
    viewer.refreshView();
  }
  function syncShellControls(){
    const part=parts.find(p=>selectedParts.has(p.id) && !p.hidden);
    const available=!!viewer.token && selectedParts.size===1 && !!part;
    if(shellState && (!available || part.id!==shellState.part || window.plateLocked ||
      viewer.token!==shellState.token))clearShells();
    inspectShells.disabled=faceLocked||!available;
    const row=shellList.value!=='' && shellState?.rows?.[Number(shellList.value)];
    shellList.disabled=faceLocked||!shellState?.rows?.length;
    focusShell.disabled=faceLocked||!shellState?.faces;
    removeShell.disabled=focusShell.disabled||!row||row.count>=part.end-part.first;
  }
  inspectShells.onclick=()=>{
    if(shellState){clearShells();return;}
    clearFaces();
    tableTools.orbit();viewer.setSection(null);viewer.discardSupports();
    shellState={part:[...selectedParts][0],token:viewer.token,request:++shellRequest};
    shellPanel.hidden=false;
    shellList.hidden=true;
    shellList.replaceChildren();
    shellStatus.textContent='Поиск оболочек…';
    inspectShells.setAttribute('aria-pressed','true');
    edit('inspect_shells',{token:shellState.token,shellRequest:shellState.request});
  };
  shellList.onchange=()=>{
    if(!shellState)return;
    shellState.faces=null;
    syncShellControls();
    viewer.refreshView();
    if(!shellState)return;
    if(shellList.value===''){
      shellStatus.textContent='Выберите оболочку из списка.';
      return;
    }
    shellStatus.textContent='Подсветка оболочки…';
    edit('show_shell',{token:shellState.token,shellRequest:shellState.request,shell:Number(shellList.value)});
  };
  focusShell.onclick=()=>viewer.focusDiagnosticFaces(shellState.faces,true);
  removeShell.onclick=()=>edit('edit_faces',{
    token:shellState.token,shellRequest:shellState.request,shell:Number(shellList.value)
  });
  get('closeShellRepair').onclick=clearShells;
  function shellResult(m){
    if(!shellState || m.shellRequest!==shellState.request || m.shellScene!==shellState.token ||
      m.shellScene!==viewer.token || m.shellPart!==shellState.part)return;
    if(m.shellError){
      shellStatus.textContent=m.shellError;
    }else if(m.shellRows){
      shellState.rows=m.shellRows;
      shellList.hidden=!m.shellRows.length;
      shellList.add(new Option('Выберите оболочку',''));
      m.shellRows.forEach(({count,size},i)=>{
        const dimensions=size.map(n=>format.format(n)).join(' × ');
        const faces=count.toLocaleString('ru');
        shellList.add(new Option(`№ ${i+1} · граней: ${faces} · ${dimensions} мм`,String(i)));
      });
      shellStatus.textContent=m.shellRows.length?'Оболочек: '+m.shellRows.length+'.':'Оболочки не обнаружены.';
      if(m.shellRows.length)window.focusPrepareField?.(shellList);
    }else if(shellList.value!=='' && m.shell===Number(shellList.value) && m.shellFaces){
      const binary=atob(m.shellFaces), buffer=new ArrayBuffer(binary.length);
      const bytes=new Uint8Array(buffer);
      for(let i=0;i<bytes.length;i++)bytes[i]=binary.charCodeAt(i);
      shellState.faces=new Uint32Array(buffer);
      shellStatus.textContent=shellState.rows.length===1
        ? 'Эта оболочка составляет всю модель.'
        : 'Оболочка подсвечена сквозь модель.';
      viewer.refreshView();
    }
    syncShellControls();
  }

  const startTriangle=get('startRepairTriangle'), applyTriangle=get('applyRepairTriangle');
  const triangleControls=get('repairTriangleControls'), triangleStatus=get('repairTriangleStatus');
  const repairViewport=get('view');
  let triangleDraft=null, triangleRequest=0;
  const firstEdgeHint='Щёлкните первое оранжевое ребро вдали от вершины.';

  function cancelTriangle(){
    if(!triangleDraft)return;
    triangleDraft=null;
    triangleControls.hidden=true;
    startTriangle.setAttribute('aria-pressed','false');
    syncFaceControls();viewer.refreshView();
  }
  startTriangle.onclick=()=>{
    if(triangleDraft){cancelTriangle();return;}
    const part=parts.find(p=>p.id===activePart&&!p.hidden);
    if(faceLocked || !part || !viewer.token)return;
    tableTools.orbit();viewer.setSection(null);
    const corners=viewer.repairBoundaryCorners(part);
    triangleDraft={part,token:viewer.token,corners,chosen:[],vertices:null};
    startTriangle.setAttribute('aria-pressed','true');
    triangleControls.hidden=false;
    triangleStatus.textContent=corners.length?firstEdgeHint:'У этой модели нет открытых рёбер.';
    syncFaceControls();viewer.refreshView();
  };
  get('cancelRepairTriangle').onclick=cancelTriangle;

  function requestTriangle(cmd){
    const draft=triangleDraft;
    draft.request=++triangleRequest;
    edit(cmd,{token:draft.token,triangleRequest:draft.request,
      edges:draft.chosen.map(corner=>viewer.repairBoundaryEdge(draft.part,corner))});
  }
  function pickTriangleEdge(corner){
    const draft=triangleDraft;
    if(faceLocked || !draft?.corners.length)return;
    if(corner===null){
      triangleStatus.textContent='Щёлкните видимое оранжевое ребро вдали от вершины.';
      return;
    }
    const [first,second]=draft.chosen;
    if(corner===first)draft.chosen=[];
    else if(corner===second)draft.chosen=[first];
    else if(first===undefined)draft.chosen=[corner];
    else{
      const side=viewer.repairBoundaryEdge(draft.part,first);
      if(!viewer.repairBoundaryEdge(draft.part,corner).some(vertex=>side.includes(vertex))){
        triangleStatus.textContent='Выберите второе ребро с общей вершиной.';
        return;
      }
      draft.chosen=[first,corner];
    }
    draft.vertices=null;
    triangleStatus.textContent=draft.chosen.length===0?firstEdgeHint:
      draft.chosen.length===1?'Щёлкните соседнее открытое ребро.':'Проверка треугольника…';
    syncFaceControls();viewer.refreshView();
    if(draft.chosen.length===2)requestTriangle('preview_repair_triangle');
  }
  applyTriangle.onclick=()=>{
    if(applyTriangle.disabled || !triangleDraft?.vertices)return;
    triangleStatus.textContent='Добавление треугольника…';
    requestTriangle('add_repair_triangle');
  };
  function triangleResult(message){
    const draft=triangleDraft;
    if(!draft || message.triangleRequest!==draft.request || message.triangleScene!==viewer.token)return;
    draft.vertices=message.triangleVertices??null;
    if(!draft.vertices)draft.chosen=draft.chosen.slice(0,1);
    triangleStatus.textContent=message.triangleError || 'Проверьте подсвеченный треугольник и примените его.';
    syncFaceControls();viewer.refreshView();
  }

  function clearFaces(){
    activePart=null;
    cancelTriangle();
    clearShells();
    faceIssues=[];selected.clear();facePanel.hidden=true;
    faceMode.value='click';brushUsed=false;updateBrush();
    inspectFaces.setAttribute('aria-pressed','false');
  }
  function updateBrush(){
    const brush=faceMode.value==='add'||faceMode.value==='erase';
    get('faceBrushSize').hidden=get('faceBrushHint').hidden=!brush;
    for(const [shape,id] of [['box','faceBoxHint'],['line','faceLineHint'],
      ['polygon','facePolygonHint'],['lasso','faceLassoHint']])
      get(id).hidden=!faceMode.value.startsWith(shape+'-');
    viewer.refreshView();
  }
  faceMode.onchange=()=>{
    if(faceMode.value!=='click' && faceMode.value!=='triangle'){brushUsed=true;tableTools.orbit();}
    updateBrush();
  };
  brushRadius.oninput=()=>viewer.refreshView();
  function clearCavities(){
    cavities=[];cavityPanel.hidden=true;viewer.refreshView();
  }
  function cavitySettings(){
    const fields=['hollow','hollowQuality','drainDiameter','drainDepth','cavityClose'].map(get);
    if(!fields.every(field=>field.id==='drainDepth' && drainDepthIgnored() || field.reportValidity()))
      throw Error('Проверьте параметры полости и дренажа.');
    const [hollow,hollowQuality,drainDiameter]=fields.map(field=>field.valueAsNumber);
    return {resin:{hollow,hollowQuality,cavityClose:get('cavityClose').valueAsNumber},drains:viewer.drains,drainDiameter,
      drainDepth:drainDepthValue(),drainGeometry:drainGeometry(),autoDrain:get('autoDrain').checked};
  }
  function syncFaceControls(){
    if(triangleDraft && (!activePart || triangleDraft.token!==viewer.token || tableTools.name!=='orbit')){
      cancelTriangle();
      return;
    }
    startTriangle.disabled=faceLocked||!activePart||!viewer.token;
    applyTriangle.disabled=faceLocked||!triangleDraft?.vertices;
    repairViewport.classList.toggle('picking-repair-triangle',!!triangleDraft && !faceLocked);
    for(const id of ['removeFaces','flipFaces','pickCenterFace','selectIssueFaces','focusFaceIssue','facePickMode','faceBrushRadius'])
      get(id).disabled=faceLocked||!activePart||!!triangleDraft||(
        id==='removeFaces'||id==='flipFaces'? !selected.size :
        id==='selectIssueFaces'||id==='focusFaceIssue'? !faceIssues.length : false);
    if(activePart && (window.plateLocked||selectedParts.size!==1||!selectedParts.has(activePart)||
      !parts.some(p=>p.id===activePart&&!p.hidden)))clearFaces();
  }
  function sync(locked){
    syncMeshErrors(locked);
    faceLocked=locked||window.plateLocked;
    wallCheck.disabled=locked||!viewer.token||!visibleParts().length;
    wallFocus.disabled=locked;
    updateCoverage(locked);
    inspectFaces.disabled=faceLocked||!viewer.token||selectedParts.size!==1||parts.some(p=>p.hidden && selectedParts.has(p.id));
    check.disabled=locked||!viewer.token;
    get('drainCavity').disabled=locked||window.plateLocked;
    syncFaceControls();
    syncShellControls();
  }
  function updateFaceCount(){
    ++selectionRevision;
    get('faceSelectionCount').textContent='Выбрано граней: '+selected.size;
    syncFaceControls();viewer.refreshView();
  }
  function useSelectionMask(){
    return brushUsed || selected.size>1200 || (faceMode.value==='click' && selected.size>1);
  }
  function pickFace(index){
    const part=parts.find(p=>p.id===activePart);
    if(faceLocked || triangleDraft || !part || part.hidden || !Number.isInteger(index) || index<part.first || index>=part.end)return;
    const faces=faceMode.value==='click' ? viewer.surfaceFaces(index,part) : [index];
    const remove=selected.has(index);
    for(const face of faces){
      if(!Number.isInteger(face) || face<part.first || face>=part.end)continue;
      if(remove)selected.delete(face);else selected.add(face);
    }
    updateFaceCount();
  }
  function brushFaces(indices, mode){
    const part=activePart && parts.find(p=>p.id===activePart&&!p.hidden);
    if(faceLocked || !part || faceMode.value!==mode)return;
    let changed=false;
    for(const index of indices){
      if(index<part.first || index>=part.end)continue;
      if(mode.endsWith('erase'))changed=selected.delete(index)||changed;
      else if(!selected.has(index)){selected.add(index);changed=true;}
    }
    if(changed){
      brushUsed=true;
      updateFaceCount();
    }
  }
  function faceResult(results){
    faceIssues=results;
    issues.replaceChildren(...results.map(issue=>new Option(issue.name+' ('+issue.faces.length+')')));
    issues.hidden=!results.length;
    get('focusFaceIssue').hidden=get('selectIssueFaces').hidden=!results.length;
    get('faceRepairStatus').textContent=results.length?
      'Просмотрите кандидатов или выберите грани на модели.':
      'Кандидатов нет. Вы можете выбрать грани на модели.';
    updateFaceCount();
  }
  inspectFaces.onclick=()=>{
    if(activePart){clearFaces();return;}
    clearShells();
    activePart=[...selectedParts][0];facePanel.hidden=false;
    inspectFaces.setAttribute('aria-pressed','true');
    tableTools.orbit();viewer.setSection(null);viewer.discardSupports();
    faceResult([]);
    get('faceRepairStatus').textContent='Поиск кандидатов…';
    edit('inspect_faces',{token:viewer.token,geometryRequest:++faceRequest});
  };
  get('closeFaceRepair').onclick=clearFaces;
  get('view').addEventListener('keydown',e=>{
    if(e.key==='Escape' && (activePart||shellState)){
      if(triangleDraft)cancelTriangle();else clearFaces();
      e.preventDefault();
    }
  });
  get('pickCenterFace').onclick=()=>pickFace(viewer.centerSupportFace());
  get('focusFaceIssue').onclick=()=>viewer.focusDiagnosticFaces(faceIssues[issues.selectedIndex].faces);
  get('selectIssueFaces').onclick=()=>{
    selected=new Set(faceIssues[issues.selectedIndex].faces);updateFaceCount();
  };
  issues.onchange=()=>viewer.refreshView();
  for(const [id,operation] of [['removeFaces','delete'],['flipFaces','flip']])
    get(id).onclick=()=>edit('edit_faces',{token:viewer.token,faces:[...selected],operation});

  function showCavities(m){
    cavities=m.cavities||[];
    cavityPanel.hidden=false;
    cavityList.hidden=get('focusCavity').hidden=get('drainCavity').hidden=!cavities.length;
    cavityList.replaceChildren(...cavities.map((c,i)=>new Option(
      (i+1)+'. '+c.name+' · '+new Intl.NumberFormat('ru',{maximumFractionDigits:2}).format(c.volume)+' мм³')));
    const messages=[];
    if(m.geometryError)messages.push(m.geometryError);
    if(cavities.length)messages.push('Замкнутых полостей: '+cavities.length+'. Добавьте дренаж и повторите проверку.');
    if(m.uncheckedCavities?.length)messages.push('Не удалось проверить сетку: '+m.uncheckedCavities.join(', ')+'.');
    if(!messages.length)messages.push('Замкнутые полости не обнаружены.');
    cavityStatus.textContent=messages.join(' ');
    sync(false);viewer.refreshView();
    if(cavities.length)window.focusPrepareField?.(cavityList);
  }
  check.onclick=()=>{
    try{
      const params=cavitySettings();
      cavityPanel.hidden=false;
      cavityStatus.textContent='Проверка полостей…';
      edit('inspect_cavities',{...params,token:viewer.token});
    }catch(error){status(error.message);}
  };
  function focusCavity(){
    const region=cavities[cavityList.selectedIndex];
    if(region)viewer.focusSupportRegion(region);
  }
  cavityList.onchange=()=>{focusCavity();viewer.refreshView();};
  get('focusCavity').onclick=focusCavity;
  get('drainCavity').onclick=()=>{
    focusCavity();
    if(!viewer.draining)get('drainMode').click();
  };
  const focusCollision=get('focusCollision');
  focusCollision.onclick=()=>{
    viewer.focusSupportRegion(collisions[collisionIndex]);
    collisionIndex=(collisionIndex+1)%collisions.length;
  };
  host.onMessage(m=>{
    if(m.parts && meshErrorContext)clearMeshErrors();
    if(m.meshErrorRequest!==undefined){
      if(m.meshErrorRequest===meshErrorRequest && m.meshErrorScene===viewer.token && meshErrorContext){
        meshErrors=m.meshErrors??[];
        renderMeshErrors();
        showMeshErrorStatus(m.meshError??('Проверено моделей: '+meshErrors.length+'.'));
      }
      return;
    }
    if(m.parts){clearFaces();clearCavities();clearWalls();collisions=[];}
    if(m.triangleRequest!==undefined){triangleResult(m);return;}
    if(m.shellRequest!==undefined){shellResult(m);return;}
    if(m.collisions){
      collisions=m.collisions;collisionIndex=0;
      focusCollision.hidden=!collisions.length;
      focusCollision.textContent=collisions.length>1?'Следующее пересечение':'К пересечению';
      if(collisions.length && m.text){
        get('layoutWarning').textContent=m.text;get('layoutWarning').hidden=false;
      }
      viewer.refreshView();
    }
    if(m.geometryScene && m.geometryScene!==viewer.token)return;
    if(m.wallRequest!=null){
      if(m.wallRequest===wallRequest)wallResult(m);
      return;
    }
    if(m.geometryRequest && m.geometryRequest===faceRequest && activePart){
      faceResult(m.faceIssues||[]);
      if(m.faceIssues?.length)window.focusPrepareField?.(issues);
    }
    if(m.cavities || m.uncheckedCavities)showCavities(m);
    else if(m.geometryError){
      if(activePart)get('faceRepairStatus').textContent=m.geometryError;
      else showCavities(m);
    }
  });
  return {
    sync, clearCavities, clearFaces, pickFace, brushFaces,
    get browsingShells(){return !!shellState;},
    cancelTriangle, pickTriangleEdge,
    get triangleDraft(){return triangleDraft?.token===viewer.token ? triangleDraft : null;},
    get trianglePicking(){return tableTools.name==='orbit' && !faceLocked ? this.triangleDraft : null;},
    get shellFaces(){return shellState && shellState.token===viewer.token?shellState.faces:null;},
    get picking(){return !!activePart && !faceLocked;},
    get brush(){
      if(!activePart || faceLocked || triangleDraft || faceMode.value==='click' || faceMode.value==='triangle')return null;
      const part=parts.find(p=>p.id===activePart&&!p.hidden);
      return part ? {part,mode:faceMode.value,radius:brushRadius.valueAsNumber} : null;
    },
    get brushSelection(){
      const part=activePart && !triangleDraft && useSelectionMask() && selected.size && parts.find(p=>p.id===activePart&&!p.hidden);
      return part ? {part,faces:selected,revision:selectionRevision} : null;
    },
    get groups(){
      const groups=[];
      if(wallPanel.open && !get('sideObjects').hidden && wallIssues.length)groups.push({faces:wallIssues.map(issue=>issue[0]),color:'#ff9862',fill:.48});
      if(!get('sideSupports').hidden && coveragePatches.length)groups.push({patches:coveragePatches,color:'#ff645e',fill:.5});
      const cavity=cavities[cavityList.selectedIndex];
      if(collisions.length)groups.push({regions:collisions,color:'#ff795f'});
      if(cavity)groups.push({regions:[cavity],color:'#fbc96b'});
      if(activePart && !triangleDraft){
        const faces=faceIssues[issues.selectedIndex]?.faces;
        if(faces?.length)groups.push({faces,color:'#e99a50',fill:.13});
        if(selected.size && !useSelectionMask())groups.push({faces:selected,color:'#bd83ff',fill:.36});
      }
      return groups;
    }
  };
})();

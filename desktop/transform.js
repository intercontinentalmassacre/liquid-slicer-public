// The backend uses Rz * Ry * Rx and places the oriented bounding box on the bed.
function rotationBasis(angles){
  const [x,y,z]=angles.map(a=>a*Math.PI/180);
  const cx=Math.cos(x), sx=Math.sin(x), cy=Math.cos(y), sy=Math.sin(y), cz=Math.cos(z), sz=Math.sin(z);
  return [[cz*cy,cz*sy*sx-sz*cx,cz*sy*cx+sz*sx],
          [sz*cy,sz*sy*sx+cz*cx,sz*sy*cx-cz*sx],
          [-sy,cy*sx,cy*cx]];
}
function scaleVector(scale){
  return Array.isArray(scale) ? scale : [scale,scale,scale];
}
function poseVertices(vertices, original, center, part, pose){
  const move=pose.xy.map((v,i)=>v-part.xy[i]);
  const scales=scaleVector(pose.scale), previous=scaleVector(part.scale);
  const ratios=scales.map((value,i)=>value/previous[i]);
  if(pose.angles.every((v,i)=>v===part.angles[i]) && ratios.every(v=>v===1)){
    for(let i=0;i<vertices.length;i+=3){
      vertices[i]=original[i]+move[0]; vertices[i+1]=original[i+1]+move[1];
      vertices[i+2]=original[i+2];
    }
    return part.size[2];
  }
  const old=rotationBasis(part.angles), next=rotationBasis(pose.angles);
  const matrix=next.map(row=>old.map(col=>row.reduce((sum,n,i)=>sum+n*ratios[i]*col[i],0)));
  const low=[Infinity,Infinity,Infinity], high=[-Infinity,-Infinity,-Infinity];
  for(let i=0;i<original.length;i+=3){
    const x=original[i]-center[0], y=original[i+1]-center[1], z=original[i+2]-center[2];
    for(let k=0;k<3;k++){
      const row=matrix[k], value=row[0]*x+row[1]*y+row[2]*z;
      vertices[i+k]=value;
      low[k]=Math.min(low[k],value); high[k]=Math.max(high[k],value);
    }
  }
  const dx=center[0]+move[0]-(low[0]+high[0])/2;
  const dy=center[1]+move[1]-(low[1]+high[1])/2;
  const dz=center[2]-part.size[2]/2-low[2];
  for(let i=0;i<vertices.length;i+=3){
    vertices[i]+=dx; vertices[i+1]+=dy; vertices[i+2]+=dz;
  }
  return high[2]-low[2];
}

function createTableTools(scene){
  const canvas=get('view'), stage=canvas.parentElement, overlay=get('gizmo');
  const move=get('moveHandles'), turn=get('rotateHandle'), scale=get('scaleHandle');
  const toolbar=get('modelTools'),panel=get('orientation');
  const buttons=Array.from(toolbar.querySelectorAll('button'));
  const panels=Array.from(panel.querySelectorAll('[data-fields]'));
  const cut=planeCutTool(scene);
  const rings=rotationGizmo(turn);
  const placements=placementFaces(scene,applyFace);
  const alignButton=get('alignFaces'), alignStep=get('alignFaceStep');
  const scaleGroups=Array.from(scale.children);
  let tool='orbit', gesture=null, frame=0, lastAxis=2;
  let textureSpot=null, alignment=null;

  function updateTexture(reset=false){
    const local=get('textureMask').value==='spot';
    if(reset||textureSpot&&!selectedParts.has(textureSpot.part)){textureSpot=null;scene.textureSpot(null);}
    get('textureRadiusField').hidden=!local;
    get('textureHint').hidden=!local;
    const hint=textureSpot?'Центр участка указан.':'Укажите центр участка на модели.';
    if(get('textureHint').textContent!==hint)get('textureHint').textContent=hint;
    get('bakeTexture').disabled=selectedParts.size!==1 || (local&&!textureSpot);
    const text=get('texturePattern').value==='png'?'Выбрать PNG и запечь…':'Запечь рельеф';
    if(get('bakeTexture').textContent!==text)get('bakeTexture').textContent=text;
  }

  function choose(name){
    window.modelingEdge?.cancel?.();
    window.holeEdgePicker?.cancel();
    window.supportRegionTools?.reset();
    window.supportConnectionTools?.close();
    window.solidTools?.cancelPick();
    cancel();
    placements.clear();
    tool=name;cut.hide();
    if(name!=='align')alignment=null;
    if(name!=='points' && viewer.editingContacts){viewer.endContactEdit();controls();}
    get('applyTransform').hidden=['cut','measure','texture','align'].includes(name);
    if(name==='texture'||textureSpot)updateTexture(true);
    if(name!=='measure')scene.resetMeasurement?.();
    for(const fields of panels)fields.hidden=fields.dataset.fields!==tool;
    for(const button of buttons)button.setAttribute('aria-pressed',String(button.dataset.tool===name));
    setRingHover(null);
    const tips={
      orbit:'Тяните стол или модель левой кнопкой, чтобы осмотреть со всех сторон.',
      move:'Тяните деталь для перемещения, свободное место — для обзора.',
      rotate:'Тяните кольцо X, Y или Z вокруг детали.',
      scale:'Тяните цветной квадрат вдоль оси модели. Белый ромб меняет все размеры пропорционально.',
      place:'Выберите внешнюю площадку детали.',
      align:'Выберите грань модели.',
      cut:'Тяните кольцо X, Y или Z для поворота плоскости, пунктирный край — для смещения.',
      points:'Клик ставит точку опоры, правый клик снимает.',
      measure:'Выберите точки или грани на поверхности модели.',
      texture:'Задайте повторяющийся рельеф для модели или участка.'
    };
    get('hint').textContent=(name==='points' && viewer.editingContacts?'Выберите контакт опоры.':tips[name])+(name==='points'?'':' Shift + протяжка — рамка.')+' Правая кнопка — вращение вида. Зажатое колёсико — сдвиг вида, прокрутка — масштаб.';
    scene.redraw();
  }
  buttons.forEach(button=>button.onclick=e=>{
    if(viewer.draining){viewer.mode(get('mode').value);controls();}
    choose(button.dataset.tool);
    if(e.detail===0 && button.hasAttribute('aria-controls'))requestAnimationFrame(()=>{
      if(!panel.hidden)panel.querySelector('[data-fields]:not([hidden]) :is(input,select):not(:disabled)')?.focus();
    });
  });
  function setRingHover(axis){
    if(rings.highlighted===axis)return;
    rings.highlight(axis);
    canvas.classList.toggle('ring-hover',axis!==null);
  }
  function axes(center){
    const origin=scene.project(center);
    return [0,1].map(axis=>{
      const point=center.slice();
      point[axis]++;
      const p=scene.project(point);
      return [p[0]-origin[0],p[1]-origin[1]];
    });
  }
  function chosen(){return parts.filter(p=>selectedParts.has(p.id));}
  function alignable(){
    return !!selectedPartId && parts.some(p=>p.id===selectedPartId && !p.hidden) &&
      parts.some(p=>p.id!==selectedPartId && !p.hidden) && !window.plateLocked;
  }
  alignButton.onclick=()=>{
    if(!alignable() || active || transfer || layoutPending || fieldEdits || showingLayers)return;
    alignment={id:selectedPartId,token:viewer.token};
    alignStep.textContent='Выберите грань выделенной модели.';
    choose('align');
    canvas.focus({preventScroll:true});
  };
  function alignFace(part,face){
    if(alignment.face===undefined){
      alignment.face=face;
      alignStep.textContent='Выберите грань на другой модели.';
      return;
    }
    const request={token:alignment.token,sourceFace:alignment.face,reference:part.id,referenceFace:face};
    choose('orbit');
    scene.preserveCamera();
    edit('align_faces',request);
  }
  function updatePanel(){
    const button=buttons.find(b=>b.dataset.tool===tool && b.hasAttribute('aria-controls'));
    alignButton.disabled=!alignable() || fieldEdits;
    const open=!!((button || alignment) && viewer.token && (tool==='measure' || selectedParts.size) &&
      (!gesture || gesture.cut || alignment) && !viewer.draining &&
      !active && !transfer && !layoutPending && !showingLayers);
    panel.hidden=!open;
    for(const b of buttons)if(b.hasAttribute('aria-controls'))b.setAttribute('aria-expanded',String(open && b===button));
  }
  new ResizeObserver(scene.redraw).observe(toolbar);
  function draw(native=false){
    const shapes=[];
    if(alignment && (!alignable() || alignment.id!==selectedPartId || alignment.token!==viewer.token))choose('orbit');
    updatePanel();
    if(tool==='place' && !selectedPartId && !gesture)choose('orbit');
    const part=gesture?.part || selectionFrame(chosen());
    if(tool==='texture')updateTexture();
    const show=viewer.token && part && (!gesture?.box) && (tool!=='place'||selectedPartId) && !viewer.draining && !['points','orbit','measure','texture','align'].includes(tool) && !showingLayers && !layoutPending && !transfer;
    overlay.style.display=show?'':'none';
    if(!show){
      get('faceHint').hidden=true;
      return shapes;
    }
    const center=(gesture?.ring || gesture?.grips ? gesture.center : gesture?.displayCenter) || scene.partCenter(part);
    const [x,y]=scene.project(center);
    for(const [name,group] of [['move',move],['rotate',turn],['scale',scale]]){
      group.style.display=tool===name?'':'none';
      if(tool===name)group.setAttribute('transform','translate('+x+' '+y+')');
    }
    if(tool==='cut'){
      const pivot=cut.draw(part,native?shapes:null);
      if(pivot){
        const [px,py]=scene.project(pivot);
        turn.style.display='';
        turn.setAttribute('transform','translate('+px+' '+py+')');
        rings.draw(scene.project,pivot,part.size,native?shapes:null);
      }
    }else if(tool==='place'){
      placements.draw(part,center,native?shapes:null);
    }else if(tool==='move'){
      const directions=axes(center);
      ['x','y'].forEach((name,i)=>{
        const group=move.querySelector('[data-axis="'+name+'"]');
        const [a,b]=directions[i], norm=Math.hypot(a,b);
        group.style.display=norm<.001?'none':'';
        if(norm<.001)return;
        if(native){
          shapes.push({kind:'arrow',origin:[x,y],direction:[a/norm,b/norm],axis:i,hit:name});
          return;
        }
        const angle=Math.atan2(b,a)*180/Math.PI;
        for(const path of group.querySelectorAll('path')){
          path.setAttribute('transform','rotate('+angle+')');
        }
        const label=group.querySelector('text');
        label.setAttribute('x',60*a/norm);
        label.setAttribute('y',60*b/norm+4);
      });
    }else if(tool==='scale'){
      const scaleGrips=gesture?.grips || scaleGripLayout(scene.project,center,part);
      for(const [i,group] of scaleGroups.entries()){
        const {direction,length}=scaleGrips[i];
        const single=gesture && gesture.scaleAxis>=0 && gesture.scaleAxis<3;
        const axis=i===3 ? 0 : i;
        const follows=gesture?.pose && (i<3 || !single);
        const ratio=follows ? gesture.pose.scale[axis]/part.scale[axis] : 1;
        const dx=direction[0]*length*ratio, dy=direction[1]*length*ratio;
        if(native){
          const value=(gesture?.pose || part).scale[i];
          shapes.push({kind:'grip',origin:[x,y],end:[x+dx,y+dy],axis:i,
            label:i===3?'XYZ':'XYZ'[i]+' '+mm.format(part.baseSize[i]*value/100)+' мм',
            hit:['sizeX','sizeY','sizeZ','size'][i]});
          continue;
        }
        if(i<3){
          const pct=(gesture?.pose || part).scale[i];
          const label=group.querySelector('text');
          label.textContent='XYZ'[i]+' '+mm.format(part.baseSize[i]*pct/100)+' мм';
          // Align the measurement outwards so it stays clear of the central handles.
          const side=Math.abs(direction[0])>.45 ? Math.sign(direction[0]) : 0;
          label.style.textAnchor=side<0 ? 'end' : side>0 ? 'start' : 'middle';
          label.setAttribute('x',side*10);
          label.setAttribute('y',side===0 && direction[1]>0 ? 22 : -12);
        }
        group.querySelector('path').setAttribute('d','M 0 0 L '+dx+' '+dy);
        group.querySelector('g').setAttribute('transform','translate('+dx+' '+dy+')');
      }
    }else if(tool==='rotate'){
      rings.draw(scene.project,center,part.size,native?shapes:null);
    }
    return shapes;
  }
  function mouse(e){
    const r=canvas.getBoundingClientRect();
    return [e.clientX-r.left,e.clientY-r.top];
  }
  function start(e){
    if(e.target!==canvas && !overlay.contains(e.target))return;
    if(e.target===canvas)canvas.focus({preventScroll:true});
    if(window.sketchFacePick?.active || viewer.draining || window.supportRegionTools?.selecting || window.solidTools?.picking || gesture || e.button!==0 || !e.isPrimary || ['points','measure','texture'].includes(tool) ||
       active || transfer || layoutPending || fieldEdits || !viewer.token || showingLayers)return;
    const modified=e.ctrlKey||e.metaKey||e.shiftKey;
    const at=mouse(e);
    const pickRing=()=>e.native ? (/^ring[0-2]$/.test(e.handle)?rings.pick(at,Number(e.handle.slice(4))):null) : rings.pick(at);
    function capture(){
      if(!e.native)canvas.setPointerCapture(e.pointerId);
      e.preventDefault?.();e.stopImmediatePropagation?.();controls();
    }
    const onCanvas=e.target===canvas;
    if(e.native && tool==='cut' && cut.beginHandle(e))return;
    if(tool==='cut'){
      if(!onCanvas || modified || turn.style.display==='none' || overlay.style.display==='none')return;
      const hit=pickRing();
      if(!hit)return;
      const state=cut.rotationStart(),part=chosen()[0];
      if(!state || !part)return;
      const origin=rings.origin;
      gesture={id:e.pointerId,part,cut:state,at,origin,ring:hit.ring,
        axis:hit.ring.axis,startTheta:hit.theta,lastTheta:hit.theta,angle:0};
      ringDragAngle(gesture,at);gesture.angle=0;
      rings.select(gesture.axis);setRingHover(gesture.axis);
      capture();return;
    }
    if(tool==='orbit' && !modified)return;
    const handleHit=!modified && tool==='rotate' && selectedParts.size ? pickRing() : null;
    const hit=(onCanvas || (modified && overlay.contains(e.target))) && !handleHit ? scene.pick(...at) : null;
    const clicked=hit && parts.find(p=>hit[0]>=p.first && hit[0]<p.end);
    if(tool==='align'){
      if(!alignment || !onCanvas || modified || clicked?.hidden || !clicked ||
         (clicked.id===alignment.id)!==(alignment.face===undefined))return;
      gesture={alignFace:hit[0]-clicked.first,reference:clicked,id:e.pointerId,at};
      capture();return;
    }
    if(modified && (onCanvas || overlay.contains(e.target))){
      gesture={id:e.pointerId,at,box:true,initial:[...selectedParts],modified,clicked};
      capture();return;
    }
    if(tool==='place'){
      if(!onCanvas)return;
      const face=e.native?placements.byHandle(e.handle):placements.pick(at);
      if(!face)return;
      const part=parts.find(p=>p.id===selectedPartId);
      if(!part || (clicked && clicked.id!==part.id))return;
      gesture={face,id:e.pointerId,at};
      capture();return;
    }
    let handle=e.native ? (/^(x|y|size[XYZ]?)$/.test(e.handle)?e.handle:null) : e.target.dataset.handle;
    if(!handle && e.target!==canvas)return;
    const hitRing=handleHit;
    if(hitRing){
      handle='turn';
      lastAxis=hitRing.ring.axis;
      rings.select(lastAxis);
      setRingHover(lastAxis);
    }
    if(!handle){
      if(!clicked)return;
      if(!selectedParts.has(clicked.id))selectPart(clicked.id);
    }
    const items=chosen(), part=selectionFrame(items);
    if(!part)return;
    const center=scene.partCenter(part);
    const origin=scene.project(center);
    gesture={id:e.pointerId,part,items,clicked,at,center,origin,handle,axes:axes(center),
             axis:lastAxis, ring:hitRing?.ring, startTheta:hitRing?.theta, lastTheta:hitRing?.theta,angle:0};
    if(tool==='scale'){
      gesture.grips=scaleGripLayout(scene.project,center,part);
      gesture.scaleAxis=['sizeX','sizeY','sizeZ','size'].indexOf(handle);
      if(items.length>1)gesture.scaleLimits=groupScaleLimits(items,gesture.scaleAxis);
    }
    if(gesture.ring){
      ringDragAngle(gesture,at);
      gesture.angle=0;
    }
    capture();
  }
  function applyFace(face){
    choose('orbit');
    if(!parts.find(p=>p.id===selectedPartId)?.bottom && Math.hypot(face.normal[0],face.normal[1])<1e-10 && face.normal[2]<0){controls();return;}
    scene.preserveCamera();
    edit('place_face',{normal:face.normal});
  }
  function coordinates(g,dx,dy){
    const [a,b]=g.axes, det=a[0]*b[1]-a[1]*b[0];
    const along=v=>(dx*v[0]+dy*v[1])/Math.max(.0001,v[0]*v[0]+v[1]*v[1]);
    if(g.handle==='x')return [along(a),0];
    if(g.handle==='y')return [0,along(b)];
    // In an edge-on view only the horizontal direction has observable depth.
    if(Math.abs(det)<.04*(a[0]*a[0]+b[0]*b[0])){
      const length=Math.max(.0001,a[0]*a[0]+b[0]*b[0]);
      return [dx*a[0]/length,dx*b[0]/length];
    }
    return [(dx*b[1]-dy*b[0])/det,(a[0]*dy-a[1]*dx)/det];
  }
  function updateBox(g,at){
    if(!g.bounds && Math.hypot(at[0]-g.at[0],at[1]-g.at[1])<3)return;
    g.bounds??=projectedBounds(parts,scene);
    const left=Math.min(g.at[0],at[0]),right=Math.max(g.at[0],at[0]);
    const top=Math.min(g.at[1],at[1]),bottom=Math.max(g.at[1],at[1]);
    if(scene.nativeInput){
      g.selectionRect=[left,top,right-left,bottom-top];
      scene.redraw();
    }else{
      const box=get('selectionBox');
      Object.assign(box.style,{left:left+'px',top:top+'px',width:(right-left)+'px',height:(bottom-top)+'px'});
      box.hidden=false;
    }
    const ids=new Set(g.modified?g.initial:[]);
    for(const p of g.bounds){
      if(p.left>=left && p.right<=right && p.top>=top && p.bottom<=bottom)ids.add(p.id);
    }
    const expanded=selectionWithGroups(ids);
    if(expanded.size!==selectedParts.size || [...expanded].some(id=>!selectedParts.has(id)))selectParts(expanded);
  }
  function update(at){
    const g=gesture, part=g.part, dx=at[0]-g.at[0], dy=at[1]-g.at[1];
    if(g.cut){
      if(!g.moved && Math.hypot(dx,dy)<2)return;
      g.moved=true;
      cut.setRotation(rotateCutPlane(g.cut,g.axis,ringDragAngle(g,at)));
      return;
    }
    if(g.box){updateBox(g,at);return;}
    if(g.face || g.alignFace!==undefined){if(Math.hypot(dx,dy)>3)g.moved=true;return;}
    if(!g.members && Math.hypot(dx,dy)<3)return;
    if(!g.members){
      g.members=g.items.map(p=>{
        const vertices=scene.vertices(p);
        return {part:p,vertices,original:vertices.slice()};
      });
    }
    const pose={xy:part.xy.slice(),angles:part.angles.slice(),scale:part.scale};
    let text;
    if(tool==='move'){
      const delta=coordinates(g,dx,dy);
      pose.xy=part.xy.map((v,i)=>v+delta[i]);
      text='X '+mm.format(pose.xy[0])+'   Y '+mm.format(pose.xy[1])+' мм';
    }else if(tool==='rotate'){
      const angle=g.ring ? ringDragAngle(g,at) : dx*.6*Math.PI/180;
      pose.angles=rotatePlateAxis(part.angles,g.axis,angle);
      text='XYZ'[g.axis]+' '+mm.format(angle*180/Math.PI)+'°';
    }else{
      const axis=g.scaleAxis, start=scaleVector(part.scale);
      let factor=Math.exp(-dy/130);
      if(axis>=0){
        const grip=g.grips[axis];
        factor=1+(dx*grip.direction[0]+dy*grip.direction[1])/grip.length;
      }
      const single=axis>=0 && axis<3;
      const affected=single ? [start[axis]] : start;
      const [min,max]=g.scaleLimits || [.01/Math.min(...affected),10000/Math.max(...affected)];
      factor=Math.max(min,Math.min(max,factor));
      pose.scale=start.map((v,i)=>!single || i===axis ? Math.min(10000,Math.max(.01,v*factor)) : v);
      text=single ? 'XYZ'[axis]+' '+mm.format(pose.scale[axis])+' %' : 'Вместе × '+mm.format(factor);
    }
    if(g.members.length>1){
      g.displayCenter=previewGroup(g.members,g.center,part,pose);
    }else{
      const {vertices,original}=g.members[0];
      const height=poseVertices(vertices,original,g.center,part,pose);
      g.displayCenter=[g.center[0]+pose.xy[0]-part.xy[0],g.center[1]+pose.xy[1]-part.xy[1],g.center[2]+(height-part.size[2])/2];
      showTransformFields(pose);
    }
    g.pose=pose;
    // Normals follow the inverse transpose of the same affine preview as the positions.
    let normalPose=null;
    if(tool!=='move'){
      const old=rotationBasis(part.angles),next=rotationBasis(pose.angles);
      normalPose=next.map(row=>old.map(col=>row.reduce((sum,n,i)=>sum+n*part.scale[i]/pose.scale[i]*col[i],0)));
    }
    for(const member of g.members)scene.preview(member.part,true,normalPose,tool==='move');
    const label=get('transformValue');label.textContent=text;label.hidden=false;
  }
  function motion(e){
    if(!gesture){
      if(tool==='place')placements.hover(e.target===canvas ? placements.pick(mouse(e)) : null);
      if((tool==='rotate' || tool==='cut') && !active && !layoutPending && !fieldEdits){
        if(turn.style.display==='none' || overlay.style.display==='none' || cut.dragging()){setRingHover(null);return;}
        const hit=e.target===canvas ? rings.pick(mouse(e)) : null;
        setRingHover(hit?.ring.axis ?? null);
      }
      return;
    }
    if(e.pointerId!==gesture.id)return;
    e.stopImmediatePropagation?.();
    gesture.latest=mouse(e);
    if(!frame)frame=requestAnimationFrame(()=>{frame=0;update(gesture.latest);});
  }
  function finish(commit){
    const g=gesture;
    if(!g)return;
    cancelAnimationFrame(frame);frame=0;
    gesture=null;
    setRingHover(null);
    if(canvas.hasPointerCapture(g.id))canvas.releasePointerCapture(g.id);
    if(g.cut){
      if(!commit && g.moved)cut.setRotation(g.cut);
      rings.select(null);controls();scene.redraw();return;
    }
    if(g.box){
      if(!scene.nativeInput)get('selectionBox').hidden=true;
      if(!commit)selectParts(g.initial);
      else if(!g.bounds){
        if(g.clicked)pickPart(g.clicked.id,g.modified);
        else if(!g.modified)selectParts([]);
      }
    }
    if(g.members){
      for(const {part,vertices,original} of g.members){vertices.set(original);scene.preview(part,false,null,tool==='move');}
      if(g.members.length===1)showTransformFields(g.part);
    }
    get('transformValue').hidden=true;
    if(g.alignFace!==undefined){
      if(commit && !g.moved && alignment)alignFace(g.reference,g.alignFace);
      controls();
    }else if(commit && g.face && !g.moved){
      applyFace(g.face);
    }else if(commit && g.pose){
      scene.preserveCamera();
      if(g.members.length>1){
        edit('group_transform',{angles:g.pose.angles,scale:g.pose.scale,
          translation:g.pose.xy.map((v,i)=>v-g.part.xy[i])});
      }else edit('orient',g.pose);
    }else{
      if(commit && !g.box && !g.handle && g.clicked && !g.pose)selectPart(g.clicked.id);
      controls();
    }
    scene.redraw();
  }
  function cancel(){cut.cancel();finish(false);}
  if(!scene.nativeInput){
    stage.addEventListener('pointerleave',()=>{if(!gesture){setRingHover(null);placements.hover(null);}});
    stage.addEventListener('pointerdown',start,true);
    stage.addEventListener('pointermove',motion,true);
    stage.addEventListener('pointerup',e=>{
      if(!gesture || gesture.id!==e.pointerId)return;
      e.stopImmediatePropagation();
      update(mouse(e));finish(true);
    },true);
    for(const event of ['pointercancel','lostpointercapture'])
      canvas.addEventListener(event,e=>{if(gesture?.id===e.pointerId)cancel();});
  }
  window.addEventListener('blur',cancel);
  window.addEventListener('keydown',e=>{if((gesture || cut.dragging()) && e.key==='Escape'){e.preventDefault();cancel();}});
  window.addEventListener('keydown',e=>{
    if(e.defaultPrevented)return;
    if(viewer.draining && e.key==='Escape'){viewer.mode(get('mode').value);controls();return;}
    if(viewer.draining || e.repeat || e.ctrlKey || e.altKey || e.metaKey || gesture || showingLayers || fieldEdits ||
       layoutPending || transfer || active || !viewer.token || e.target.closest?.('input,textarea,select,[contenteditable="true"]'))return;
    if((e.code==='KeyF' && selectedPartId && workspaceAllowsTool('place')) || (e.key==='Escape' && tool==='place')){
      choose(tool==='place'?'orbit':'place');e.preventDefault();
    }
  });
  function closePanel(){
    if(fieldEdits)selectParts(selectedParts);
    choose('orbit');controls();canvas.focus({preventScroll:true});
  }
  get('cancelTransform').onclick=closePanel;
  window.addEventListener('keydown',e=>{
    if(e.key==='Escape' && !e.defaultPrevented && !gesture && !panel.hidden &&
       (panel.contains(e.target)||toolbar.contains(e.target)||e.target===canvas||e.target===document.body)){
      e.preventDefault();closePanel();
    }
  });
  get('sceneMeasureKind').onchange=get('resetSceneMeasure').onclick=()=>scene.resetMeasurement();
  get('textureMask').onchange=()=>updateTexture(true);
  get('texturePattern').onchange=()=>updateTexture();
  get('bakeTexture').onclick=()=>{
    const part=parts.find(part=>selectedParts.has(part.id));
    if(!part || selectedParts.size!==1 || (get('textureMask').value==='spot'&&!textureSpot))return;
    if(textureSpot && textureSpot.part!==part.id){updateTexture(true);return;}
    const fields=['textureDepth','texturePitch','textureRadius'].map(get);
    if(!fields.every(field=>field.reportValidity()))return;
    const [depth,pitch,radius]=fields.map(field=>field.valueAsNumber);
    scene.preserveCamera();
    edit('bake_texture',{token:viewer.token,spec:{pattern:get('texturePattern').value,depth,pitch,radius,spot:textureSpot?.mark??null}});
  };
  choose(tool);
  return {draw,cancel,get name(){return tool;},
    get selectionRect(){return gesture?.selectionRect??null;},
    pointer(phase,e){
      if(phase==='down')start(e);
      else if(cut.dragging())cut.pointer(phase,e);
      else if(gesture?.id===e.pointerId){
        if(phase==='move')motion(e);
        if(phase==='up'){update(mouse(e));finish(true);}
      }
    },
    removeCutPin(){
    if(tool!=='cut' || !get('cutPlaneMode').checked || get('cutConnector').value==='none')return false;
    cut.deleteSelected();return true;
  },cutTap(x,y,button){
    if(tool==='texture'){
      if(button===0 && get('textureMask').value==='spot'){
        const hit=scene.pick(x,y), part=hit&&parts.find(p=>hit[0]>=p.first && hit[0]<p.end);
        if(part && selectedParts.has(part.id)){
          textureSpot={part:part.id,mark:[hit[0]-part.first,...hit.slice(1)]};
          scene.textureSpot(hit);updateTexture();
        }
      }
      return true;
    }
    if(tool!=='cut' || !get('cutPlaneMode').checked)return false;
    if(button===0)cut.tap(x,y);
    return true;
  },preserveCamera:scene.preserveCamera,receiveFaces:placements.receive,dragging:()=>!!gesture || cut.dragging(),placingPoints:()=>tool==='points',
    measuring:()=>tool==='measure' && !showingLayers && !active && !transfer && !layoutPending,
    failed:scene.forgetCamera,
    partsChanged(){if(tool==='cut'||tool==='texture'||alignment)choose('orbit');},
    orbit(){choose('orbit');},
    manual(enabled,placePoints){
      get('modelTools').querySelector('[data-tool="points"]').hidden=!enabled;
      if(enabled && placePoints)choose('points');
      else if(!enabled && tool==='points')choose('orbit');
    }};
}

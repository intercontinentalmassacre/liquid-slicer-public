// The canvas and GTK drawing area edit the same numerical sketch fields.
(() => {
  const canvas=get('sketchProfile');
  if(!canvas)return;
  let gesture=null, pending=false;
  window.sketchProfileGestureActive=()=>!!gesture;
  const state=()=>window.sketchProfileState?.() || null;
  const rings=profile=>Array.isArray(profile?.contours) && profile.contours.length ? profile.contours : [profile?.points || []];
  const handles=profile=>Array.isArray(profile?.handles) ? profile.handles : rings(profile);
  const closedRings=profile=>Array.isArray(profile?.closedContours) ? profile.closedContours : [!!profile?.closed];
  const activeRing=profile=>Number.isInteger(profile?.activeContour) ? profile.activeContour : 0;
  function scale(profile,w,h){
    const [x,y]=profile?.center || [0,0], [a,b]=profile?.size || [0,0], r=profile?.radius || 0;
    const points=profile?.shape==='polygon' ? [...rings(profile).flat(),...handles(profile).flat(),...(profile.pendingPoint ? [profile.pendingPoint] : []),...(profile.toolPicks || [])] : [];
    const extent=Math.max(20,Math.abs(x)+Math.abs(a)/2,Math.abs(y)+Math.abs(b)/2,Math.abs(x)+Math.abs(r),Math.abs(y)+Math.abs(r),
      ...points.flatMap(point=>point.map(Math.abs)));
    return Math.max(.001,Math.min(w,h)*.42/extent);
  }
  function draw(){
    pending=false;
    const profile=state(),rect=canvas.getBoundingClientRect(),w=rect.width,h=rect.height;
    if(!w || !h)return;
    const dpr=window.devicePixelRatio || 1;
    canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);
    const ctx=canvas.getContext('2d');ctx.setTransform(dpr,0,0,dpr,0,0);
    ctx.fillStyle='#24292e';ctx.fillRect(0,0,w,h);
    const zoom=gesture?.zoom || scale(profile,w,h),gridStep=profile?.gridStep || 0;
    let step=gridStep || 10;while(step*zoom<18)step*=2;
    ctx.beginPath();for(let x=w/2%(step*zoom);x<w;x+=step*zoom){ctx.moveTo(x,0);ctx.lineTo(x,h);}
    for(let y=h/2%(step*zoom);y<h;y+=step*zoom){ctx.moveTo(0,y);ctx.lineTo(w,y);}
    ctx.strokeStyle='#40484d';ctx.lineWidth=1;ctx.stroke();
    ctx.beginPath();ctx.moveTo(w/2,0);ctx.lineTo(w/2,h);ctx.moveTo(0,h/2);ctx.lineTo(w,h/2);ctx.strokeStyle='#808c91';ctx.stroke();
    if(!profile)return;
    if(profile.shape==='polygon'){
      const contours=rings(profile), closed=closedRings(profile), active=activeRing(profile);
      const positions=contours.map(points=>points.map(([u,v])=>[w/2+u*zoom,h/2-v*zoom]));
      const handlePositions=handles(profile).map(points=>points.map(([u,v])=>[w/2+u*zoom,h/2-v*zoom]));
      ctx.beginPath();
      positions.forEach((points,c)=>{
        if(!closed[c] || points.length<3)return;
        ctx.moveTo(...points[0]);for(const point of points.slice(1))ctx.lineTo(...point);ctx.closePath();
      });
      ctx.fillStyle='rgba(77,191,242,.25)';ctx.fill('evenodd');
      positions.forEach((points,c)=>{
        if(!points.length)return;
        ctx.beginPath();ctx.moveTo(...points[0]);for(const point of points.slice(1))ctx.lineTo(...point);
        if(closed[c] && points.length>=3)ctx.closePath();
        ctx.strokeStyle=c===active?'#8cd9ff':'#8cabb7';ctx.lineWidth=c===active?2:1.5;ctx.stroke();
      });
      handlePositions.forEach((points,c)=>{
        points.forEach(([x,y],i)=>{
          const selected=c===active && i===profile.selected;
          ctx.beginPath();ctx.arc(x,y,selected?5:3.5,0,2*Math.PI);
          ctx.fillStyle=selected?'#ffe080':c===active?'#8cd9ff':'#8cabb7';ctx.fill();
          ctx.lineWidth=1;ctx.strokeStyle='#17344e';ctx.stroke();
        });
      });
      if(Array.isArray(profile.pendingPoint)){
        const [u,v]=profile.pendingPoint,x=w/2+u*zoom,y=h/2-v*zoom;
        ctx.beginPath();ctx.arc(x,y,5,0,2*Math.PI);ctx.fillStyle='#ffbc63';ctx.fill();
        ctx.lineWidth=1.5;ctx.strokeStyle='#4b2b08';ctx.stroke();
      }
      const picks=Array.isArray(profile.toolPicks)?profile.toolPicks:[];
      if(picks.length>1){
        ctx.beginPath();ctx.moveTo(w/2+picks[0][0]*zoom,h/2-picks[0][1]*zoom);
        for(const [u,v] of picks.slice(1))ctx.lineTo(w/2+u*zoom,h/2-v*zoom);
        ctx.strokeStyle='#ffbc63';ctx.lineWidth=1.5;ctx.stroke();
      }
      for(const [u,v] of picks){
        ctx.beginPath();ctx.arc(w/2+u*zoom,h/2-v*zoom,5,0,2*Math.PI);
        ctx.fillStyle='#ffbc63';ctx.fill();ctx.lineWidth=1.5;ctx.strokeStyle='#4b2b08';ctx.stroke();
      }
    }else{
      const [cx,cy]=profile.center || [0,0],x=w/2+cx*zoom,y=h/2-cy*zoom;
      ctx.beginPath();
      if(profile.shape==='circle')ctx.arc(x,y,Math.abs(profile.radius || 0)*zoom,0,2*Math.PI);
      else{const [a,b]=profile.size || [0,0];ctx.rect(x-Math.abs(a)*zoom/2,y-Math.abs(b)*zoom/2,Math.abs(a)*zoom,Math.abs(b)*zoom);}
      ctx.fillStyle='rgba(77,191,242,.25)';ctx.fill();ctx.strokeStyle='#8cd9ff';ctx.lineWidth=2;ctx.stroke();
      ctx.beginPath();ctx.arc(x,y,3,0,2*Math.PI);ctx.fillStyle='#8cd9ff';ctx.fill();
    }
    ctx.fillStyle='#ced6d8';ctx.font='11px sans-serif';ctx.textAlign='left';ctx.fillText(String(profile.planeLabel || profile.plane || 'XY')+' · '+(gridStep || step)+' мм',8,15);
    const axes={XY:['X','Y'],XZ:['X','Z'],YZ:['Y','Z']}[profile.plane] || ['U','V'];
    ctx.fillText(axes[0],w-14,Math.max(14,Math.min(h-5,h/2-5)));
    ctx.fillText(axes[1],Math.max(4,Math.min(w-14,w/2+5)),14);
  }
  const schedule=()=>{if(!pending){pending=true;requestAnimationFrame(draw);}};
  function snapPoint(point,profile,zoom,step,exclude=null){
    const candidates=profile.shape==='polygon' ? handles(profile) :
      [[profile.center,...(profile.shape==='circle' && profile.center ? [[profile.center[0]+profile.radius,profile.center[1]]] : [])].filter(Boolean)];
    let best=9/zoom, nearest=null;
    for(const [contour,points] of candidates.entries())for(const [index,candidate] of points.entries()){
      if(exclude && exclude.contour===contour && exclude.index===index)continue;
      const distance=Math.hypot(candidate[0]-point[0],candidate[1]-point[1]);
      if(distance<best){best=distance;nearest=candidate;}
    }
    return nearest ? nearest.slice() : window.sketchGridPoint?.(point,step) ?? point.slice();
  }
  function action({phase,x,y,zoom}){
    const profile=state();if(!profile){gesture=null;return;}
    if(phase==='start'){
      const fixedZoom=zoom || canvas.profileScale || 1,gridStep=profile.gridStep ?? window.sketchGridStep?.() ?? 0;
      if(profile.shape==='polygon'){
        const contours=handles(profile), closed=closedRings(profile), active=activeRing(profile);
        let index=null,contour=active,best=9/fixedZoom;
        // Search the active ring first so coincident vertices remain predictable.
        for(const c of [active,...contours.map((_,i)=>i).filter(i=>i!==active)]){
          for(const [i,point] of (contours[c] || []).entries()){
            const distance=Math.hypot(point[0]-x,point[1]-y);
            if(distance<best){best=distance;index=i;contour=c;}
          }
        }
        const points=contours[contour] || [];
        const curve=['circle','arc','rectangle','slot'].includes(profile.drawingCurve);
        gesture={shape:'polygon',zoom:fixedZoom,gridStep,start:[x,y],index,contour:curve?active:contour,moved:false,curve,
          original:index===null?null:points[index].slice(),closed:!!closed[contour],canClose:(rings(profile)[contour]?.length || 0)>=3};
        if(index!==null && !curve)window.sketchPolygonAction({type:'select',contour,index});
      }else{
        gesture={center:snapPoint([x,y],profile,fixedZoom,gridStep),start:[x,y],shape:profile.shape,zoom:fixedZoom,gridStep,original:{center:profile.center.slice(),size:profile.size.slice(),radius:profile.radius}};
        window.sketchProfileSet({center:gesture.center});
      }
    }else if(!gesture || gesture.shape!==profile.shape){gesture=null;}
    else if(gesture.shape==='polygon'){
      if(phase==='cancel'){
        if(!gesture.curve && gesture.moved && gesture.index!==null)window.sketchPolygonAction({type:'move',contour:gesture.contour,index:gesture.index,point:gesture.original});
        gesture=null;
      }else if(phase==='move' || phase==='end'){
        const distance=Math.hypot(x-gesture.start[0],y-gesture.start[1])*gesture.zoom;
        if(distance>3)gesture.moved=true;
        if(!gesture.curve && gesture.moved && gesture.index!==null)window.sketchPolygonAction({type:'move',contour:gesture.contour,index:gesture.index,
          point:snapPoint([x,y],profile,gesture.zoom,gesture.gridStep,{contour:gesture.contour,index:gesture.index})});
        if(phase==='end'){
          if(!gesture.moved && gesture.curve)window.sketchPolygonAction({type:'append',contour:gesture.contour,point:gesture.original ?? snapPoint([x,y],profile,gesture.zoom,gesture.gridStep)});
          else if(!gesture.moved && gesture.index===0 && !gesture.closed && gesture.canClose)window.sketchPolygonAction({type:'close',contour:gesture.contour});
          else if(!gesture.moved && gesture.index===null && !gesture.closed)window.sketchPolygonAction({type:'append',contour:gesture.contour,point:snapPoint([x,y],profile,gesture.zoom,gesture.gridStep)});
          gesture=null;
        }
      }
    }else if(phase==='cancel'){window.sketchProfileSet(gesture.original);gesture=null;}
    else if(phase==='move' || phase==='end'){
      const endpoint=snapPoint([x,y],profile,gesture.zoom,gesture.gridStep);
      const dx=endpoint[0]-gesture.center[0],dy=endpoint[1]-gesture.center[1];
      if(Math.hypot(x-gesture.start[0],y-gesture.start[1])*gesture.zoom>3){
        const patch=gesture.shape==='circle'?{radius:Math.hypot(dx,dy)}:{size:[Math.abs(dx)*2,Math.abs(dy)*2]};
        window.sketchProfileSet({...patch,center:gesture.center});
      }
      if(phase==='end')gesture=null;
    }
    schedule();
  }
  canvas.addEventListener('sketchprofile',event=>action(event.detail));
  canvas.addEventListener('pointerdown',event=>{
    if(event.button!==0 || !state())return;
    const rect=canvas.getBoundingClientRect(),zoom=scale(state(),rect.width,rect.height);
    canvas.profileScale=zoom;canvas.setPointerCapture(event.pointerId);
    action({phase:'start',zoom,x:(event.clientX-rect.left-rect.width/2)/zoom,y:(rect.height/2-event.clientY+rect.top)/zoom});
  });
  for(const [name,phase] of [['pointermove','move'],['pointerup','end'],['pointercancel','cancel']])canvas.addEventListener(name,event=>{
    if(!gesture)return;
    const rect=canvas.getBoundingClientRect(),zoom=canvas.profileScale;
    action({phase,x:(event.clientX-rect.left-rect.width/2)/zoom,y:(rect.height/2-event.clientY+rect.top)/zoom});
  });
  document.addEventListener('input',schedule,true);document.addEventListener('change',schedule,true);
  document.addEventListener('toggle',schedule,true);
  new ResizeObserver(schedule).observe(canvas);
  window.refreshSketchProfile=schedule;
  schedule();
})();

function cutBasis(tilt,azimuth){
  const t=tilt*Math.PI/180, a=azimuth*Math.PI/180;
  const c=Math.cos(t),s=Math.sin(t),x=Math.cos(a),y=Math.sin(a);
  return {u:[x*c,y*c,-s],v:[-y,x,0],n:[x*s,y*s,c]};
}

// The backend stores a plane by normal and signed distance and its pins as UV
// coordinates. Rotate their 3D positions about the same pivot before encoding.
function rotateCutPlane(start,axis,angle){
  const c=Math.cos(angle),s=Math.sin(angle),a=(axis+1)%3,b=(axis+2)%3;
  function rotate(v){
    const out=v.slice();
    out[a]=v[a]*c-v[b]*s;out[b]=v[a]*s+v[b]*c;
    return out;
  }
  const dot=(lhs,rhs)=>lhs.reduce((sum,x,i)=>sum+x*rhs[i],0);
  const base=cutBasis(start.tilt,start.azimuth);
  const n=rotate(base.n), u=rotate(base.u), v=rotate(base.v);
  const horizontal=Math.hypot(n[0],n[1]),deg=180/Math.PI;
  const tilt=Math.atan2(horizontal,n[2])*deg;
  // At the poles the normal has no azimuth. The rotated in-plane X axis does.
  const azimuth=horizontal>1e-10 ? Math.atan2(n[1],n[0])*deg
    : Math.atan2(u[1]*Math.sign(n[2]),u[0]*Math.sign(n[2]))*deg;
  const basis=cutBasis(tilt,azimuth),offset=dot(start.pivot,n);
  const relative=base.n.map((x,k)=>x*start.offset-start.pivot[k]);
  const shift=rotate(relative).map((x,k)=>x+start.pivot[k]);
  const centers=start.centers.map(([x,y])=>{
    const q=shift.map((p,k)=>p+x*u[k]+y*v[k]);
    return [dot(q,basis.u),dot(q,basis.v)];
  });
  const rounded=value=>Number(value.toFixed(8));
  return {tilt:rounded(tilt),azimuth:rounded(azimuth),offset:rounded(offset),centers};
}
// Unordered section segments may outline several solids and internal holes.
function cutSectionContains(segments,[x,y],margin=0){
  let inside=false;
  for(const [[ax,ay],[bx,by]] of segments){
    const dx=bx-ax,dy=by-ay;
    if((ay>y)!==(by>y) && x<ax+dx*(y-ay)/dy)inside=!inside;
    if(margin>0){
      const len2=dx*dx+dy*dy;
      const t=len2?Math.min(1,Math.max(0,((x-ax)*dx+(y-ay)*dy)/len2)):0;
      if((x-ax-t*dx)**2+(y-ay-t*dy)**2<=margin*margin)return false;
    }
  }
  return inside;
}
const cutProfiles=Object.fromEntries([['round',32],['square',4],['hex',6]].map(([name,sides])=>{
  const step=2*Math.PI/sides;
  const direction=angle=>[Math.cos(angle),Math.sin(angle)];
  return [name,{
    vertices:Array.from({length:sides},(_,i)=>direction(i*step)),
    normals:name==='round'?null:Array.from({length:sides/2},(_,i)=>direction((i+.5)*step)),
    radiusScale:name==='round'?1:1/Math.cos(step/2)
  }];
}));

function cutPolygonContains(segments,[x,y],radius,normals){
  if(!cutSectionContains(segments,[x,y]))return false;
  return !segments.some(([[ax,ay],[bx,by]])=>{
    let first=0,last=1;
    for(const [u,v] of normals){
      const start=(ax-x)*u+(ay-y)*v, change=(bx-ax)*u+(by-ay)*v;
      if(Math.abs(change)<1e-12){
        if(Math.abs(start)>radius)return false;
        continue;
      }
      const low=(-radius-start)/change, high=(radius-start)/change;
      first=Math.max(first,Math.min(low,high));
      last=Math.min(last,Math.max(low,high));
      if(first>last)return false;
    }
    return true;
  });
}
// In-plane UV coordinates are in millimetres and relative to the selected model.
// Only camera projection changes while orbiting: keep the mesh section cached.
function planeCutTool(scene){
  const overlay=get('cutPlane'), path=overlay.querySelector('path'), pins=get('cutPins');
  const planeMode=get('cutPlaneMode'), connector=get('cutConnector'), offset=get('cutOffset'), slider=get('cutSlider');
  const profile=get('cutProfile'), sizeLabel=get('cutSizeLabel');
  const edge=overlay.querySelector('polygon');
  let owner=null, sectionKey=null, segments=[], markers=[], screen=null;
  let normalPixels=null, drag=null, center=null, pivot=null;
  let pinDrag=null;
  const number=id=>get(id).valueAsNumber;
  const degrees=new Intl.NumberFormat('ru-RU',{maximumFractionDigits:1});
  const target=get('cutPinTarget'),remove=get('removeCutPin');
  const defaults={diameter:number('cutDiameter'),depth:number('cutDepth')};
  let selected=-1, validationKey=null, invalidMarkers=[];
  function selectMarker(index){
    selected=index;
    while(target.options.length>markers.length+1)target.remove(target.options.length-1);
    while(target.options.length<=markers.length){
      const i=target.options.length-1;
      target.add(new Option('Закладная № '+(i+1),String(i)));
    }
    target.value=String(index);
    remove.disabled=index<0;
    const settings=markers[index] || defaults;
    get('cutDiameter').value=settings.diameter;
    get('cutDepth').value=settings.depth;
    scene.redraw();
  }
  function deleteSelected(){
    if(selected<0 || pinDrag || !permitted())return;
    markers.splice(selected,1);
    selectMarker(-1);
    status('');
  }
  target.onchange=()=>selectMarker(Number(target.value));
  remove.onclick=deleteSelected;
  function contour(part,center,{u,v,n},z){
    const {vertices,faces}=scene.cutGeometry(),local=new Float64Array(part.vertexCount*3);
    for(let j=0;j<local.length;j+=3){
      const i=part.vertex*3+j,x=vertices[i]-center[0],y=vertices[i+1]-center[1],h=vertices[i+2]-center[2];
      local[j]=x*u[0]+y*u[1]+h*u[2];local[j+1]=x*v[0]+y*v[1]+h*v[2];
      local[j+2]=x*n[0]+y*n[1]+h*n[2]-z;
    }
    const lines=[];
    for(let f=part.first*3;f<part.end*3;f+=3){
      const a=3*(faces[f]-part.vertex),b=3*(faces[f+1]-part.vertex),c=3*(faces[f+2]-part.vertex);
      if((local[a+2]>=0)===(local[b+2]>=0) && (local[a+2]>=0)===(local[c+2]>=0))continue;
      const hits=[];
      for(const [i,j] of [[a,b],[b,c],[c,a]]){
        if((local[i+2]>=0)===(local[j+2]>=0))continue;
        const t=local[i+2]/(local[i+2]-local[j+2]);
        hits.push([local[i]+t*(local[j]-local[i]),local[i+1]+t*(local[j+1]-local[i+1])]);
      }
      lines.push(hits);
    }
    return lines;
  }
  function permitted(){
    return !active && !transfer && !layoutPending && !fieldEdits && !showingLayers && selectedPartId;
  }
  function draw(part,shapes){
    const single=!!selectedPartId, key=viewer.token+'/'+part.id;
    if(owner!==key){
      endPinDrag(true);
      markers=[];selectMarker(-1);center=null;pivot=null;sectionKey=null;owner=key;offset.value='0';
    }
    planeMode.disabled=!single;
    planeMode.parentElement.title=single?'Разрезать модель плоскостью':'Выберите одну модель';
    if(!single)get('cutShellMode').checked=true;
    const manual=planeMode.checked, hasPins=connector.value!=='none';
    get('cutManual').hidden=!manual;get('cutPinFields').hidden=!hasPins;
    get('splitObjects').hidden=manual;get('applyCut').hidden=!manual;
    overlay.style.display=manual?'':'none';
    if(!manual){screen=null;return;}
    const tilt=number('cutTilt'),azimuth=number('cutAzimuth');
    get('cutAnglesValue').textContent=[tilt,azimuth].map(a=>Number.isFinite(a)?degrees.format(a)+'°':'—').join(' / ');
    const {u,v,n}=cutBasis(tilt,azimuth), z=offset.valueAsNumber;
    const valid=Array.from(get('cutManual').querySelectorAll('input[type=number]')).every(el=>
      (!hasPins && el.closest('#cutPinFields')) || el.validity.valid);
    get('applyCut').disabled=true;
    if(!valid){overlay.style.display='none';screen=null;return;}
    if(!center){
      // The renderer centres the full assembly, even when every part is elevated.
      const vertices=scene.cutGeometry().vertices;
      const lo=[Infinity,Infinity,Infinity],hi=[-Infinity,-Infinity,-Infinity];
      for(let i=part.vertex*3,end=i+part.vertexCount*3;i<end;i+=3){
        for(let k=0;k<3;k++){
          lo[k]=Math.min(lo[k],vertices[i+k]);hi[k]=Math.max(hi[k],vertices[i+k]);
        }
      }
      center=lo.map((v,k)=>(v+hi[k])/2);
    }
    const half=axis=>axis.reduce((sum,b,i)=>sum+Math.abs(b)*part.size[i]/2,0);
    slider.min=-half(n);slider.max=half(n);slider.value=z;
    const origin=center.map((c,i)=>c+n[i]*z);
    const project=axis=>scene.project(origin.map((c,i)=>c+axis[i]));
    const [x,y]=scene.project(origin),pu=project(u),pv=project(v);
    screen=[pu[0]-x,pu[1]-y,pv[0]-x,pv[1]-y,x,y];
    const pn=project(n);
    normalPixels=[pn[0]-x,pn[1]-y];
    overlay.setAttribute('transform','matrix('+screen.join(' ')+')');
    const next=[key,z,...n,...u].join('/');
    if(next!==sectionKey){
      sectionKey=next;segments=contour(part,center,{u,v,n},z);
      if(!shapes)path.setAttribute('d',segments.map(([a,b])=>'M'+a.join(' ')+'L'+b.join(' ')).join(''));
      const w=half(u)*1.08,h=half(v)*1.08;
      edge.setAttribute('points',[[-w,-h],[w,-h],[w,h],[-w,h]].join(' '));
    }
    const positions=JSON.stringify([next,profile.value,number('cutClearance'),markers.map(m=>[...m.center,m.diameter])]);
    if(positions!==validationKey){
      validationKey=positions;invalidMarkers=markers.map((m,i)=>!fitsSocket(m.center,i));
    }
    const {vertices,radiusScale}=cutProfiles[profile.value];
    const previews=hasPins?markers.map(({center:[x,y],diameter},i)=>({
      points:vertices.map(([u,v])=>[x+u*diameter*radiusScale/2,y+v*diameter*radiusScale/2]),
      invalid:invalidMarkers[i],selected:i===selected
    })):[];
    if(shapes){
      const w=half(u)*1.08,h=half(v)*1.08;
      shapes.push({kind:'plane',matrix:screen.slice(),extent:[w,h],segments,hit:'cutEdge',
        pins:previews});
    }else{
      while(pins.childElementCount<(hasPins?markers.length:0))
        pins.append(document.createElementNS('http://www.w3.org/2000/svg','polygon'));
      while(pins.childElementCount>(hasPins?markers.length:0))pins.lastChild.remove();
      Array.from(pins.children).forEach((p,i)=>{
        p.setAttribute('points',previews[i].points.join(' '));
        p.classList.toggle('selected',i===selected);
        p.classList.toggle('moving',pinDrag?.index===i && pinDrag.moved);
        p.classList.toggle('invalid',invalidMarkers[i]);
      });
    }
    const invalid=invalidMarkers.indexOf(true);
    const hint=get('cutPinHint');
    hint.classList.toggle('warning',invalid>=0);
    const message=invalid>=0?'Гнезду № '+(invalid+1)+' не хватает места.':
      markers.length?'':'Щёлкните в сечении, чтобы добавить закладную.';
    if(hint.textContent!==message)hint.textContent=message;
    get('applyCut').disabled=!!pinDrag || !permitted() || !segments.length || (hasPins && (!markers.length || invalid>=0));
    if(!pivot)pivot=n.map(x=>x*z);
    return center.map((x,i)=>x+pivot[i]);
  }
  function rotationStart(){
    if(!pivot || !screen || !planeMode.checked || !permitted())return null;
    return {tilt:number('cutTilt'),azimuth:number('cutAzimuth'),offset:offset.valueAsNumber,
      centers:markers.map(m=>m.center),pivot:pivot.slice()};
  }
  function setRotation(state){
    get('cutTilt').value=state.tilt;
    get('cutAzimuth').value=state.azimuth;
    offset.value=state.offset;
    state.centers.forEach((point,i)=>{markers[i].center=point;});
    scene.redraw();
  }
  function planePoint(x,y){
    if(!screen)return null;
    const [a,b,c,d,ox,oy]=screen,det=a*d-b*c;
    if(Math.abs(det)<1e-6)return null;
    return [((x-ox)*d-(y-oy)*c)/det,(a*(y-oy)-b*(x-ox))/det];
  }
  function tap(x,y){
    if(!screen || !planeMode.checked || connector.value==='none' || !permitted())return;
    const point=planePoint(x,y);
    if(!point){status('Поверните вид, чтобы видеть сечение.');return;}
    if(!cutSectionContains(segments,point)){status('Поставьте закладную внутри контура.');return;}
    markers.push({center:point,...defaults});
    selectMarker(markers.length-1);
    status('');scene.redraw();
  }
  function underPointer(e){
    const rect=get('view').getBoundingClientRect();
    return planePoint(e.clientX-rect.left,e.clientY-rect.top);
  }
  function fitsSocket(point,index){
    const [x,y]=point,clearance=number('cutClearance'),radius=markers[index].diameter/2+clearance;
    const {normals}=cutProfiles[profile.value];
    const overlaps=markers.some(({center:[u,v],diameter},i)=>{
      if(i===index)return false;
      const separation=normals?Math.max(...normals.map(([a,b])=>Math.abs((x-u)*a+(y-v)*b))):Math.hypot(x-u,y-v);
      return separation<=radius+diameter/2+clearance;
    });
    return !overlaps && (normals?cutPolygonContains(segments,point,radius,normals):cutSectionContains(segments,point,radius));
  }
  function startPin(e,index){
    if(!markers[index] || e.button!==0 || !e.isPrimary || pinDrag || drag || !permitted())return;
    const point=underPointer(e);
    if(!point)return;
    selectMarker(index);
    pinDrag={id:e.pointerId,index,original:markers[index].center,grab:point,x:e.clientX,y:e.clientY,moved:false,invalid:false};
    get('view').focus({preventScroll:true});
    if(!e.native)pins.setPointerCapture(e.pointerId);
    e.preventDefault?.();e.stopPropagation?.();scene.redraw();
  }
  function movePin(e){
    const g=pinDrag;
    if(!g || g.id!==e.pointerId)return;
    if(!g.moved && Math.hypot(e.clientX-g.x,e.clientY-g.y)<=3)return;
    g.moved=true;
    const point=underPointer(e);
    if(point){
      const next=point.map((v,k)=>g.original[k]+v-g.grab[k]);
      markers[g.index].center=next;
      g.invalid=!fitsSocket(next,g.index);
    }else g.invalid=true;
    scene.redraw();
  }
  function endPinDrag(cancel){
    if(!pinDrag)return;
    const {id,index,original,invalid}=pinDrag;
    pinDrag=null;
    if(cancel || invalid)markers[index].center=original;
    if(pins.hasPointerCapture(id))pins.releasePointerCapture(id);
    if(!cancel)status(invalid?'Оставьте место для гнезда внутри сечения.':'');
    scene.redraw();
  }
  function startEdge(e){
    if(e.button!==0 || !e.isPrimary || !normalPixels || !permitted())return;
    let [dx,dy]=normalPixels;
    // Looking straight at the section leaves no projected normal. Use vertical
    // motion with the current pixels/mm in this view.
    const scale=Math.max(Math.hypot(screen[0],screen[1]),Math.hypot(screen[2],screen[3]));
    if(Math.hypot(dx,dy)<scale*.15){dx=0;dy=-scale;}
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,z:offset.valueAsNumber,pivot:pivot.slice(),dx,dy};
    if(!e.native)edge.setPointerCapture(e.pointerId);
    e.preventDefault?.();e.stopPropagation?.();
  }
  function moveEdge(e){
    if(drag?.id!==e.pointerId)return;
    const {x,y,z,dx,dy}=drag;
    const delta=((e.clientX-x)*dx+(e.clientY-y)*dy)/(dx*dx+dy*dy);
    offset.value=Math.max(Number(slider.min),Math.min(Number(slider.max),z+delta)).toFixed(3);
    const n=cutBasis(number('cutTilt'),number('cutAzimuth')).n;
    pivot=drag.pivot.map((p,i)=>p+n[i]*(offset.valueAsNumber-z));
    scene.redraw();e.stopPropagation?.();
  }
  function endDrag(cancel){
    if(!drag)return;
    const {id,z,pivot:startPivot}=drag;drag=null;
    if(cancel){offset.value=z;pivot=startPivot;}
    if(edge.hasPointerCapture(id))edge.releasePointerCapture(id);
    scene.redraw();
  }
  if(!scene.nativeInput){
    pins.addEventListener('pointerdown',e=>startPin(e,Array.prototype.indexOf.call(pins.children,e.target)));
    edge.addEventListener('pointerdown',startEdge);
    edge.addEventListener('pointermove',moveEdge);
    pins.addEventListener('pointermove',movePin);
    pins.addEventListener('pointerup',e=>{
      if(pinDrag?.id!==e.pointerId)return;
      movePin(e);endPinDrag(false);e.stopPropagation();
    });
    for(const type of ['pointercancel','lostpointercapture'])
      pins.addEventListener(type,e=>{if(pinDrag?.id===e.pointerId)endPinDrag(true);});
    edge.addEventListener('pointerup',e=>{if(drag?.id===e.pointerId){endDrag(false);e.stopPropagation();}});
    for(const type of ['pointercancel','lostpointercapture'])
      edge.addEventListener(type,()=>endDrag(true));
  }
  get('cutFields').addEventListener('input',e=>{
    if(e.target.validity?.valid){
      const settings=markers[selected] || defaults;
      if(e.target.id==='cutDiameter')settings.diameter=e.target.valueAsNumber;
      if(e.target.id==='cutDepth')settings.depth=e.target.valueAsNumber;
    }
    if(['cutOffset','cutSlider','cutTilt','cutAzimuth'].includes(e.target.id))pivot=null;
    scene.redraw();
  });
  connector.onchange=scene.redraw;
  profile.onchange=()=>{
    sizeLabel.textContent=profile.value==='round'?'Диаметр, мм':'Между гранями, мм';
    scene.redraw();
  };
  slider.oninput=()=>{offset.value=slider.value;scene.redraw();};
  get('applyCut').onclick=()=>{
    if(!permitted()||!planeMode.checked||get('applyCut').disabled)return;
    scene.preserveCamera();
    status('Рассечение модели…');
    edit('plane_cut',{plane:{tilt:number('cutTilt'),azimuth:number('cutAzimuth'),offset:offset.valueAsNumber,
      connector:connector.value,profile:profile.value,pins:markers,
      clearance:number('cutClearance'),arrange:get('cutArrange').checked}});
  };
  function cancel(){endPinDrag(true);endDrag(true);}
  function hide(){cancel();overlay.style.display='none';get('splitObjects').hidden=get('applyCut').hidden=true;screen=null;}
  return {draw,hide,tap,
    beginHandle(e){
      if(!screen || !planeMode.checked)return false;
      if(e.handle==='cutEdge')startEdge(e);
      else if(/^pin\d+$/.test(e.handle))startPin(e,Number(e.handle.slice(3)));
      return !!(drag || pinDrag);
    },
    pointer(phase,e){
      if(pinDrag){movePin(e);if(phase==='up')endPinDrag(false);}
      else if(drag){moveEdge(e);if(phase==='up')endDrag(false);}
    },rotationStart,setRotation,deleteSelected,dragging:()=>!!drag || !!pinDrag,cancel};
}

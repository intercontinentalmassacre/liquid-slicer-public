// Axis constraints are equations of the form q[b] - q[a] = delta.
// A connected component has one translation per axis until a point is fixed.
function sketchAngleGeometry(curves,first,second){
  if(first?.contour===second?.contour && first?.vertex===second?.vertex)return null;
  function edge(ref){
    const curve=curves?.[ref?.contour];
    if(!Number.isInteger(ref?.contour) || curve?.kind!=='path' || !Array.isArray(curve.points) || !Number.isInteger(ref.vertex) || curve.bulges?.[ref.vertex]!==0)return null;
    const a=curve.points[ref.vertex], b=curve.points[(ref.vertex+1)%curve.points.length];
    if(!a || !b || !a.every(Number.isFinite) || !b.every(Number.isFinite) || a.every((v,i)=>v===b[i]))return null;
    return [a,b];
  }
  let one=edge(first), two=edge(second);
  if(!one || !two)return null;
  if(first.contour===second.contour){
    if(one.every(point=>two.includes(point)))return null;
    const common=one.find(point=>two.includes(point));
    if(one[1]===common)one=one.slice().reverse();
    if(two[1]===common)two=two.slice().reverse();
  }
  const [a,b]=one, [c,d]=two;
  const u=[b[0]-a[0],b[1]-a[1]], v=[d[0]-c[0],d[1]-c[1]];
  const cross=u[0]*v[1]-u[1]*v[0], dot=u[0]*v[0]+u[1]*v[1];
  return {a,b,c,d,value:Math.atan2(Math.abs(cross),dot)*180/Math.PI,side:cross<0?-1:1};
}

// Translate free components to preserve the axis equations and fixed points.
function sketchAdjustPointDistance(a,b,value,components){
  const axes=components.map((groups,i)=>{
    const start=groups.get(a) ?? {points:[a],fixed:false};
    const end=groups.get(b) ?? {points:[b],fixed:false};
    const bounds=group=>group.points.reduce(([low,high],point)=>[
      Math.max(low,-10000-point[i]),Math.min(high,10000-point[i])
    ],[-Infinity,Infinity]);
    const startBounds=start===end || start.fixed ? [0,0] : bounds(start);
    const endBounds=start===end || end.fixed ? [0,0] : bounds(end);
    return {start,end,startBounds,endBounds,delta:b[i]-a[i],
      free:startBounds[0]!==startBounds[1] || endBounds[0]!==endBounds[1]};
  });
  const locked=Math.hypot(...axes.map(axis=>axis.free?0:axis.delta));
  const freeLength=Math.hypot(...axes.map(axis=>axis.free?axis.delta:0));
  if(locked>value || !axes.some(axis=>axis.free))return false;
  const length=Math.sqrt((value-locked)*(value+locked));
  const tryDirection=direction=>{
    const moves=axes.map(({delta,startBounds,endBounds,free},i)=>{
      const change=free?direction[i]*length-delta:0;
      const low=Math.max(startBounds[0],endBounds[0]-change);
      const high=Math.min(startBounds[1],endBounds[1]-change);
      if(low>high)return null;
      const start=Math.max(low,Math.min(0,high));
      return [start,start+change];
    });
    if(moves.some(move=>move===null))return false;
    axes.forEach(({start,end},i)=>{
      for(const point of start.points)point[i]+=moves[i][0];
      for(const point of end.points)point[i]+=moves[i][1];
    });
    return true;
  };
  if(freeLength && tryDirection(axes.map(axis=>axis.free?axis.delta/freeLength:0)))return true;
  return axes.some((axis,i)=>axis.free && [1,-1].some(sign=>tryDirection(i===0?[sign,0]:[0,sign])));
}

// Two distances to fixed centers define the intersection of two circles.
// Resolve this directly so tangent or collinear starting positions also work.
function sketchAdjustFixedCenterDistances(point,links,components,tolerance){
  const [a,r]=links[0];
  const second=links.find(([center])=>center[0]!==a[0] || center[1]!==a[1]);
  if(!second)return false;
  const [b,s]=second;
  const groups=components.map(axis=>axis.get(point) ?? {points:[point],fixed:false});
  if(groups.every(group=>group.fixed))return false;
  const dx=b[0]-a[0], dy=b[1]-a[1], length=Math.hypot(dx,dy);
  if(!length || length>r+s+tolerance || length<Math.abs(r-s)-tolerance)return false;
  const u=dx/length, v=dy/length;
  const along=(length*length+(r-s)*(r+s))/(2*length);
  const height=Math.sqrt(Math.max(0,(r-along)*(r+along)));
  const side=(point[1]-a[1])*u-(point[0]-a[0])*v<0?-1:1;
  for(const sign of [side,-side]){
    const target=[a[0]+u*along-v*height*sign,a[1]+v*along+u*height*sign];
    if(groups.some((group,i)=>group.fixed && Math.abs(target[i]-point[i])>tolerance))continue;
    const shifts=target.map((coordinate,i)=>groups[i].fixed?0:coordinate-point[i]);
    if(links.some(([center,value])=>Math.abs(Math.hypot(
      point[0]+shifts[0]-center[0],point[1]+shifts[1]-center[1])-value)>tolerance))continue;
    if(groups.some((group,i)=>group.points.some(p=>Math.abs(p[i]+shifts[i])>10000)))continue;
    groups.forEach((group,i)=>group.points.forEach(p=>{p[i]+=shifts[i];}));
    return true;
  }
  return false;
}

function sketchSolveNonlinearConstraints(curves,angles,components,tolerance,distances){
  const pair=angle=>sketchAngleGeometry(curves,angle,{contour:angle.otherContour,vertex:angle.otherVertex});
  const agrees=(geometry,angle)=>geometry && geometry.side===angle.side && Math.abs(geometry.value-angle.value)<=tolerance;
  const conflict='Не удалось согласовать угловое ограничение с другими связями эскиза.';
  const unique=new Set();
  for(const angle of angles){
    const key=[[angle.contour,angle.vertex].join(','),[angle.otherContour,angle.otherVertex].join(',')].sort().join(';');
    if(unique.has(key))return 'Угловое ограничение повторяется.';
    unique.add(key);
  }
  const axisZero=1e-12;

  // Move one endpoint and its entire free component on each axis. A driven
  // coordinate may determine the length; otherwise retain the current length.
  function rotate(a,b,c,d,degrees){
    const u=[b[0]-a[0],b[1]-a[1]], length=Math.hypot(...u);
    const radians=degrees*Math.PI/180, cos=Math.cos(radians), sin=Math.sin(radians);
    const direction=[(u[0]*cos-u[1]*sin)/length,(u[0]*sin+u[1]*cos)/length];
    const groups=components.map(axis=>axis.get(d) ?? {points:[d],fixed:false});
    const free=groups.map(group=>!group.fixed && ![a,b,c].some(point=>group.points.includes(point)));
    let required=null;
    for(let i=0;i<2;i++){
      if(free[i])continue;
      if(Math.abs(direction[i])<=axisZero){
        if(Math.abs(d[i]-c[i])>tolerance)return false;
      }else{
        const candidate=(d[i]-c[i])/direction[i];
        if(!(candidate>0) || (required!==null && Math.abs(d[i]-c[i]-required*direction[i])>tolerance))
          return false;
        required=candidate;
      }
    }
    const size=required??Math.hypot(d[0]-c[0],d[1]-c[1]);
    const changes=direction.map((value,i)=>free[i] ? c[i]+size*value-d[i] : 0);
    const delta=changes.map((change,i)=>d[i]+change-c[i]);
    if(Math.abs(Math.atan2(direction[0]*delta[1]-direction[1]*delta[0],
                           direction[0]*delta[0]+direction[1]*delta[1]))*180/Math.PI>tolerance)return false;
    if(groups.some((group,i)=>group.points.some(point=>Math.abs(point[i]+changes[i])>10000)))return false;
    for(let i=0;i<2;i++)for(const point of groups[i].points)point[i]+=changes[i];
    return true;
  }

  const distanceAgrees=([a,b,value])=>Math.abs(Math.hypot(b[0]-a[0],b[1]-a[1])-value)<=tolerance;
  const fixedLinks=new Map();
  function addFixedLink(point,center,value){
    if(components.every(axis=>axis.get(center)?.fixed)){
      if(!fixedLinks.has(point))fixedLinks.set(point,[]);
      fixedLinks.get(point).push([center,value]);
    }
  }
  for(const [a,b,value] of distances){
    addFixedLink(a,b,value);
    addFixedLink(b,a,value);
  }
  for(let pass=0;pass<(distances.length?64:8);pass++){
    let changed=false;
    for(const angle of angles){
      const shape=pair(angle);
      if(!shape || !Number.isFinite(angle.value) || angle.value<=0 || angle.value>=180 ||
         ![1,-1].includes(angle.side))return 'Укажите две прямые стороны и угол между 0° и 180°.';
      if(agrees(shape,angle))continue;
      const {a,b,c,d}=shape, degrees=angle.side*angle.value;
      if(rotate(a,b,c,d,degrees) || rotate(c,d,a,b,-degrees))changed=true;
    }
    for(const [point,links] of fixedLinks){
      if(links.length>=2 && links.some(([center,value])=>!distanceAgrees([point,center,value])) &&
         sketchAdjustFixedCenterDistances(point,links,components,tolerance))changed=true;
    }
    for(const distance of distances){
      if(!distanceAgrees(distance) && sketchAdjustPointDistance(...distance,components))changed=true;
    }
    if(angles.every(angle=>agrees(pair(angle),angle)) && distances.every(distanceAgrees))return '';
    if(!changed)break;
  }
  return distances.every(distanceAgrees) ? conflict : 'Не удалось согласовать расстояние между точками с другими связями эскиза.';
}

function sketchSolveConstraints(curves,constraints,anchor=null){
  const tolerance=1e-7;
  const solved=curves.map(curve=>curve.kind==='circle' ? {...curve,center:curve.center.slice()} :
    {...curve,points:curve.points.map(p=>p.slice())});
  const vertices=solved.map(curve=>curve.kind==='circle' ? [curve.center] : curve.points);
  const position=(c,v)=>Number.isInteger(c) && Number.isInteger(v) && vertices[c]?.[v];
  const anchorPoint=anchor && position(anchor.contour,anchor.vertex);
  if(anchor && (!anchorPoint || !Array.isArray(anchor.point) || anchor.point.length!==2 ||
     !anchor.point.every(x=>Number.isFinite(x) && Math.abs(x)<=10000)))return {error:'Проверьте координаты выбранной точки.'};
  const angles=constraints.filter(c=>c.kind==='angle');
  const distances=[], pairs=new Set();
  for(const c of constraints){
    if(c.kind!=='pointDistance')continue;
    const a=position(c.contour,c.vertex), b=position(c.otherContour,c.otherVertex);
    if(!a || !b || a===b)return {error:'Укажите две разные точки эскиза.'};
    if(!Number.isFinite(c.value) || c.value<=0 || c.value>20000*Math.SQRT2)
      return {error:'Укажите допустимое положительное расстояние между точками в миллиметрах.'};
    const key=[`${c.contour},${c.vertex}`,`${c.otherContour},${c.otherVertex}`].sort().join(';');
    if(pairs.has(key))return {error:'Ограничение расстояния между точками повторяется.'};
    pairs.add(key);
    distances.push([a,b,c.value]);
  }
  const components=[new Map(),new Map()];
  for(let axis=0;axis<2;axis++){
    const graph=new Map(), fixed=new Map();
    function node(p){
      if(!graph.has(p))graph.set(p,[]);
      return graph.get(p);
    }
    for(const c of constraints){
      if(c.kind==='angle' || c.kind==='pointDistance')continue;
      const start=position(c.contour,c.vertex);
      if(!start)return {error:'Точка ограничения отсутствует в эскизе.'};
      if(c.kind==='fixed'){
        const value=c.value?.[axis];
        if(!Number.isFinite(value) || (fixed.has(start) && Math.abs(fixed.get(start)-value)>tolerance))
          return {error:'Фиксированные координаты точки противоречат друг другу.'};
        fixed.set(start,value);
        node(start);
        continue;
      }
      const curve=solved[c.contour], next=vertices[c.contour][(c.vertex+1)%vertices[c.contour].length];
      if(curve.kind!=='path' || curve.bulges?.[c.vertex] || next===start)
        return {error:'Выберите прямую сторону контура.'};
      const alongU=c.kind==='vertical' || c.kind==='distanceU';
      if(!alongU && !['horizontal','distanceV'].includes(c.kind))return {error:'Неизвестный тип ограничения.'};
      if(axis!==(alongU?0:1))continue;
      const delta=c.kind.startsWith('distance') ? c.value : 0;
      if(!Number.isFinite(delta))return {error:'Укажите расстояние в миллиметрах.'};
      node(start).push([next,delta]);
      node(next).push([start,-delta]);
    }
    if(anchorPoint)node(anchorPoint);
    const visited=new Set();
    for(const root of graph.keys()){
      if(visited.has(root))continue;
      const offsets=new Map([[root,0]]), queue=[root];
      let fixedOrigin=null;
      for(let i=0;i<queue.length;i++){
        const point=queue[i], offset=offsets.get(point);
        visited.add(point);
        if(fixed.has(point)){
          const value=fixed.get(point)-offset;
          if(fixedOrigin!==null && Math.abs(fixedOrigin-value)>tolerance)
            return {error:'Расстояние несовместимо с фиксированными точками.'};
          fixedOrigin=value;
        }
        for(const [next,delta] of graph.get(point)){
          const value=offset+delta;
          if(!offsets.has(next)){offsets.set(next,value);queue.push(next);}
          else if(Math.abs(offsets.get(next)-value)>tolerance)return {error:'Ограничения сторон противоречат друг другу.'};
        }
      }
      const anchored=offsets.has(anchorPoint);
      const origin=fixedOrigin ?? (anchored ? anchor.point[axis]-offsets.get(anchorPoint) : root[axis]);
      const component={points:queue,fixed:fixedOrigin!==null || anchored};
      for(const [point,offset] of offsets){
        components[axis].set(point,component);
        const value=origin+offset;
        if(!Number.isFinite(value) || Math.abs(value)>10000)return {error:'Ограничения выводят контур за пределы координат эскиза.'};
        point[axis]=value;
      }
    }
  }
  const error=sketchSolveNonlinearConstraints(solved,angles,components,tolerance,distances);
  return error ? {error} : {curves:solved};
}

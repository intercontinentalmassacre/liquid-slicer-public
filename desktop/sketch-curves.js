// A bulge is tan(signed sweep / 4) on the edge leaving a path vertex.
function sketchArcBulge(start,via,end){
  const ax=via[0]-start[0], ay=via[1]-start[1], bx=end[0]-via[0], by=end[1]-via[1];
  const cross=ax*by-ay*bx, dot=ax*bx+ay*by;
  if(Math.abs(cross)<=8*Number.EPSILON*(Math.abs(ax*by)+Math.abs(ay*bx)))return null;
  const bulge=Math.tan(Math.atan2(cross,dot)/2);
  return Number.isFinite(bulge) ? bulge : null;
}

function sketchCurveHandles(curve){
  if(curve.kind==='circle'){
    const [x,y]=curve.center;
    return [curve.center,[x+curve.radius,y]];
  }
  return curve.points;
}

// Both tools emit ordinary editable path segments in local sketch coordinates.
function sketchToolContour(tool,picks,point){
  const valid=p=>Array.isArray(p) && p.length===2 && p.every(v=>Number.isFinite(v) && Math.abs(v)<=10000);
  if(!valid(point) || !Array.isArray(picks) || !picks.every(valid))return null;
  const [a,b]=picks;
  if(tool==='rectangle' && picks.length===1){
    if(a[0]===point[0] || a[1]===point[1])return null;
    return {kind:'path',points:[a.slice(),[point[0],a[1]],point.slice(),[a[0],point[1]]],
      bulges:[0,0,0,0],closed:true};
  }
  if(tool!=='slot' || picks.length!==2)return null;
  const dx=b[0]-a[0], dy=b[1]-a[1], length=Math.hypot(dx,dy);
  if(!length)return null;
  const nx=-dy/length, ny=dx/length;
  const radius=Math.abs((point[0]-a[0])*nx+(point[1]-a[1])*ny);
  if(radius<=Number.EPSILON*Math.max(1,length,Math.hypot(point[0]-a[0],point[1]-a[1])) ||
     [a,b].some(p=>p.some(v=>Math.abs(v)+radius>10000)))return null;
  const offset=(p,side)=>[p[0]+side*radius*nx,p[1]+side*radius*ny];
  return {kind:'path',points:[offset(a,-1),offset(b,-1),offset(b,1),offset(a,1)],
    bulges:[0,1,0,1],closed:true};
}

function sketchCurveRing(curve,closed=true){
  // Match the resolution used to build the print mesh, including its quadrant vertices.
  const fullSteps=r=>Math.min(2048,Math.max(96,4*Math.ceil(Math.PI/(8*Math.asin(Math.sqrt(Math.min(1,.01/r)))))));
  const tau=Math.PI*2;
  if(curve.kind==='circle'){
    const {center:[x,y],radius}=curve;
    if(!(Number.isFinite(radius) && radius>0))return [];
    const count=fullSteps(radius);
    return Array.from({length:count},(_,i)=>[x+radius*Math.cos(tau*i/count),y+radius*Math.sin(tau*i/count)]);
  }
  const {points,bulges}=curve, outline=[];
  for(let i=0;i<points.length;i++){
    const start=points[i], end=points[(i+1)%points.length], b=bulges?.[i] ?? 0;
    outline.push(start);
    if(!b || (!closed && i===points.length-1))continue;
    const dx=end[0]-start[0], dy=end[1]-start[1], chord=Math.hypot(dx,dy);
    if(!chord || !Number.isFinite(b))return [];
    const radius=chord*(Math.abs(b)+1/Math.abs(b))/4, sweep=4*Math.atan(b);
    const count=Math.max(2,Math.ceil(fullSteps(radius)*Math.abs(sweep)/tau));
    if(outline.length+count-1>8192)return [];
    const h=(1/b-b)/4;
    const rx=-dx/2+dy*h, ry=-dy/2-dx*h;
    for(let j=1;j<count;j++){
      const angle=sweep*j/count, cosMinusOne=-2*Math.sin(angle/2)**2, sin=Math.sin(angle);
      outline.push([start[0]+rx*cosMinusOne-ry*sin,start[1]+ry*cosMinusOne+rx*sin]);
    }
  }
  return outline.length<=8192 ? outline : [];
}

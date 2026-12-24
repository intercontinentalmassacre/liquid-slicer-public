// Rotate around a build-plate axis, then express the result in the backend's XYZ fields.
function rotatePlateAxis(angles, axis, radians){
  if(!radians)return angles.slice();
  const m=rotationBasis(angles), a=(axis+1)%3, b=(axis+2)%3;
  const c=Math.cos(radians), s=Math.sin(radians);
  for(let k=0;k<3;k++){
    const u=m[a][k], v=m[b][k];
    m[a][k]=c*u-s*v;
    m[b][k]=s*u+c*v;
  }
  const cy=Math.hypot(m[0][0],m[1][0]);
  const y=Math.atan2(-m[2][0],cy);
  let x,z;
  if(cy>1e-8){
    x=Math.atan2(m[2][1],m[2][2]); z=Math.atan2(m[1][0],m[0][0]);
  }else{
    x=angles[0]*Math.PI/180;
    z=Math.atan2(-m[0][1],m[1][1])+Math.sign(y)*x;
  }
  // Equivalent Euler triples exist. Keep the numeric fields close to their starting values.
  const near=triple=>triple.map((v,i)=>{
    const deg=v*180/Math.PI;
    return deg+360*Math.round((angles[i]-deg)/360);
  });
  const first=near([x,y,z]), second=near([x+Math.PI,Math.PI-y,z+Math.PI]);
  const distance=triple=>Math.hypot(...triple.map((v,i)=>v-angles[i]));
  return distance(first)<=distance(second)?first:second;
}

function rotationGizmo(group){
  const groups=Array.from(group.children);
  const steps=64, step=2*Math.PI/steps;
  let rings=[], origin=[0,0], highlighted=null;
  function highlight(axis){
    highlighted=axis;
    groups.forEach((g,i)=>g.classList.toggle('highlight',axis===i));
    if(axis!==null)group.append(groups[axis]);
  }
  function draw(project,center,partSize,shapes){
    const o=project(center);
    origin=o;
    const basis=[0,1,2].map(i=>{
      const unit=center.slice();unit[i]++;
      return project(unit).map((v,k)=>v-o[k]);
    });
    const pxPerMm=Math.hypot(...basis.map(v=>v[0]));
    const radius=Math.max(70,Math.min(165,Math.hypot(...partSize)*pxPerMm*.52));
    const labels=[];
    rings=groups.map((g,axis)=>{
      const r=radius+axis*7;
      const units=[basis[(axis+1)%3],basis[(axis+2)%3]];
      const [u,v]=units.map(dir=>[r*dir[0]/pxPerMm,r*dir[1]/pxPerMm,r*dir[2]]);
      g.classList.toggle('face-on',Math.hypot(u[2],v[2])<.02*r);
      const start=Math.atan2(-u[2],v[2]);
      function point(t){return u.map((n,i)=>n*Math.cos(t)+v[i]*Math.sin(t));}
      const points=Array.from({length:steps+1},(_,i)=>point(start+i*step));
      const path=arc=>'M'+arc.map(p=>p[0].toFixed(2)+' '+p[1].toFixed(2)).join(' L');
      if(!shapes)g.querySelector('.near').setAttribute('d',path(points.slice(0,steps/2+1)));
      if(!shapes)g.querySelector('.far').setAttribute('d',path(points.slice(steps/2)));
      // Choose an outward-facing label, away from previously placed letters.
      let best=-Infinity, label;
      for(let j=1;j<steps/2;j++){
        const [x,y,z]=points[j], length=Math.hypot(x,y);
        if(length<1)continue;
        const xy=[x+x*13/length,y+y*13/length];
        const clearance=Math.min(45,...labels.map(p=>Math.hypot(p[0]-xy[0],p[1]-xy[1])));
        const score=length+.18*z+clearance;
        if(score>best){best=score;label={xy,theta:start+j*step};}
      }
      labels.push(label.xy);
      if(shapes)shapes.push({kind:'ring',origin:o.slice(0,2),points,
        label:label.xy,axis,faceOn:Math.hypot(u[2],v[2])<.02*r,selected:g.classList.contains('selected'),hit:'ring'+axis});
      const text=g.querySelector('text');
      text.setAttribute('x',label.xy[0]);text.setAttribute('y',label.xy[1]);
      return {axis,u,v,r,start,points,label};
    });
  }
  function pick(at,axis=null){
    const x=at[0]-origin[0], y=at[1]-origin[1];
    const hits=[];
    for(const ring of rings){
      if(axis!==null && ring.axis!==axis)continue;
      const label=ring.label;
      if(Math.hypot(label.xy[0]-x,label.xy[1]-y)<=8)return {ring,theta:label.theta};
      for(let j=0;j<steps;j++){
        const a=ring.points[j], b=ring.points[j+1], dx=b[0]-a[0], dy=b[1]-a[1];
        const t=Math.max(0,Math.min(1,((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy || 1)));
        const distance=Math.hypot(x-a[0]-dx*t,y-a[1]-dy*t);
        if(distance<=8)hits.push({ring,distance,depth:a[2]+(b[2]-a[2])*t,theta:ring.start+(j+t)*step});
      }
    }
    if(!hits.length)return null;
    const nearest=Math.min(...hits.map(h=>h.distance));
    return hits.filter(h=>h.distance<=nearest+.6).reduce((a,b)=>a.depth>b.depth?a:b);
  }
  function select(axis){
    groups.forEach((g,i)=>g.classList.toggle('selected',axis===i));
  }
  return {draw,pick,highlight,select,get origin(){return origin;},get highlighted(){return highlighted;}};
}

function ringDragAngle(g,at){
  const {u,v,r}=g.ring, det=u[0]*v[1]-u[1]*v[0];
  if(Math.abs(det)<.12*r*r){
    // Edge-on ellipses collapse to a line. Drag along its visible tangent.
    const t=g.startTheta;
    let tx=-u[0]*Math.sin(t)+v[0]*Math.cos(t);
    let ty=-u[1]*Math.sin(t)+v[1]*Math.cos(t);
    if(Math.hypot(tx,ty)<1){
      // At a projected tip the tangent vanishes. Use the long diameter.
      [tx,ty]=Math.hypot(u[0],u[1])>Math.hypot(v[0],v[1]) ? u : v;
    }
    return ((at[0]-g.at[0])*tx+(at[1]-g.at[1])*ty)/(Math.hypot(tx,ty)*r);
  }
  const x=at[0]-g.origin[0], y=at[1]-g.origin[1];
  // Invert the screen projection of the two vectors spanning this ring.
  const cos=(x*v[1]-y*v[0])/det, sin=(u[0]*y-u[1]*x)/det;
  if(Math.hypot(cos,sin)<.05)return g.angle;
  const theta=Math.atan2(sin,cos);
  const delta=theta-g.lastTheta;
  g.angle+=Math.atan2(Math.sin(delta),Math.cos(delta));
  g.lastTheta=theta;
  return g.angle;
}

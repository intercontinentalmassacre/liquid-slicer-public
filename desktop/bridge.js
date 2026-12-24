const desktopHandlers=[];
window.liquidReceive=m=>{
  if(m.parts)viewer.rememberWorldView();
  desktopHandlers.forEach(handler=>handler(m));
};
window.liquidDesktop = {
  postMessage(message) { window.webkit.messageHandlers.liquid.postMessage(JSON.stringify(message)); },
  onMessage(receive) { desktopHandlers.push(receive); },
};

// Workbench colors follow the shell while model and support colors retain their meaning.
window.applyGtkTheme=({dark,colors,family,points})=>{
  const root=document.documentElement;
  root.dataset.appearance=dark?'dark':'light';
  for(const [token,color] of Object.entries(colors))root.style.setProperty('--'+token,color);
  if(family)root.style.setProperty('--font-family',JSON.stringify(family));
  if(points>0)root.style.setProperty('--font-size',points+'pt');
  viewer.refreshView();
};

// Draw only grid levels that are far enough apart in screen space. X and Y
// can have very different apparent spacing when looking across the plate.
function drawBedGrid(ctx, project, axes, size, z, px, w, h, light){
  const [right,up,eye]=axes, facing=eye[2];
  if(facing<=.015)return;
  const origin=project([0,0,z]);
  const gridColor=light?'#536571':'#9fb3bf';
  ctx.strokeStyle=gridColor;
  for(let axis=0;axis<2;axis++){
    const other=1-axis,dx=right[other],dy=-up[other];
    // Normal to this family of parallel lines, in world units per screen pixel.
    const sign=axis===0?-1:1;
    const nx=sign*dy/(px*facing),ny=-sign*dx/(px*facing);
    const spacing=1/Math.hypot(nx,ny);
    const mid=nx*(w/2-origin[0])+ny*(h/2-origin[1]);
    const reach=(Math.abs(nx)*w+Math.abs(ny)*h)/2;
    const half=size[axis]/2,low=Math.max(-half,mid-reach),high=Math.min(half,mid+reach);
    if(low>high)continue;
    const decade=10**Math.floor(Math.log10(6/spacing));
    const levels=[decade,5*decade,10*decade,50*decade,100*decade];
    for(let level=0;level<levels.length;level++){
      const step=levels[level],gap=step*spacing;
      if(gap<=6)continue;
      const fade=Math.min(1,(gap-6)/13),weight=Math.min(1,(gap-6)/50);
      ctx.globalAlpha=(.12+.21*weight)*fade*Math.min(1,(facing-.015)/.12);
      ctx.lineWidth=.7+.3*weight;ctx.beginPath();
      const skip=level+1<levels.length ? Math.round(levels[level+1]/step) : 0;
      for(let k=Math.ceil(low/step);k<=Math.floor(high/step);k++){
        if(skip && k%skip===0)continue;
        const value=k*step,extent=size[other]/2;
        const a=axis===0?project([value,-extent,z]):project([-extent,value,z]);
        const b=axis===0?project([value,extent,z]):project([extent,value,z]);
        ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);
      }
      ctx.stroke();
    }
  }
  ctx.globalAlpha=1;
}

function screenScaleMm(pixelsPerMm){
  const target=84/pixelsPerMm,decade=10**Math.floor(Math.log10(target));
  const n=target/decade;
  return (n>=5?5:n>=2?2:1)*decade;
}

// Reuse the soft footprint while the camera moves. Its inner rectangle maps to the plate.
let bedFootprint;
function drawBedFootprint(ctx,points,opacity){
  if(!bedFootprint){
    bedFootprint=document.createElement('canvas');
    bedFootprint.width=256;bedFootprint.height=160;
    const mask=bedFootprint.getContext('2d');
    // Cast from outside the texture so the projected shadow has no hard duplicate edge.
    mask.shadowColor='#19252f';mask.shadowBlur=13;mask.shadowOffsetX=256;
    mask.fillRect(24-256,24,208,112);
  }
  const [a,b,,d]=points;
  ctx.save();ctx.globalAlpha=opacity;
  ctx.transform((b[0]-a[0])/208,(b[1]-a[1])/208,(d[0]-a[0])/112,(d[1]-a[1])/112,a[0],a[1]);
  ctx.drawImage(bedFootprint,-24,-24);ctx.restore();
}

// The plate uses the model camera's projection and physical millimetres.
function drawLiquidBed(canvas, project, axes, size, floor, pixelsPerMm, drawShadow, clear=true) {
  const ctx=canvas.getContext('2d'),rect=canvas.getBoundingClientRect();
  const w=Math.max(1,rect.width),h=Math.max(1,rect.height);
  ctx.setTransform(canvas.width/w,0,0,canvas.height/h,0,0);
  if(clear)ctx.clearRect(0,0,w,h);
  const [hx,hy]=size.map(s=>s/2);
  const light=document.documentElement.dataset.appearance==='light';
  const corners=[[-hx,-hy],[hx,-hy],[hx,hy],[-hx,hy]];
  const top=corners.map(([x,y])=>project([x,y,floor]));
  const base=corners.map(([x,y])=>project([x,y,floor-1.6]));
  function trace(points){
    ctx.beginPath();ctx.moveTo(points[0][0],points[0][1]);
    for(let i=1;i<points.length;i++)ctx.lineTo(points[i][0],points[i][1]);
    ctx.closePath();
  }
  const eye=axes[2];
  const above=eye[2]>=0;
  if(eye[2]>.015){
    const footprint=corners.map(([x,y])=>project([x+1.5,y+1,floor-3]));
    drawBedFootprint(ctx,footprint,(light ? .29 : .65)*Math.min(1,eye[2]*5));
  }
  for(let i=0;i<4;i++){
    const j=(i+1)%4;
    const nx=corners[j][1]-corners[i][1],ny=corners[i][0]-corners[j][0];
    if(nx*eye[0]+ny*eye[1]<=0)continue;
    const color=nx!==0?(light?'#8a99a1':'#323e47'):(light?'#72818a':'#26323a');
    trace([top[i],top[j],base[j],base[i]]);ctx.fillStyle=color;ctx.fill();
  }
  const rim=above?top:base;
  const finish=ctx.createLinearGradient(rim[3][0],rim[3][1],rim[1][0],rim[1][1]);
  finish.addColorStop(0,light?'#e1e8ea':'#46555e');
  finish.addColorStop(1,light?'#b6c2c7':'#303b43');
  trace(rim);ctx.fillStyle=above?finish:(light?'#a9b5ba':'#343e45');ctx.fill();
  ctx.save();ctx.clip();
  if(document.documentElement.dataset.bedGrid!=='off')drawBedGrid(ctx,project,axes,size,floor,pixelsPerMm,w,h,light);
  if(above && drawShadow)drawShadow(ctx,light);
  ctx.restore();
  // The clip and the shadow callback can change the current path.
  trace(rim);ctx.lineWidth=1;ctx.strokeStyle=light?'#8b9ca5':'#768995';ctx.stroke();
}

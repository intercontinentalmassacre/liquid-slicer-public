// CPU equivalent of the studio-light fragment shader. Reuse out in the rasterizer.
const inverseKeyLength=1/Math.hypot(.6,.7,.4);
const inverseFillLength=1/Math.hypot(.8,.1,.6);
const inverseHalfLength=1/Math.hypot(.6,.7,1.4);
function resinTableHalf(tableLight){
  const hx=tableLight[0],hy=tableLight[1],hz=tableLight[2]+1;
  const inverse=1/Math.max(Math.hypot(hx,hy,hz),1e-8);
  return [hx*inverse,hy*inverse,hz*inverse];
}
function resinLighting(nx,ny,nz,out,tableLight=null,tableHalf=null) {
  const inverse=1/(Math.sqrt(nx*nx+ny*ny+nz*nz)||1);nx*=inverse;ny*=inverse;nz*=inverse;
  const key=(-.6*nx+.7*ny+.4*nz)*inverseKeyLength;
  const fill=(.8*nx-.1*ny+.6*nz)*inverseFillLength;
  const half=Math.max(0,(-.6*nx+.7*ny+1.4*nz)*inverseHalfLength);
  const h2=half*half,h4=h2*h2,h8=h4*h4,grazing=1-Math.max(0,nz);
  // A tall softbox on the right picks up curved walls and bevels.
  const across=.8*nx-.6*nz,vertical=ny-.22;
  const band=Math.max(0,1-7*across*across-1.15*vertical*vertical);
  out[0]=.43+.42*Math.max(0,(key+.25)*.8)+.11*Math.max(0,(fill+.5)/1.5)+.05*(ny*.5+.5);
  out[1]=255*(.115*h8+.16*band*band*Math.max(0,.6*nx+.8*nz)
    +.052*grazing*grazing*grazing*(.35+.65*Math.max(0,key)));
  if(tableLight){
    const detail=Math.max(0,nx*tableLight[0]+ny*tableLight[1]+nz*tableLight[2]);
    const half=Math.max(0,nx*tableHalf[0]+ny*tableHalf[1]+nz*tableHalf[2]);
    const h2=half*half,h4=h2*h2,h8=h4*h4;
    out[0]+=.09*detail;
    out[1]+=255*.025*h8*h2;
  }
  return out;
}
// Composite a tinted body, a grazing reflection and the two studio panels.
// ImageData takes straight color. WebGL writes the same weights premultiplied.
function clearResinLighting(nx,ny,nz,out,tableLight,tableHalf,opacity){
  const inv=1/(Math.sqrt(nx*nx+ny*ny+nz*nz)||1);
  nx*=inv;ny*=inv;nz*=inv;
  const grazing=1-Math.max(0,nz),g2=grazing*grazing;
  const fresnel=.04+.90*g2*g2*grazing;
  const across=.8*nx-.6*nz;
  const strip=Math.max(0,1-24*across*across-1.6*(ny-.22)*(ny-.22));
  const h=Math.max(0,nx*tableHalf[0]+ny*tableHalf[1]+nz*tableHalf[2]);
  const h2=h*h,h4=h2*h2,h8=h4*h4,h16=h8*h8;
  const panel=Math.max(.91*strip*strip*Math.max(0,.6*nx+.8*nz),.86*h16*h16);
  const reflection=fresnel+(1-fresnel)*panel;
  const body=(1-reflection)*opacity*(.70+.86*g2);
  const alpha=reflection+body;
  const sky=.10+.66*Math.min(1,Math.max(0,.48+1.5*ny*nz));
  out[0]=body*(.70+.22*Math.max(0,nx*tableLight[0]+ny*tableLight[1]+nz*tableLight[2]))/alpha;
  out[1]=255*(fresnel*sky+(1-fresnel)*panel)/alpha;
  out[2]=alpha;
}
const cavityWidthMm=.9;
// Copy only the visible typed-array ranges: bridge payloads can be subarrays,
// and the original vertex/index buffers remain owned by picking and slicing.
function startCavityWorker(xyz,faces,topology,done){
  let worker,url,stopped=false;
  function stop(){
    if(stopped)return;
    stopped=true;
    if(worker){worker.onmessage=worker.onerror=worker.onmessageerror=null;worker.terminate();}
    if(url)URL.revokeObjectURL(url);
  }
  function finish(field,failed=false){if(stopped)return;stop();done(field,failed);}
  try{
    const source=document.getElementById('surface-cavity-source')?.textContent;
    if(!source)throw Error('Missing cavity worker source');
    url=URL.createObjectURL(new Blob([source,`
      self.onmessage=({data})=>{
        try{
          const field=cavityField(data.xyz,data.faces,data.width,data.topology);
          self.postMessage(field,field?[field.buffer]:[]);
        }catch(error){self.postMessage({error:true});}
      };`],{type:'text/javascript'}));
    worker=new Worker(url);
    worker.onmessage=event=>{
      const field=event.data;
      if(field===null || field instanceof Float32Array && field.length===faces.length*3)finish(field);
      else finish(null,true);
    };
    worker.onerror=event=>{event.preventDefault();finish(null,true);};
    worker.onmessageerror=()=>finish(null,true);
    const vertices=xyz.slice(),indices=faces.slice();
    // Smooth normals are already computed. Only the worker still needs the
    // per-face normals and connectivity; hand off those two scratch buffers.
    worker.postMessage({xyz:vertices,faces:indices,topology,width:cavityWidthMm},
      [vertices.buffer,indices.buffer,topology.normals.buffer,topology.twins.buffer]);
  }catch(error){finish(null,true);}
  return stop;
}
// Collect closed contours at the exact sampling plane, using the slicer's half-open edge rule.
function meshSectionPath(xyz,faces,start,end,z){
  const path=new Path2D(),edges=new Map();
  for(let f=start;f<end;f+=3){
    const a=faces[f]*3,b=faces[f+1]*3,c=faces[f+2]*3;
    if((xyz[a+2]>z)===(xyz[b+2]>z) && (xyz[a+2]>z)===(xyz[c+2]>z))continue;
    const hits=[];
    for(let k=0;k<3;k++){
      const i=faces[f+k]*3,j=faces[f+(k+1)%3]*3;
      if((xyz[i+2]>z)===(xyz[j+2]>z))continue;
      const [lo,hi]=xyz[i+2]<xyz[j+2]?[i,j]:[j,i];
      const t=(z-xyz[lo+2])/(xyz[hi+2]-xyz[lo+2]);
      hits[Number(xyz[i+2]>z)]=[xyz[lo]+t*(xyz[hi]-xyz[lo]),xyz[lo+1]+t*(xyz[hi+1]-xyz[lo+1])];
    }
    const [from,to]=hits,key=from.toString();
    if(key===to.toString())continue;
    if(!edges.has(key))edges.set(key,[]);
    edges.get(key).push(to);
  }
  // Preserve winding for holes. Leave open contours unfilled.
  while(edges.size){
    const first=edges.keys().next().value,points=[];
    let key=first;
    do{
      const next=edges.get(key);
      if(!next)break;
      const point=next.pop();if(!next.length)edges.delete(key);
      points.push(point);key=point.toString();
    }while(key!==first);
    if(key!==first || points.length<3)continue;
    path.moveTo(...points[0]);
    for(let i=1;i<points.length;i++)path.lineTo(...points[i]);
    path.closePath();
  }
  return path;
}
// The first mesh retains its vertex and face indices for picking and editing.
function appendRenderMesh(v,f,extraV,extraF){
  const xyz=new Float32Array(v.length+extraV.length),faces=new Uint32Array(f.length+extraF.length);
  xyz.set(v);xyz.set(extraV,v.length);faces.set(f);
  for(let i=0;i<extraF.length;i++)faces[f.length+i]=extraF[i]+v.length/3;
  return {xyz,faces};
}
const subtractSceneVectors=(a,b)=>Array.from(a,(v,i)=>v-b[i]);
const sceneCross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const sceneDot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];

// Bound the per-frame SVG payload for dense meshes while preserving full picking.
function repairWirePath(corners,faces,p,width,height,limit=2500,minLength=1){
  const cells=new Set(),commands=[];
  const stride=Math.max(1,Math.ceil(corners.length/(limit*4)));
  for(let i=0;i<corners.length;i+=stride){
    const corner=corners[i];
    const a=faces[corner]*3,b=faces[corner%3===2?corner-2:corner+1]*3;
    const ax=p[a],ay=p[a+1],bx=p[b],by=p[b+1];
    if(Math.max(ax,bx)<0 || Math.min(ax,bx)>width || Math.max(ay,by)<0 || Math.min(ay,by)>height || Math.hypot(bx-ax,by-ay)<minLength)continue;
    const cell=Math.floor((ax+bx)/12)+','+Math.floor((ay+by)/12);
    if(corners.length>limit && cells.has(cell))continue;
    cells.add(cell);commands.push('M'+ax.toFixed(1)+' '+ay.toFixed(1)+'L'+bx.toFixed(1)+' '+by.toFixed(1));
    if(commands.length>=limit)break;
  }
  return commands.join('');
}

function repairBoundaryCorners(faces,part){
  const first=part.first*3,end=part.end*3,base=part.vertex;
  const heads=new Int32Array(part.vertexCount).fill(-1),next=new Int32Array(end-first);
  const counts=new Uint8Array(part.vertexCount),corners=[];
  const endVertex=corner=>faces[corner%3===2?corner-2:corner+1];
  const highVertex=corner=>Math.max(faces[corner],endVertex(corner))-base;
  for(let corner=first;corner<end;corner++){
    const a=faces[corner],b=endVertex(corner);
    if(a===b)continue;
    const low=Math.min(a,b)-base;
    next[corner-first]=heads[low];heads[low]=corner;
  }
  for(const head of heads){
    for(let i=head;i!==-1;i=next[i-first]){
      const high=highVertex(i);
      if(counts[high]<2)counts[high]++;
    }
    for(let i=head;i!==-1;i=next[i-first])
      if(counts[highVertex(i)]===1)corners.push(i);
    for(let i=head;i!==-1;i=next[i-first])counts[highVertex(i)]=0;
  }
  return corners;
}

function pickRepairBoundary(corners,faces,p,x,y,occluded){
  let best=null, nearest=9, ambiguous=false;
  for(const corner of corners){
    const a=faces[corner]*3,b=faces[corner%3===2?corner-2:corner+1]*3;
    const dx=p[b]-p[a],dy=p[b+1]-p[a+1],length=dx*dx+dy*dy;
    if(length<1)continue;
    const t=Math.max(0,Math.min(1,((x-p[a])*dx+(y-p[a+1])*dy)/length));
    const px=p[a]+t*dx,py=p[a+1]+t*dy,dist=Math.hypot(x-px,y-py);
    if(dist>Math.min(9,nearest+.75) || occluded(px,py,p[a+2]+t*(p[b+2]-p[a+2]),corner))continue;
    if(best===null || dist<nearest-.75){
      best=corner;nearest=dist;ambiguous=false;
    }else{
      nearest=Math.min(nearest,dist);ambiguous=true;
    }
  }
  return ambiguous ? null : best;
}

// Larger projected triangles occupy coarser cells, keeping the index bounded
// even when zoomed in. Contact selection uses the nearest visible depth.
function projectedDepth(p,faces){
  const levels=[];
  const vertex=(corner)=>faces ? faces[corner]*3 : corner*3;
  for(let f=0;f<(faces?.length??p.length/3);f+=3){
    const a=vertex(f),b=vertex(f+1),c=vertex(f+2);
    if(a===b || b===c || a===c)continue;
    const left=Math.min(p[a],p[b],p[c]),right=Math.max(p[a],p[b],p[c]);
    const top=Math.min(p[a+1],p[b+1],p[c+1]),bottom=Math.max(p[a+1],p[b+1],p[c+1]);
    const level=Math.max(0,Math.ceil(Math.log2(Math.max(right-left,bottom-top)/32)));
    if(!Number.isFinite(level))continue;
    const size=32*2**level, cells=levels[level]??=new Map();
    for(let i=Math.floor(left/size);i<=Math.floor(right/size);i++){
      for(let j=Math.floor(top/size);j<=Math.floor(bottom/size);j++){
        const key=i+','+j;
        if(!cells.has(key))cells.set(key,[]);
        cells.get(key).push(f);
      }
    }
  }
  return (x,y)=>{
    let depth=-Infinity;
    levels.forEach((cells,level)=>{
      const size=32*2**level;
      for(const f of cells.get(Math.floor(x/size)+','+Math.floor(y/size))??[]){
        const a=vertex(f),b=vertex(f+1),c=vertex(f+2);
        const bx=p[b]-p[a],by=p[b+1]-p[a+1],cx=p[c]-p[a],cy=p[c+1]-p[a+1],dx=x-p[a],dy=y-p[a+1];
        const det=bx*cy-by*cx;if(Math.abs(det)<1e-9)continue;
        const u=(dx*cy-dy*cx)/det,v=(dy*bx-dx*by)/det,w=1-u-v;
        if(Math.min(u,v,w)<-1e-7)continue;
        const z=w*p[a+2]+u*p[b+2]+v*p[c+2];
        if(z>depth)depth=z;
      }
    });
    return depth;
  };
}

function sceneMeasure(kind, first, second){
  const delta=subtractSceneVectors(first.point,second.point);
  if(kind==='points')return {endpoints:[first.point,second.point],distance:Math.hypot(...delta)};
  if(kind==='planes' && Math.hypot(...sceneCross(first.normal,second.normal))>.001)return null;
  const signed=sceneDot(delta,second.normal);
  const foot=first.point.map((v,i)=>v-signed*second.normal[i]);
  return {endpoints:[first.point,foot],distance:Math.abs(signed)};
}

function supportMarkWithOverrides(mark,tip,lower,shaft){
  const anchor=mark.slice(0,3);
  if(shaft)return [...anchor,tip||0,...(lower??[0,0,0,0]),shaft];
  if(lower)return [...anchor,tip||0,...lower];
  return tip?[...anchor,tip]:anchor;
}

function supportStemIndexAt([x,y,z],stems,diameter){
  let best=-1,nearest=Infinity;
  for(const [index,stem] of stems.entries()){
    if(!stem || z<=stem[0][2] || z>=stem[1][2])continue;
    const radius=diameter(index)/2;
    if(!(radius>0))continue;
    const r=Math.hypot(x-stem[0][0],y-stem[0][1]);
    // A rendered cylinder has 20 sides. A point within one facet must be on its skin.
    const error=Math.abs(radius-r);
    if(error>radius*(1-Math.cos(Math.PI/20))+.001 || error>=nearest)continue;
    nearest=error;best=index;
  }
  return best;
}

function validSupportTopRanges(ranges, exteriorFaces, totalFaces){
  if(!Array.isArray(ranges) || !Number.isInteger(exteriorFaces) || exteriorFaces<0 || exteriorFaces>totalFaces)return false;
  let previousEnd=0;
  for(const range of ranges){
    if(!Array.isArray(range) || (range.length!==2 && range.length!==4))return false;
    const [first,end,stride=end-first,repeat=1]=range;
    if(!range.every(Number.isSafeInteger) || first<previousEnd || first>=end || stride<end-first || repeat<1)return false;
    previousEnd=end+(repeat-1)*stride;
    if(previousEnd>exteriorFaces)return false;
  }
  return true;
}

function supportTopMesh({xyz,faces,normals,topRanges}){
  const corners=topRanges.reduce((count,[first,end,,repeat=1])=>count+(end-first)*repeat*3,0);
  const topFaces=new Uint32Array(corners),topNormals=new Float32Array(corners*3);
  let at=0;
  for(const [first,end,stride=end-first,repeat=1] of topRanges){
    const size=(end-first)*3;
    for(let i=0;i<repeat;i++){
      const start=(first+i*stride)*3;
      topFaces.set(faces.subarray(start,start+size),at);
      topNormals.set(normals.subarray(start*3,(start+size)*3),at*3);
      at+=size;
    }
  }
  return {xyz,faces:topFaces,normals:topNormals};
}

const supportContactDepthBias=.0001;
const supportContactGrazingAngle=.08;
const supportContactSize=9;

// With depth, retain the frontmost triangle. Without it, mark coverage through the mesh.
function rasterFaceIds(ids, depth, width, height, p, faces, first, end, xyz, sectionZ){
  for(let i=0;i<(faces?.length??p.length/3);i+=3){
    const a=faces?faces[i]*3:i*3,b=faces?faces[i+1]*3:i*3+3,c=faces?faces[i+2]*3:i*3+6;
    if(a===b || b===c || a===c)continue; // Hidden parts are masked with degenerate triangles.
    const ax=p[a],ay=p[a+1],bx=p[b]-ax,by=p[b+1]-ay,cx=p[c]-ax,cy=p[c+1]-ay;
    const det=bx*cy-by*cx;
    if(Math.abs(det)<1e-9)continue;
    const left=Math.max(0,Math.ceil(Math.min(ax,p[b],p[c])-.5));
    const right=Math.min(width-1,Math.floor(Math.max(ax,p[b],p[c])-.5));
    const top=Math.max(0,Math.ceil(Math.min(ay,p[b+1],p[c+1])-.5));
    const bottom=Math.min(height-1,Math.floor(Math.max(ay,p[b+1],p[c+1])-.5));
    if(left>right || top>bottom)continue;
    const az=p[a+2],dzU=p[b+2]-az,dzV=p[c+2]-az;
    const face=i/3, id=face>=first && face<end?face:-1;
    const clipped=sectionZ!==null && (xyz[a+2]>sectionZ || xyz[b+2]>sectionZ || xyz[c+2]>sectionZ);
    if(clipped && xyz[a+2]>sectionZ && xyz[b+2]>sectionZ && xyz[c+2]>sectionZ)continue;
    const uStep=cy/det,vStep=-by/det,wStep=-uStep-vStep;
    for(let y=top;y<=bottom;y++){
      const dy=y+.5-ay, dx=left+.5-ax;
      const u0=(dx*cy-dy*cx)/det,v0=(dy*bx-dx*by)/det;
      let firstX=left,lastX=right;
      if(right-left>16){
        // Avoid scanning the empty bounding box of a long, narrow facet.
        let lo=0,hi=right-left;
        if(uStep>0)lo=Math.max(lo,-u0/uStep);else if(uStep<0)hi=Math.min(hi,-u0/uStep);else if(u0<0)continue;
        if(vStep>0)lo=Math.max(lo,-v0/vStep);else if(vStep<0)hi=Math.min(hi,-v0/vStep);else if(v0<0)continue;
        const w0=1-u0-v0;
        if(wStep>0)lo=Math.max(lo,-w0/wStep);else if(wStep<0)hi=Math.min(hi,-w0/wStep);else if(w0<0)continue;
        firstX=Math.max(left,left+Math.floor(lo)-1);
        lastX=Math.min(right,left+Math.ceil(hi)+1);
      }
      let u=u0+uStep*(firstX-left),v=v0+vStep*(firstX-left);
      for(let x=firstX,index=y*width+firstX;x<=lastX;x++,index++,u+=uStep,v+=vStep){
        if(!depth && ids[index])continue;
        if(u<0 || v<0 || u+v>1)continue;
        if(!depth){ids[index]=1;continue;}
        const z=Math.fround(az+u*dzU+v*dzV);
        if(z<=depth[index] || clipped && xyz[a+2]*(1-u-v)+xyz[b+2]*u+xyz[c+2]*v>sectionZ)continue;
        depth[index]=z;ids[index]=id;
      }
    }
  }
}

function sweptFaceIds(map, start, end, radius){
  const {ids,width,height,scale}=map, selected=new Set();
  const ax=start[0]*scale,ay=start[1]*scale,bx=end[0]*scale,by=end[1]*scale,r=radius*scale;
  const dx=bx-ax,dy=by-ay,length=dx*dx+dy*dy,r2=r*r;
  const top=Math.max(0,Math.ceil(Math.min(ay,by)-r-.5));
  const bottom=Math.min(height-1,Math.floor(Math.max(ay,by)+r-.5));
  for(let y=top;y<=bottom;y++){
    // Restrict each scanline to the capsule's local bounds, including long diagonals.
    const py=y+.5-ay;
    const t0=dy?Math.min(1,Math.max(0,(py-r)/dy)):0;
    const t1=dy?Math.min(1,Math.max(0,(py+r)/dy)):1;
    const left=Math.max(0,Math.ceil(ax+Math.min(t0*dx,t1*dx)-r-.5));
    const right=Math.min(width-1,Math.floor(ax+Math.max(t0*dx,t1*dx)+r-.5));
    for(let x=left;x<=right;x++){
      const id=ids[y*width+x];
      if(id<0)continue;
      const px=x+.5-ax,t=length?Math.min(1,Math.max(0,(px*dx+py*dy)/length)):0;
      const ex=px-t*dx,ey=py-t*dy;
      if(ex*ex+ey*ey<=r2)selected.add(id);
    }
  }
  return selected;
}

function boxedFaceIds(map, start, end){
  const {ids,width,height,scale}=map, selected=new Set();
  const left=Math.max(0,Math.ceil(Math.min(start[0],end[0])*scale-.5));
  const right=Math.min(width-1,Math.floor(Math.max(start[0],end[0])*scale-.5));
  const top=Math.max(0,Math.ceil(Math.min(start[1],end[1])*scale-.5));
  const bottom=Math.min(height-1,Math.floor(Math.max(start[1],end[1])*scale-.5));
  for(let y=top;y<=bottom;y++)for(let x=left;x<=right;x++){
    const id=ids[y*width+x];
    if(id>=0)selected.add(id);
  }
  return selected;
}

// Fill each span between alternating edge intersections. The half-open
// scanline rule counts shared vertices once and supports concave contours.
function enclosedFaceIds(map, points){
  const {ids,width,height,scale}=map, selected=new Set();
  if(points.length<3)return selected;
  const edges=[];
  let first=[points.at(-1)[0]*scale,points.at(-1)[1]*scale];
  for(const [x,y] of points){
    const second=[x*scale,y*scale];
    if(first[1]!==second[1]){
      const [[ax,ay],[bx,by]]=first[1]<second[1]?[first,second]:[second,first];
      const top=Math.max(0,Math.ceil(ay-.5)),bottom=Math.min(height,Math.ceil(by-.5));
      if(top<bottom)edges.push({ax,ay,slope:(bx-ax)/(by-ay),top,bottom});
    }
    first=second;
  }
  edges.sort((a,b)=>a.top-b.top);
  let active=[];
  for(let y=edges[0]?.top,index=0;index<edges.length || active.length;y++){
    active=active.filter(edge=>edge.bottom>y);
    if(!active.length) y=edges[index]?.top??y;
    while(index<edges.length && edges[index].top===y)active.push(edges[index++]);
    const crossings=active.map(({ax,ay,slope})=>ax+(y+.5-ay)*slope).sort((a,b)=>a-b);
    for(let i=0;i+1<crossings.length;i+=2){
      const left=Math.max(0,Math.ceil(crossings[i]-.5));
      // The right endpoint is exclusive so an identical edge pair fills no pixels.
      const right=Math.min(width,Math.ceil(crossings[i+1]-.5));
      for(let x=left;x<right;x++){
        const id=ids[y*width+x];
        if(id>=0)selected.add(id);
      }
    }
  }
  return selected;
}

const repairLineRadius=1.5, repairPolygonClose=8;
const repairShape=mode=>mode==='add' || mode==='erase' ? 'brush' : mode.split('-')[0];

function contactSelectionRect([x,y],[a,b]){
  return [Math.min(x,a),Math.min(y,b),Math.max(x,a),Math.max(y,b)];
}

function contactContourRegion(vertices){
  if(!Array.isArray(vertices) || vertices.length<3 ||
     !vertices.every(p=>Array.isArray(p) && p.length===2 && p.every(Number.isFinite)))return null;
  const [x0,y0]=vertices[0], second=vertices.find(([x,y])=>x!==x0 || y!==y0);
  if(!second)return null;
  const [dx,dy]=[second[0]-x0,second[1]-y0];
  if(!vertices.some(([x,y])=>Math.abs(dx*(y-y0)-dy*(x-x0))>1e-6))return null;
  const edges=new Map();
  let a=vertices.at(-1),left=x0,right=x0,top=y0,bottom=y0;
  for(const b of vertices){
    left=Math.min(left,b[0]);right=Math.max(right,b[0]);top=Math.min(top,b[1]);bottom=Math.max(bottom,b[1]);
    if(a[0]!==b[0] || a[1]!==b[1]){
      const key=(a[0]<b[0] || a[0]===b[0] && a[1]<b[1] ? [a,b] : [b,a]).join(';');
      if(edges.has(key))edges.delete(key);
      else edges.set(key,[a,b]);
    }
    a=b;
  }
  if(!edges.size)return null;
  return (x,y)=>{
    if(x<left || x>right || y<top || y>bottom)return false;
    let inside=false;
    for(const [[ax,ay],[bx,by]] of edges.values()){
      const crosses=(ay>y)!==(by>y);
      if(x>=Math.min(ax,bx) && x<=Math.max(ax,bx) && y>=Math.min(ay,by) && y<=Math.max(ay,by) &&
         Math.abs((bx-ax)*(y-ay)-(by-ay)*(x-ax))<=1e-6)return true;
      if(crosses && x<ax+(y-ay)*(bx-ax)/(by-ay))inside=!inside;
    }
    return inside;
  };
}

const contactOperation=({shift,ctrl})=>ctrl?'toggle':shift?'add':'replace';

function contactHits(candidates,bounds,projectMark,isVisible,start=null,end=null,moved=false,inside=null){
  const [width,height]=bounds;
  const rectangle=moved ? contactSelectionRect(start,end) : null;
  const hits=[];
  let nearest=14,front=-Infinity;
  for(const index of candidates){
    const point=projectMark(index);
    if(!point)continue;
    const [x,y,z]=point;
    if(x<0 || x>=width || y<0 || y>=height)continue;
    if(rectangle && (x<rectangle[0] || x>rectangle[2] || y<rectangle[1] || y>rectangle[3]))continue;
    if(inside && !inside(x,y))continue;
    const distance=start && !moved ? Math.hypot(x-start[0],y-start[1]) : null;
    if(distance!==null && (distance>nearest || distance===nearest && z<=front))continue;
    if(!isVisible(point))continue;
    if(distance===null)hits.push(index);
    else{nearest=distance;front=z;hits[0]=index;}
  }
  return hits;
}

// Orthographic model viewer. Picking and slicing share the same indexed mesh.
function meshEditor(canvas, changed, beforeMarkEdit, selectSupportStem) {
  const repairViewport=canvas.id==='view';
  let hiddenFaces=[], plateLocked=false;
  const faceHidden=face=>hiddenFaces.some(([first,end])=>face>=first && face<end);
  let xyz, faces, token, points=[], drains=[], supportLinks=[], manual=false, drain=false, zoom=1, radius=1, frame=0;
  let modelXYZ, modelFaces, modelSize, support, visible=false, centerZ=0;
  let supportDisplayMode='full',renderSupportContacts=null;
  const activeSupportDisplayMode=()=>visible && support?.hasDisplayModes ? supportDisplayMode : 'full';
  let editContacts=false, selectedContact=-1, movingContact=false, slicedContacts=null;
  let contactBatch=false,contactSelectionShape='box';
  const selectedContacts=new Set();
  const showEditableSupportMarks=()=>manual && (activeSupportDisplayMode()==='full' || editContacts);
  let sourceHighlight=null,highlight=null, offset=[0,0], camera=[0,0,0];
  let tableTools, editing=false, savedCamera=null;
  let xAxis, yAxis, zAxis, sx, sy, gpu;
  let viewWidth=1,viewHeight=1,pixelX=1,pixelY=1;
  let resinRGB=[156,214,212], resinOpacity=1;
  let modelNormals,modelCavity,editNormals=null;
  let sourceMesh=null,hollowMesh=null,renderSupport=null;
  let supportRegion=null,pickingSupportRegion=false,linkOverlay=[],symmetryOverlay=[],selectedStem=-1;
  let cavityCancel=null,cavityFallback=null,cavityGeneration=0, pendingShading=null;
  function cancelCavity(){
    pendingShading=null;
    cavityGeneration++;cavityCancel?.();cavityCancel=null;
    if(cavityFallback!==null)clearTimeout(cavityFallback);
    cavityFallback=null;
  }
  window.addEventListener('pagehide',cancelCavity);
  function lightBasis(transform){
    const axes=[xAxis,yAxis,zAxis];
    return transform ? axes.map(row=>[0,1,2].map(i=>row[0]*transform[0][i]+row[1]*transform[1][i]+row[2]*transform[2][i])) : axes;
  }
  // The table light stays fixed while the camera or edited object rotates.
  function tableLightDirection(){
    const inverse=1/Math.hypot(.8,.45,1);
    return [xAxis,yAxis,zAxis].map(row=>(-.8*row[0]-.45*row[1]+row[2])*inverse);
  }
  const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
  const plate=document.getElementById('plate');
  const overlay=document.getElementById('repairOverlay');
  const faceOutline=document.getElementById('facePickOutline');
  const contourOutline=document.getElementById('facePickContour');
  const measureKind=document.getElementById('sceneMeasureKind');
  const measureResult=document.getElementById('sceneMeasureResult');
  const measureReset=document.getElementById('resetSceneMeasure');
  const drainDirection=document.getElementById('drainDirection');
  const drainPlug=document.getElementById('drainPlug');
  let textureSpotMark=null;
  const measureFormat=new Intl.NumberFormat('ru',{maximumFractionDigits:3});
  let measureHits=[],measurement=null;
  const scaleBar=document.getElementById('sceneScale');
  const isoButton=document.getElementById('iso'), bottomButton=document.getElementById('under');
  let lastView;
  const scaleLabel=new Intl.NumberFormat('ru',{maximumSignificantDigits:2});
  let repairEdges=[], islandFrame=null, overhangs=false;
  let sectionZ=null,sectionFloor=null,sectionPaths=null;
  function drawSection(ctx){
    if(!sectionPaths){
      sectionPaths=[meshSectionPath(xyz,faces,0,modelFaces.length,sectionZ)];
      if(renderSupport)sectionPaths.push(meshSectionPath(xyz,faces,modelFaces.length,faces.length,sectionZ));
    }
    const [x,y]=project([0,0,sectionZ]),px=sx*viewWidth/2,py=-sy*viewHeight/2;
    ctx.transform(xAxis[0]*px,yAxis[0]*py,xAxis[1]*px,yAxis[1]*py,x,y);
    ctx.fillStyle='rgb('+resinRGB.map(v=>Math.round(v*.77+255*.23)).join(',')+')';
    ctx.fill(sectionPaths[0],hollowMesh?'evenodd':'nonzero');
    if(sectionPaths[1]){ctx.fillStyle='#efba76';ctx.fill(sectionPaths[1]);}
  }
  // Both GSK and Canvas accept SVG path data in logical viewport pixels.
  function pathPoint(p){
    const [x,y]=project(p);
    return x.toFixed(2)+' '+y.toFixed(2);
  }
  function circlePath(x,y,r){
    const arc='a'+r+' '+r+' 0 1 0 ';
    return 'M'+(x-r).toFixed(2)+' '+y.toFixed(2)+arc+(2*r)+' 0'+arc+(-2*r)+' 0Z';
  }
  function meshDiagnostics(){
    const groups=[];
    if(!modelXYZ)return groups;
    for(const group of window.geometryDiagnostics?.groups??[]){
      const commands=[];
      if(group.faces){
        for(const face of group.faces){
          if(commands.length===1200)break;
          const i=face*3, indices=sourceMesh.faces;
          if(i<0 || i+2>=indices.length || faceHidden(face))continue;
          const corners=[0,1,2].map(offset=>project(vertex(indices[i+offset])));
          const [a,b,c]=corners;
          if((b[0]-a[0])*(c[1]-a[1])<(b[1]-a[1])*(c[0]-a[0]))corners.reverse();
          commands.push('M'+corners.map(([x,y])=>x.toFixed(2)+' '+y.toFixed(2)).join('L')+'Z');
        }
      }else if(group.patches){
        const step=Math.max(1,group.patches.length/1200);
        for(let i=0;i<group.patches.length;i+=step){
          const [a,b,c]=group.patches[Math.floor(i)];
          commands.push('M'+pathPoint(a)+'L'+pathPoint(b)+'L'+pathPoint(c)+'Z');
        }
      }else{
        for(const region of group.regions)for(const [a,b] of region.edges)
          commands.push('M'+pathPoint(a)+'L'+pathPoint(b));
      }
      if(commands.length)groups.push({path:commands.join(''),color:group.color,fill:group.fill,
        outline:group.patches ? null : group.faces ? '#2a193080' : '#26160f',
        width:group.patches ? .25 : 1.5});
    }
    if(sectionZ===null && repairEdges.length){
      const commands=[];
      for(const [a,b] of repairEdges){
        if(a<0 || b<0 || Math.max(a,b)*3>=modelXYZ.length)continue;
        commands.push('M'+pathPoint(vertex(a))+'L'+pathPoint(vertex(b)));
      }
      if(commands.length)groups.push({path:commands.join(''),color:'#ff9947',outline:'#582100',width:2});
    }
    const triangle=repairViewport ? window.geometryDiagnostics?.triangleDraft : null;
    if(sectionZ===null && sourceMesh && triangle?.corners.length){
      const indices=sourceMesh.faces,p=projectedVertices();
      const open=repairWirePath(triangle.corners,indices,p,viewWidth,viewHeight);
      if(open)groups.push({path:open,color:'#ff9947',outline:'#582100',width:2});
      if(triangle.vertices){
        const path='M'+triangle.vertices.map(i=>pathPoint(vertex(triangle.part.vertex+i))).join('L')+'Z';
        groups.push({path,color:'#5ddfff',fill:.38,outline:'#10343d',width:2});
      }
      const chosen=repairWirePath(triangle.chosen,indices,p,viewWidth,viewHeight);
      if(chosen)groups.push({path:chosen,color:'#5ddfff',outline:'#10343d',width:3});
    }
    return groups;
  }
  function supportOverlayPaths(){
    const paths=[];
    if(!modelXYZ)return paths;
    const cyan='#5ddfff',outline='#10343d';
    const segment=(a,b)=>'M'+pathPoint(a)+'L'+pathPoint(b);
    const shaft=visible && renderSupport===support && support?.stems[selectedStem];
    if(shaft && (sectionZ===null || shaft[0][2]<sectionZ)){
      const [a,b]=shaft;
      const end=sectionZ===null || b[2]<=sectionZ?b:[b[0],b[1],sectionZ];
      paths.push({path:segment(a,end),color:cyan,width:2,outline,outlineWidth:4});
    }
    if(sectionZ!==null)return paths;
    if(symmetryOverlay.length>=3){
      paths.push({path:'M'+symmetryOverlay.map(pathPoint).join('L')+'Z',color:cyan,fill:.18,width:2});
    }
    const stems=[],draft=[],tips=[];
    for(const {start,end,strong} of activeSupportDisplayMode()==='full'?linkOverlay:[]){
      if(!strong){stems.push(segment(start,end));continue;}
      draft.push(segment(start,end));
      // A first pick is a point until the other end of the link is chosen.
      for(const p of start===end?[start]:[start,end]){
        const [x,y]=project(p);
        tips.push(circlePath(x,y,4));
      }
    }
    if(stems.length)paths.push({path:stems.join(''),color:'#83bbc8',width:1.5,outline,outlineWidth:4});
    if(draft.length){
      paths.push({path:draft.join(''),color:cyan,width:3,outline,outlineWidth:6});
      paths.push({path:tips.join(''),color:cyan,fill:1,width:0});
    }
    if(supportRegion){
      const contour=[];
      for(const [a,b] of supportRegion.edges){
        contour.push(segment(modelXYZ.subarray(3*a,3*a+3),modelXYZ.subarray(3*b,3*b+3)));
      }
      for(const [a,b] of supportRegion.lines)contour.push(segment(a,b));
      if(contour.length)paths.push({path:contour.join(''),color:cyan,outline,width:2});
    }
    return paths;
  }
  function drawOverlayPath(ctx,group){
    const path=new Path2D(group.path);
    if(group.fill){
      ctx.fillStyle=group.color;ctx.globalAlpha=group.fill;ctx.fill(path,group.fillRule ?? 'nonzero');ctx.globalAlpha=1;
    }
    if(group.outline){
      ctx.lineWidth=group.outlineWidth??group.width+2;ctx.strokeStyle=group.outline;ctx.stroke(path);
    }
    if(group.width){ctx.lineWidth=group.width;ctx.strokeStyle=group.color;ctx.stroke(path);}
  }
  function surfaceMarkPaths(){
    const paths=[];
    if(!sourceMesh || sectionZ!==null)return paths;
    // The GPU depth-tests pending holes in the mesh pass. The software renderer
    // shares its finished depth buffer with the overlay for the same visibility.
    if(drain && !gpu && ctx && softwareDepth){
      const dots=[];
      for(const point of drainMarkers()){
        if(faceHidden(point[0]))continue;
        const [x,y,z]=project(location(point));
        const px=Math.floor(x*pixelX),py=Math.floor(y*pixelY);
        if(px<0 || px>=canvas.width || py<0 || py>=canvas.height)continue;
        if(z+radius*.008>=softwareDepth[py*canvas.width+px])dots.push(circlePath(x,y,5));
      }
      if(dots.length)paths.push({path:dots.join(''),color:'#58d6ff',fill:1,width:0,outline:'#16465a',outlineWidth:1});
    }
    const mark=drain ? drains[drainPlug?.selectedIndex] :
      tableTools?.name==='texture' ? textureSpotMark : window.solidTools?.mark;
    if(mark && mark[0]>=0 && mark[0]*3<sourceMesh.faces.length && !faceHidden(mark[0])){
      const [x,y]=project(location(mark));
      paths.push({path:circlePath(x,y,9),color:'#a5e2ff',outline:'#17344e',width:2});
    }
    return paths;
  }
  function drawSceneOverlay(w,h,measure,paths,faceMask){
    if(!overlay)return;
    const cut=sectionZ!==null && zAxis[2]>0;
    overlay.hidden=!faceMask && !paths.length && (!modelXYZ || (!islandFrame && !cut && !measure));
    if(overlay.hidden)return;
    const width=Math.round(w*pixelX),height=Math.round(h*pixelY);
    if(overlay.width!==width || overlay.height!==height){overlay.width=width;overlay.height=height;}
    const ctx=overlay.getContext('2d');
    ctx.setTransform(pixelX,0,0,pixelY,0,0);
    ctx.clearRect(0,0,w,h);
    if(cut){ctx.save();drawSection(ctx);ctx.restore();}
    if(faceMask){
      ctx.save();ctx.imageSmoothingEnabled=false;ctx.drawImage(faceMask,0,0,w,h);ctx.restore();
    }
    if(measure)drawMeasurement(ctx,measure);
    for(const group of paths)drawOverlayPath(ctx,group);
    if(sectionZ!==null)return;
    if(islandFrame){
      const corners=islandFrame.map(project);
      ctx.beginPath();
      corners.forEach(([x,y],i)=>{
        if(i===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);
      });
      ctx.closePath();
      const [[x,y],,[u,v]]=corners;
      if(Math.hypot(u-x,v-y)<12){
        ctx.moveTo((x+u)/2+7,(y+v)/2);ctx.arc((x+u)/2,(y+v)/2,7,0,2*Math.PI);
      }
      ctx.lineWidth=4;ctx.strokeStyle='#19363d';ctx.stroke();
      ctx.lineWidth=2;ctx.strokeStyle='#5ddfff';ctx.stroke();
    }
  }
  function projectedMeasurement(){
    if(!modelXYZ || !measureHits.length || !tableTools?.measuring?.())return null;
    const kind=measureKind.value;
    const xy=p=>project(p).slice(0,2);
    const faces=measureHits.filter((_,i)=>kind==='planes' || kind==='point-plane' && i===1)
      .map(hit=>hit.triangle.map(xy));
    const points=(measurement?.endpoints??measureHits.map(hit=>hit.point)).map(xy);
    return {faces,points};
  }
  function drawMeasurement(ctx,{faces,points}){
    function stroke(points,closed=false){
      ctx.beginPath();
      points.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));
      if(closed)ctx.closePath();
      ctx.lineWidth=5;ctx.strokeStyle='#17344e';ctx.stroke();
      ctx.lineWidth=2;ctx.strokeStyle='#a5e2ff';ctx.stroke();
    }
    for(const face of faces)stroke(face,true);
    if(points.length===2)stroke(points);
    for(const [x,y] of points){
      ctx.beginPath();ctx.arc(x,y,4,0,2*Math.PI);
      ctx.fillStyle='#a5e2ff';ctx.fill();ctx.lineWidth=2;ctx.strokeStyle='#17344e';ctx.stroke();
    }
  }
  let bed=[153.36,77.76];
  const world=createPlateWorld(redraw);
  let oldWorldView=null,pendingWorldView=null,worldCeiling=0,worldAwaitModel=false;
  function worldFloor(){return sectionFloor ?? (visible?support.bottom:(faces?-modelSize[2]/2:0));}
  function worldProject(p){
    return project([p[0]-offset[0],p[1]-offset[1],p[2]+worldFloor()]);
  }
  function worldView(){
    if(world.beds.length<2)return null;
    const origin=world.beds[0].at;
    return {xy:camera.slice(0,2).map((v,k)=>v+offset[k]-origin[k]),
      height:camera[2]+centerZ-worldFloor(),extent:radius/zoom};
  }
  function fitWorld(){
    const xs=world.beds.map(b=>b.at[0]),ys=world.beds.map(b=>b.at[1]);
    const xmin=Math.min(...xs),xmax=Math.max(...xs),ymin=Math.min(...ys),ymax=Math.max(...ys);
    const origin=world.beds[0].at;
    return {xy:[(xmin+xmax)/2-origin[0],(ymin+ymax)/2-origin[1]],height:worldCeiling/2,
      extent:Math.hypot(xmax-xmin+bed[0],ymax-ymin+bed[1],worldCeiling)/2};
  }
  function applyWorldView(pose){
    const origin=world.beds[0].at;
    camera=[pose.xy[0]+origin[0]-offset[0],pose.xy[1]+origin[1]-offset[1],pose.height+worldFloor()-centerZ];
    zoom=radius/pose.extent;
  }
  const isoAngle=plate ? .7 : .42;
  const isoAzimuth=-.75;
  let az=isoAzimuth,polar=isoAngle;
  const reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');
  let cameraMove=null, navigating=false, zoomTimer=null;
  function clearZoomTimer(){
    if(zoomTimer!==null){clearTimeout(zoomTimer);zoomTimer=null;}
  }
  function cameraInMotion(){return navigating || zoomTimer!==null || !!cameraMove;}
  function moveCamera(toAz,toPolar,toZoom=zoom,toCenter=camera){
    invalidateContactGesture();
    if(drag || tableTools?.dragging())return;
    const turn=Math.atan2(Math.sin(toAz-az),Math.cos(toAz-az));
    if(reducedMotion.matches || (Math.abs(turn)<1e-9 && polar===toPolar && zoom===toZoom && camera.every((v,i)=>v===toCenter[i]))){
      cameraMove=null;az=toAz;polar=toPolar;zoom=toZoom;camera=toCenter;
    }else{
      cameraMove={start:performance.now(),az,polar,zoom,center:camera.slice(),turn,toAz,toPolar,toZoom,toCenter:toCenter.slice()};
    }
    redraw();
  }
  function advanceCamera(){
    const m=cameraMove;
    const t=reducedMotion.matches?1:Math.min(1,(performance.now()-m.start)/300);
    if(t===1){
      az=m.toAz;polar=m.toPolar;zoom=m.toZoom;camera=m.toCenter;cameraMove=null;
      return;
    }
    const ease=t*t*(3-2*t);
    az=m.az+m.turn*ease;polar=m.polar+(m.toPolar-m.polar)*ease;
    zoom=m.zoom*(m.toZoom/m.zoom)**ease;
    camera=m.center.map((v,i)=>v+(m.toCenter[i]-v)*ease);
    redraw();
  }
  const cube=document.getElementById('viewCube');
  const inputChannel=plate && window.webkit?.messageHandlers?.liquidInput;
  if(inputChannel)document.documentElement.classList.add('native-scene-input');
  function chooseCube([x,y,z]){
    moveCamera(x||y ? Math.atan2(y,x) : -Math.PI/2,Math.atan2(z,Math.hypot(x,y)));
  }
  const updateCube=cube && !inputChannel && createViewCube(cube,chooseCube) || null;
  const channel=plate && window.webkit?.messageHandlers?.liquidScene;
  let nativeScene=channel && !window.liquidSceneFailed ? gtkSceneBackend(channel) : null;
  const webContext=()=>canvas.getContext('webgl2',{alpha:!!plate,antialias:true});
  let context=nativeScene || webContext();
  function projectionDepth(extra){return (radius+extra+Math.hypot(...camera)+(plate?Math.hypot(...bed):0))*1.05;}
  function createGpu(gl) {
    const vertexSource=`#version 300 es
      in vec3 pos,normal,cavity; out highp vec3 creaseField,modelPosition;
      uniform mat3 projection,lightFrame; uniform vec3 centerPoint;
      uniform mediump int markers; uniform float pointSize; uniform vec3 contactScale;
      out highp vec3 viewNormal; out highp vec2 contactOffset;
      void main(){
      modelPosition=pos;creaseField=cavity;
      vec3 plane=lightFrame*normal;viewNormal=normalize(plane);
      vec3 p=projection*(pos-centerPoint);contactOffset=vec2(0.);
      #ifndef PLAIN_SURFACE
      if(markers==5){
        int corner=gl_VertexID%6;
        contactOffset=vec2(corner==1 || corner==2 || corner==4?.5:-.5,corner>=2 && corner<=4?.5:-.5);
        float facing=(plane.z<0.?-1.:1.)*max(abs(plane.z),${supportContactGrazingAngle});
        // Give the marker the depth of the contact face across the circle.
        p+=contactScale*vec3(contactOffset,dot(contactOffset,plane.xy)/facing);
        p.z-=${supportContactDepthBias};
      }else if(markers!=0)p.z-=0.003;
      #endif
      gl_Position=vec4(p,1.);gl_PointSize=pointSize;}`;
    const fragmentSource=`#version 300 es
      precision highp float; uniform vec3 tableLight; in vec3 viewNormal,creaseField; uniform mediump int markers; uniform bool supports; uniform bool dimmed; uniform vec3 resinColor; uniform float opacity; uniform float cutter; out vec4 color;
      in vec3 modelPosition; in vec2 contactOffset; uniform bool showOverhangs; uniform highp float sectionTop;
      void main(){
      #ifndef PLAIN_SURFACE
      if(modelPosition.z>sectionTop)discard; if(markers!=0){float d=length(markers==5?contactOffset:gl_PointCoord-0.5);if(d>.48) discard;
      color=vec4(d>.34?vec3(.17,.11,.06):(markers==4?vec3(.36,.87,1.):markers==3?vec3(1.):markers==2?vec3(.26,.70,1.):vec3(1.,.70,.22)),1.);return;}
      #endif
      vec3 n=normalize(gl_FrontFacing?viewNormal:-viewNormal);
      // Camera-space studio lights keep resin shadows open.
      float key=dot(n,normalize(vec3(-.6,.7,.4))),fill=dot(n,normalize(vec3(.8,-.1,.6)));
      float light=.43+.42*max(0.,(key+.25)/1.25)+.11*max(0.,(fill+.5)/1.5)+.05*(n.y*.5+.5);
      float across=.8*n.x-.6*n.z,vertical=n.y-.22;
      float band=max(0.,1.-7.*across*across-1.15*vertical*vertical);
      float shine=.115*pow(max(0.,dot(n,normalize(vec3(-.6,.7,1.4)))),8.)
        +.16*band*band*max(0.,.6*n.x+.8*n.z)+.052*pow(1.-max(0.,n.z),3.)*(.35+.65*max(0.,key));
      light+=.09*max(0.,dot(n,tableLight));
      vec3 tableHalf=tableLight+vec3(0.,0.,1.);
      shine+=.025*pow(max(0.,dot(n,tableHalf/max(length(tableHalf),1e-8))),10.);
      vec3 base=supports?vec3(1.,.67,.28):(dimmed?mix(resinColor,vec3(.35),.5):resinColor);
      #ifndef PLAIN_SURFACE
      if(showOverhangs && !supports){
        vec3 face=cross(dFdx(modelPosition),dFdy(modelPosition));
        if(face.z<0. && 2.*face.z*face.z>=dot(face,face))base=vec3(.93,.29,.17);
      }
      #endif
      if(cutter>0.5 && !supports){
        float stripe=step(6.,mod(gl_FragCoord.x+gl_FragCoord.y,12.));
        base=mix(vec3(.32,.35,.37),vec3(.72,.74,.75),stripe);
        if(dimmed)base*=.8;
      }
      float recess=max(0.,max(creaseField.x,max(creaseField.y,creaseField.z)));
      float alpha=(supports || cutter>0.5)?1.:opacity;
      float shade=1.-.27*recess*recess;
      if(alpha<1.){
        float grazing=1.-max(0.,n.z),fresnel=.04+.90*pow(grazing,5.);
        float strip=max(0.,1.-24.*across*across-1.6*vertical*vertical);
        float panel=max(.91*strip*strip*max(0.,.6*n.x+.8*n.z),
          .86*pow(max(0.,dot(n,tableHalf/max(length(tableHalf),1e-8))),32.));
        float reflection=fresnel+(1.-fresnel)*panel;
        float body=(1.-reflection)*alpha*(.70+.86*grazing*grazing);
        float sky=.10+.66*clamp(.48+1.5*n.y*n.z,0.,1.);
        vec3 tint=base*(.70+.22*max(0.,dot(n,tableLight)));
        color=vec4((body*tint+vec3(fresnel*sky+(1.-fresnel)*panel))*shade,reflection+body);
      }else color=vec4(min(vec3(1.),mix(base*light,vec3(1.),shine)*shade),1.);}`;
    let program;
    if(gl.gtk===true)gl.program(vertexSource,fragmentSource);
    else{
      program=gl.createProgram();
      function shader(type,source) {
        const sh=gl.createShader(type); gl.shaderSource(sh,source);gl.compileShader(sh);
        if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(sh));
        gl.attachShader(program,sh);gl.deleteShader(sh);
      }
      shader(gl.VERTEX_SHADER,vertexSource);shader(gl.FRAGMENT_SHADER,fragmentSource);
      gl.linkProgram(program);
      if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
      gl.useProgram(program);
    }
    const position=gl.getAttribLocation(program,'pos'), projection=gl.getUniformLocation(program,'projection');
    const markerFlag=gl.getUniformLocation(program,'markers'), cutterFlag=gl.getUniformLocation(program,'cutter');
    const sectionTop=gl.getUniformLocation(program,'sectionTop');
    const overhangFlag=gl.getUniformLocation(program,'showOverhangs');
    const material=gl.getUniformLocation(program,'resinColor'),opacity=gl.getUniformLocation(program,'opacity');
    const supportFlag=gl.getUniformLocation(program,'supports'), center=gl.getUniformLocation(program,'centerPoint'), dim=gl.getUniformLocation(program,'dimmed');
    const normal=gl.getAttribLocation(program,'normal'),lightFrame=gl.getUniformLocation(program,'lightFrame');
    const pointSize=gl.getUniformLocation(program,'pointSize');
    const contactScale=gl.getUniformLocation(program,'contactScale');
    const tableLight=gl.getUniformLocation(program,'tableLight');
    const cavity=gl.getAttribLocation(program,'cavity'),cb=gl.createBuffer();
    const vb=gl.createBuffer(), nb=gl.createBuffer(), mb=gl.createBuffer(), ib=gl.createBuffer();
    const contactBuffer=gl.createBuffer();
    const contactNormals=gl.createBuffer();
    let indexed=false;
    gl.enableVertexAttribArray(position);gl.enable(gl.DEPTH_TEST);
    function bind(buffer){gl.bindBuffer(gl.ARRAY_BUFFER,buffer);gl.vertexAttribPointer(position,3,gl.FLOAT,false,0,0);}
    // Keep the original indexed mesh for editing/picking. GPU corners can have
    // different normals at one position on opposite sides of a crease.
    function positions(first,end){
      const data=new Float32Array((end-first)*3);
      for(let i=first;i<end;i++){
        const v=faces[i]*3,j=(i-first)*3;
        data[j]=xyz[v];data[j+1]=xyz[v+1];data[j+2]=xyz[v+2];
      }
      return data;
    }
    // SNORM16 keeps each normal component within 1/65534 of the original.
    // Positions and cavity fields stay full precision; face/corner order stays
    // identical for selection, partial position updates, and support offsets.
    function packedNormals(values){
      const packed=new Int16Array(values.length);
      for(let i=0;i<values.length;i++)packed[i]=Math.round(Math.max(-1,Math.min(1,values[i]))*32767);
      return packed;
    }
    function lighting(transform){
      const rows=lightBasis(transform);
      gl.uniform3fv(tableLight,tableLightDirection());
      gl.uniformMatrix3fv(lightFrame,false,[0,1,2].flatMap(i=>rows.map(row=>row[i])));
    }
    // Bound seam searches: pathological high-valence vertices must stay O(n).
    // Extra duplicates are harmless; merging different crease fields is not.
    function indexedMesh(){
      const count=faces.length, heads=new Int32Array(xyz.length/3).fill(-1);
      const next=new Int32Array(count), indices=new Uint32Array(count);
      const vertices=new Float32Array(count*3), normals=new Int16Array(count*3);
      const fields=modelCavity?new Float32Array(count*3):null;
      let unique=0;
      for(let corner=0;corner<count;corner++){
        const original=faces[corner], base=corner*3, supportCorner=corner>=modelFaces.length;
        const ns=supportCorner?renderSupport.normals:modelNormals;
        const ni=supportCorner?base-modelNormals.length:base;
        const nx=Math.round(Math.max(-1,Math.min(1,ns[ni]))*32767);
        const ny=Math.round(Math.max(-1,Math.min(1,ns[ni+1]))*32767);
        const nz=Math.round(Math.max(-1,Math.min(1,ns[ni+2]))*32767);
        const cx=fields&&!supportCorner?modelCavity[base]:0;
        const cy=fields&&!supportCorner?modelCavity[base+1]:0;
        const cz=fields&&!supportCorner?modelCavity[base+2]:0;
        let match=-1,checks=0;
        for(let candidate=heads[original];candidate!==-1 && checks<8;candidate=next[candidate],checks++){
          const j=candidate*3;
          if(normals[j]===nx && normals[j+1]===ny && normals[j+2]===nz &&
             (!fields || fields[j]===cx && fields[j+1]===cy && fields[j+2]===cz)){match=candidate;break;}
        }
        if(match===-1){
          match=unique++;const j=match*3,v=original*3;
          vertices[j]=xyz[v];vertices[j+1]=xyz[v+1];vertices[j+2]=xyz[v+2];
          normals[j]=nx;normals[j+1]=ny;normals[j+2]=nz;
          if(fields){fields[j]=cx;fields[j+1]=cy;fields[j+2]=cz;}
          next[match]=heads[original];heads[original]=match;
        }
        indices[corner]=match;
      }
      if(unique>count*(fields ? .85 : .7))return null;
      return {vertices:vertices.subarray(0,unique*3),normals:normals.subarray(0,unique*3),
        fields:fields?.subarray(0,unique*3),indices};
    }
    let uploadedWorld=null;
    let uploadedContacts=null;
    const worldVertices=gl.createBuffer(),worldNormals=gl.createBuffer();
    function uploadCavity(data){
      gl.bindBuffer(gl.ARRAY_BUFFER,cb);gl.bufferData(gl.ARRAY_BUFFER,data||0,gl.STATIC_DRAW);
    }
    function triangles(first,count){
      if(indexed)gl.drawElements(gl.TRIANGLES,count,gl.UNSIGNED_INT,first*4);
      else gl.drawArrays(gl.TRIANGLES,first,count);
    }
    return {
      syncWorld(mesh){
        if(mesh===uploadedWorld)return;
        uploadedWorld=mesh;
        gl.bindBuffer(gl.ARRAY_BUFFER,worldVertices);gl.bufferData(gl.ARRAY_BUFFER,mesh?.xyz??0,gl.STATIC_DRAW);
        gl.bindBuffer(gl.ARRAY_BUFFER,worldNormals);gl.bufferData(gl.ARRAY_BUFFER,mesh?.normals??0,gl.STATIC_DRAW);
      },
      set(){
        const mesh=!editing && faces.length>=60000?indexedMesh():null;
        indexed=!!mesh;
        bind(vb);gl.bufferData(gl.ARRAY_BUFFER,mesh?mesh.vertices:positions(0,faces.length),gl.DYNAMIC_DRAW);
        gl.bindBuffer(gl.ARRAY_BUFFER,nb);
        if(mesh){
          gl.bufferData(gl.ARRAY_BUFFER,mesh.normals,gl.STATIC_DRAW);
          gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,mesh.indices,gl.STATIC_DRAW);
          uploadCavity(mesh.fields);
        }else{
          gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,0,gl.STATIC_DRAW);
          gl.bufferData(gl.ARRAY_BUFFER,faces.length*6,gl.STATIC_DRAW);
          gl.bufferSubData(gl.ARRAY_BUFFER,0,packedNormals(modelNormals));
          if(renderSupport && faces.length>modelFaces.length)gl.bufferSubData(gl.ARRAY_BUFFER,modelNormals.length*2,packedNormals(renderSupport.normals));
          uploadCavity(modelCavity);
        }
        if(uploadedContacts!==renderSupportContacts){
          uploadedContacts=renderSupportContacts;
          const positions=new Float32Array((uploadedContacts?.length??0)*18);
          const normals=new Float32Array(positions.length);
          uploadedContacts?.forEach(({point,normal},index)=>{
            for(let i=0;i<6;i++){
              positions.set(point,index*18+i*3);
              normals.set(normal,index*18+i*3);
            }
          });
          gl.bindBuffer(gl.ARRAY_BUFFER,contactBuffer);
          gl.bufferData(gl.ARRAY_BUFFER,positions,gl.STATIC_DRAW);
          gl.bindBuffer(gl.ARRAY_BUFFER,contactNormals);
          gl.bufferData(gl.ARRAY_BUFFER,normals,gl.STATIC_DRAW);
        }
      },
      setCavity(){
        // Only indexed draws merge corners by their field values.
        if(indexed)this.set();else uploadCavity(modelCavity);
      },
      update(part){
        if(indexed || !editing && faces.length>=60000){this.set();return;}
        bind(vb);gl.bufferSubData(gl.ARRAY_BUFFER,part.first*36,positions(part.first*3,part.end*3));
      },
      draw(){
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);
        if(gl.gtk!==true){
          gl.viewport(0,0,gl.drawingBufferWidth,gl.drawingBufferHeight);if(plate)gl.clearColor(0,0,0,0);else gl.clearColor(.105,.146,.155,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
        }
        if(!faces && !uploadedWorld)return;
        const extra=uploadedWorld ? world.extent+worldCeiling : 0;
        const depth=projectionDepth(extra);
        const m=[];for(let i=0;i<3;i++)m.push(xAxis[i]*sx,yAxis[i]*sy,-zAxis[i]/depth);
        gl.uniformMatrix3fv(projection,false,m);gl.uniform1i(markerFlag,0);gl.uniform1f(cutterFlag,0);bind(vb);
        if(uploadedWorld){
          bind(worldVertices);gl.bindBuffer(gl.ARRAY_BUFFER,worldNormals);
          gl.enableVertexAttribArray(normal);gl.vertexAttribPointer(normal,3,gl.SHORT,true,0,0);
          gl.disableVertexAttribArray(cavity);gl.vertexAttrib3f(cavity,0,0,0);
          lighting(null);gl.uniform1i(supportFlag,0);gl.uniform1i(dim,1);gl.uniform1i(overhangFlag,0);
          gl.uniform1f(sectionTop,3.4e38);gl.uniform1f(opacity,1);
          gl.uniform3f(material,resinRGB[0]/255,resinRGB[1]/255,resinRGB[2]/255);
          gl.uniform3f(center,camera[0]+offset[0],camera[1]+offset[1],centerZ+camera[2]-worldFloor());
          gl.drawArrays(gl.TRIANGLES,0,uploadedWorld.xyz.length/3);
          if(faces)bind(vb);
        }
        if(!faces)return;
        gl.uniform1f(sectionTop,sectionZ ?? 3.4e38);
        gl.uniform1i(overhangFlag,overhangs?1:0);
        gl.bindBuffer(gl.ARRAY_BUFFER,nb);gl.enableVertexAttribArray(normal);gl.vertexAttribPointer(normal,3,gl.SHORT,true,0,0);
        gl.uniform1f(pointSize,11*pixelX);
        gl.uniform3f(material,resinRGB[0]/255,resinRGB[1]/255,resinRGB[2]/255);
        gl.uniform1f(opacity,resinOpacity);
        gl.uniform3f(center,camera[0],camera[1],centerZ+camera[2]);
        const showSupports=!!renderSupport&&!editing;
        const translucent=resinOpacity<1 || (!!hollowMesh?.lattice && !editing);
        function drawSupports(){
          gl.disableVertexAttribArray(cavity);gl.vertexAttrib3f(cavity,0,0,0);
          lighting(null);gl.uniform1i(supportFlag,1);
          triangles(modelFaces.length,faces.length-modelFaces.length);
        }
        if(showSupports && translucent)drawSupports();
        gl.uniform1i(supportFlag,0);lighting(null);
        if(modelCavity){
          gl.bindBuffer(gl.ARRAY_BUFFER,cb);gl.enableVertexAttribArray(cavity);gl.vertexAttribPointer(cavity,3,gl.FLOAT,false,0,0);
        }
        // Composite only the nearest model surface over the bed and opaque supports.
        if(translucent){
          gl.colorMask(false,false,false,false);triangles(0,modelFaces.length);
          gl.colorMask(true,true,true,true);gl.depthFunc(gl.EQUAL);
          gl.enable(gl.BLEND);if(gl.gtk!==true)gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
        }
        function modelRange(first,end){
          for(const [a,b] of hollowMesh?.lattice?.ranges || []){
            if(editing || a>=end)break;
            if(b<=first)continue;
            if(first<a){gl.uniform1f(opacity,resinOpacity);triangles(first,a-first);}
            const stop=Math.min(b,end),start=Math.max(first,a);
            gl.uniform1f(opacity,.28);triangles(start,stop-start);
            first=stop;
          }
          if(first<end){gl.uniform1f(opacity,resinOpacity);triangles(first,end-first);}
        }
        const highlightedEnd=highlight?.length?highlight[highlight.length-1].end*3:0;
        if(highlightedEnd && highlightedEnd<=modelFaces.length){
          for(const {first,end,dim:dimmed,cutter} of highlight){
            gl.uniform1i(dim,dimmed?1:0);gl.uniform1f(cutterFlag,cutter?1:0);
            if(editNormals)lighting(dimmed?null:editNormals);
            modelRange(first*3,end*3);
          }
          if(highlightedEnd<modelFaces.length){
            gl.uniform1i(dim,0);gl.uniform1f(cutterFlag,0);lighting(null);modelRange(highlightedEnd,modelFaces.length);
          }
        }else{gl.uniform1i(dim,0);gl.uniform1f(cutterFlag,0);modelRange(0,modelFaces.length);}
        gl.uniform1f(cutterFlag,0);
        if(translucent){gl.disable(gl.BLEND);gl.depthFunc(gl.LESS);}
        gl.disableVertexAttribArray(cavity);gl.vertexAttrib3f(cavity,0,0,0);
        if(showSupports && !translucent)drawSupports();
        if(!editing && uploadedContacts?.length){
          bind(contactBuffer);
          gl.bindBuffer(gl.ARRAY_BUFFER,contactNormals);gl.enableVertexAttribArray(normal);
          gl.vertexAttribPointer(normal,3,gl.FLOAT,false,0,0);
          const diameter=2*supportContactSize/(viewWidth*sx);
          lighting(null);gl.uniform1i(markerFlag,5);
          gl.uniform3f(contactScale,sx*diameter,sy*diameter,diameter/depth);
          gl.drawArrays(gl.TRIANGLES,0,uploadedContacts.length*6);
        }
        const marks=(drain?drainMarkers():points).filter(([face])=>!faceHidden(face));
        if(sectionZ===null && (showEditableSupportMarks()||drain) && marks.length){gl.disableVertexAttribArray(normal);gl.vertexAttrib3f(normal,0,0,1);bind(mb);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(marks.flatMap(mark=>location(mark))),gl.DYNAMIC_DRAW);
          gl.uniform1i(markerFlag,drain?2:1);gl.drawArrays(gl.POINTS,0,marks.length);
          if(editContacts && !contactBatch && selectedContact>=0 && marks.includes(points[selectedContact])){
            gl.depthFunc(gl.LEQUAL);gl.uniform1i(markerFlag,3);gl.uniform1f(pointSize,16*pixelX);
            gl.drawArrays(gl.POINTS,marks.indexOf(points[selectedContact]),1);gl.depthFunc(gl.LESS);
          }
        }
        if(sectionZ===null && supportRegion?.marks.length){
          const regionMarks=supportRegion.marks.filter(([face])=>!faceHidden(face));
          gl.disableVertexAttribArray(normal);gl.vertexAttrib3f(normal,0,0,1);
          bind(mb);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(regionMarks.flatMap(mark=>location(mark))),gl.DYNAMIC_DRAW);
          gl.uniform1i(markerFlag,4);gl.uniform1f(pointSize,11*pixelX);
          gl.drawArrays(gl.POINTS,0,regionMarks.length);
        }
      }
    };
  }
  let ctx=context?null:canvas.getContext('2d');
  function startWebGpu(){
    if(!context)return;
    canvas.addEventListener('webglcontextlost',event=>{
      event.preventDefault();
      gpu=null;
    });
    canvas.addEventListener('webglcontextrestored',()=>{
      gpu=createGpu(context);
      if(faces)gpu.set();
      redraw();
    });
    gpu=createGpu(context);
  }
  if(nativeScene){
    gpu=createGpu(nativeScene);
    document.documentElement.classList.add('native-scene');
    window.liquidSceneFallback=()=>{
      if(!nativeScene)return;
      nativeScene=null;shadow=null;gpu=null;document.documentElement.classList.remove('native-scene');
      context=webContext();ctx=context?null:canvas.getContext('2d');
      startWebGpu();if(faces && gpu)gpu.set();redraw();
    };
  }else startWebGpu();
  function vertex(i){return xyz.subarray(i*3,i*3+3);}
  function drainMarkers(){
    if(hollowMesh?.live)return drains.slice(hollowMesh.marks.length);
    return drains.filter(([face])=>!hollowMesh?.drilled.some(([first,end])=>face>=first && face<end));
  }
  function location([f,u,v],ids=sourceMesh.faces) {
    const a=vertex(ids[3*f]), b=vertex(ids[3*f+1]), c=vertex(ids[3*f+2]);
    return [0,1,2].map(i=>a[i]*(1-u-v)+b[i]*u+c[i]*v);
  }
  function details([f,u,v],ids){
    const triangle=[0,1,2].map(i=>Array.from(vertex(ids[f*3+i])));
    const [a,b,c]=triangle;
    const edgeU=subtractSceneVectors(b,a),edgeV=subtractSceneVectors(c,a);
    const cross=sceneCross(edgeU,edgeV),area=Math.hypot(...cross);
    const normal=cross.map(x=>x/area);
    const point=edgeU.map((x,i)=>a[i]+x*u+edgeV[i]*v);
    return {point,triangle,normal,edgeU,edgeV,area};
  }
  function resetMeasurement(){
    if(!measureKind)return;
    if(measureHits.length)redraw();
    measureHits=[];measurement=null;
    measureReset.disabled=true;
    measureResult.textContent=measureKind.value==='planes'?'Выберите первую плоскую грань.':'Выберите первую точку.';
  }
  function takeMeasurement(hit){
    if(measureHits.length===2)resetMeasurement();
    const next=details(hit,modelFaces), kind=measureKind.value;
    if(!next.area)return;
    if(measureHits.length){
      measurement=sceneMeasure(kind,measureHits[0],next);
      if(!measurement){
        measureResult.textContent='Грани не параллельны. Выберите другую вторую грань.';
        return;
      }
      measureResult.textContent=measureFormat.format(measurement.distance)+' мм';
    }else{
      measureResult.textContent=kind==='points'?'Выберите вторую точку.':
        kind==='planes'?'Выберите вторую параллельную грань.':'Выберите плоскую грань.';
    }
    measureHits.push(next);measureReset.disabled=false;redraw();
  }
  function directionAlongView(hit){
    const {edgeU,edgeV,normal,area}=details(hit,sourceMesh.faces);
    const direction=zAxis.map(v=>-v);
    const cosine=sceneDot(direction,normal);
    if(Math.abs(cosine)<.01)return null;
    return [
      sceneDot(sceneCross(direction,edgeV),normal)/area,
      sceneDot(sceneCross(edgeU,direction),normal)/area,
      cosine/Math.sqrt(area)
    ];
  }
  function project(p){p=[p[0]-camera[0],p[1]-camera[1],p[2]-centerZ-camera[2]];return [(1+dot(p,xAxis)*sx)*viewWidth/2,(1-dot(p,yAxis)*sy)*viewHeight/2,dot(p,zAxis)];}
  let projected,softwareImage,softwareDepth;
  function projectMesh(vertices, result, w, h, cx, cy, cz){
    for(let i=0;i<vertices.length;i+=3){
      const x=vertices[i]-cx,y=vertices[i+1]-cy,z=vertices[i+2]-cz;
      result[i]=(1+(x*xAxis[0]+y*xAxis[1]+z*xAxis[2])*sx)*w/2;
      result[i+1]=(1-(x*yAxis[0]+y*yAxis[1]+z*yAxis[2])*sy)*h/2;
      result[i+2]=x*zAxis[0]+y*zAxis[1]+z*zAxis[2];
    }
    return result;
  }
  function projectedVertices(device=false){
    if(projected?.length!==xyz.length)projected=new Float32Array(xyz.length);
    const w=device?canvas.width:viewWidth,h=device?canvas.height:viewHeight;
    return projectMesh(xyz,projected,w,h,camera[0],camera[1],centerZ+camera[2]);
  }
  let faceIdMap=null, faceMask=null, repairStroke=null, repairPolygon=null, repairHover=null, repairInputEpoch=0;
  let shellMask=null;
  function faceSelectionTool(){
    return sourceMesh && tableTools?.name==='orbit' && !canvas.closest('fieldset:disabled')
      ? window.geometryDiagnostics?.brush : null;
  }
  function repairContext(tool){
    return [token,tool.mode,tool.radius,tool.part.id,tool.part.first,tool.part.end,xyz,faces,world.mesh,
      viewWidth,viewHeight,sx,sy,az,polar,...camera,centerZ,sectionZ,...offset];
  }
  function sameRepairContext(gesture,tool){
    return tool && repairContext(tool).every((value,i)=>value===gesture.context[i]);
  }
  function repairVisibility(part){
    const scale=Math.min(window.devicePixelRatio||1,Math.sqrt(2500000/(viewWidth*viewHeight)));
    const width=Math.ceil(viewWidth*scale),height=Math.ceil(viewHeight*scale);
    const pose=[viewWidth,viewHeight,sx,sy,scale,az,polar,...camera,centerZ,sectionZ,
      part.first,part.end,...offset,worldFloor()];
    const previous=faceIdMap;
    if(previous?.xyz===xyz && previous.faces===faces && previous.neighbors===world.mesh &&
       pose.every((v,i)=>previous.pose[i]===v))return previous;
    const ids=previous?.ids.length===width*height?previous.ids:new Int32Array(width*height);
    const depth=previous?.depth.length===ids.length?previous.depth:new Float32Array(ids.length);
    ids.fill(-1);depth.fill(-Infinity);
    if(world.mesh){
      const {xyz:neighbors}=world.mesh;
      const p=projectMesh(neighbors,new Float32Array(neighbors.length),viewWidth*scale,viewHeight*scale,
        camera[0]+offset[0],camera[1]+offset[1],centerZ+camera[2]-worldFloor());
      rasterFaceIds(ids,depth,width,height,p,null,0,0,neighbors,null);
    }
    if(projected?.length!==xyz.length)projected=new Float32Array(xyz.length);
    const p=projectMesh(xyz,projected,viewWidth*scale,viewHeight*scale,camera[0],camera[1],centerZ+camera[2]);
    rasterFaceIds(ids,depth,width,height,p,faces,part.first,part.end,xyz,sectionZ);
    return faceIdMap={ids,depth,width,height,scale,pose,xyz,faces,neighbors:world.mesh};
  }
  function paintRepairSelection(selection){
    if(!selection || !xyz || editing || cameraInMotion())return null;
    const map=repairVisibility(selection.part);
    if(!faceMask)faceMask={canvas:document.createElement('canvas')};
    if(faceMask.map===map && faceMask.revision===selection.revision)return faceMask.canvas;
    const {width,height,ids}=map, mask=faceMask.canvas;
    if(mask.width!==width || mask.height!==height){
      mask.width=width;mask.height=height;faceMask.image=null;
    }
    const ctx=mask.getContext('2d');
    if(!faceMask.image){
      faceMask.image=ctx.createImageData(width,height);
      const pixels=faceMask.image.data;
      for(let k=0;k<pixels.length;k+=4){pixels[k]=189;pixels[k+1]=131;pixels[k+2]=255;}
    }
    const image=faceMask.image;
    // Test selection membership without hashing each viewport pixel.
    const {first,end}=selection.part;
    const marked=new Uint8Array(end-first);
    for(const id of selection.faces)marked[id-first]=1;
    const pixels=image.data;
    for(let i=0,k=3;i<ids.length;i++,k+=4)pixels[k]=marked[ids[i]-first]?105:0;
    ctx.putImageData(image,0,0);
    faceMask.map=map;faceMask.revision=selection.revision;
    return mask;
  }
  function paintShellSelection(selection){
    if(!selection || !sourceMesh){shellMask=null;return null;}
    if(editing || cameraInMotion())return null;
    if(shellMask?.selection!==selection || shellMask.source!==sourceMesh){
      const indices=new Uint32Array(selection.length*3);
      const source=sourceMesh.faces;
      for(let i=0;i<selection.length;i++){
        const from=selection[i]*3, to=i*3;
        indices[to]=source[from];indices[to+1]=source[from+1];indices[to+2]=source[from+2];
      }
      shellMask={selection,source:sourceMesh,indices,canvas:document.createElement('canvas')};
    }
    const pose=[viewWidth,viewHeight,sx,sy,az,polar,...camera,centerZ];
    if(shellMask.pose && pose.every((v,i)=>shellMask.pose[i]===v))return shellMask.canvas;
    const scale=Math.min(window.devicePixelRatio||1,Math.sqrt(2500000/(viewWidth*viewHeight)));
    const width=Math.ceil(viewWidth*scale),height=Math.ceil(viewHeight*scale);
    const mask=shellMask.canvas;
    if(!shellMask.covered || mask.width!==width || mask.height!==height){
      mask.width=width;mask.height=height;
      shellMask.covered=new Uint8Array(width*height);
      shellMask.image=mask.getContext('2d').createImageData(width,height);
    }
    const {covered,image}=shellMask, source=sourceMesh.xyz;
    covered.fill(0);
    if(projected?.length!==source.length)projected=new Float32Array(source.length);
    const p=projectMesh(source,projected,viewWidth*scale,viewHeight*scale,camera[0],camera[1],centerZ+camera[2]);
    rasterFaceIds(covered,null,width,height,p,shellMask.indices,0,0,source,null);
    const pixels=image.data;
    for(let i=0,k=0;i<covered.length;i++,k+=4){
      pixels[k]=189;pixels[k+1]=131;pixels[k+2]=255;pixels[k+3]=covered[i]?124:0;
    }
    mask.getContext('2d').putImageData(image,0,0);
    shellMask.pose=pose;
    return mask;
  }
  function drawBrowserRepairOutline(tool=faceSelectionTool()){
    if(inputChannel || !faceOutline)return;
    if(contactBoxAvailable() && !tool){
      if(contourOutline)contourOutline.style.display='none';
      canvas.style.cursor=drag && !drag.contacts?'grabbing':'crosshair';
      const box=contactStroke?.shape==='box' && contactStroke.moved && contactSelectionRect(contactStroke.start,contactStroke.end);
      faceOutline.hidden=!box;
      if(box){
        const [left,top,right,bottom]=box;
        faceOutline.dataset.mode='box-contacts';
        Object.assign(faceOutline.style,{left:left+'px',top:top+'px',width:(right-left)+'px',height:(bottom-top)+'px'});
      }
      if(contourOutline && contactPolygon){
        const {vertices}=contactPolygon, first=vertices[0];
        const near=nearContactFirst(vertices,contactHover);
        const preview=contactHover ? [...vertices,near?first:contactHover] : vertices;
        drawContour(preview,first,'polygon-contacts',preview.length>=3,near);
      }else if(contourOutline && contactStroke?.shape==='lasso'){
        drawContour(contactStroke.vertices,null,'lasso-contacts',contactStroke.vertices.length>=3);
      }
      return;
    }
    const shape=tool && repairShape(tool.mode), box=shape==='box';
    const p=repairStroke?.last??repairHover;
    const available=tool && (!drag || drag.repair);
    faceOutline.hidden=!(available && p && (shape==='brush' || box && repairStroke));
    canvas.style.cursor=tool ? 'crosshair' : '';
    if(contourOutline){
      contourOutline.style.display='none';
      if(available && shape==='polygon' && repairPolygon){
        const points=[...repairPolygon.points];
        if(p)points.push(p);
        const first=repairPolygon.points[0];
        const near=repairPolygon.points.length>=3 && repairHover && Math.hypot(repairHover[0]-first[0],repairHover[1]-first[1])<=repairPolygonClose;
        drawContour(points,first,tool.mode,points.length>=3,near);
      }else if(available && repairStroke){
        if(shape==='line')drawContour([repairStroke.start,repairStroke.last],null,tool.mode,false);
        if(shape==='lasso')drawContour(repairStroke.points,null,tool.mode,repairStroke.points.length>=3);
      }
    }
    if(faceOutline.hidden)return;
    const [x,y]=p, [ax,ay]=repairStroke?.start??p, r=tool.radius;
    faceOutline.dataset.mode=tool.mode;
    faceOutline.style.left=(box?Math.min(x,ax):x-r)+'px';
    faceOutline.style.top=(box?Math.min(y,ay):y-r)+'px';
    faceOutline.style.width=(box?Math.abs(x-ax):r*2)+'px';
    faceOutline.style.height=(box?Math.abs(y-ay):r*2)+'px';
  }
  function drawContour(points,start,mode,closed,near=false){
    contourOutline.style.display='';
    const [rim,edge,vertex]=contourOutline.children;
    const path='M'+points.map(point=>point.join(',')).join('L')+(closed?'Z':'');
    const contacts=mode.endsWith('contacts');
    const outline=contacts?'#10343d':'#342043';
    const color=contacts?'#8ce8ff':mode.endsWith('erase')?'#ffbaaa':'#e4caff';
    rim.setAttribute('d',path);
    rim.setAttribute('stroke',outline);
    edge.setAttribute('d',path);
    edge.setAttribute('stroke',color);
    edge.setAttribute('stroke-width',repairShape(mode)==='line'?repairLineRadius*2:1.5);
    edge.setAttribute('fill',closed?color:'none');
    vertex.style.display=start?'':'none';
    if(start){
      vertex.setAttribute('cx',start[0]);vertex.setAttribute('cy',start[1]);
      vertex.setAttribute('stroke',color);
      vertex.setAttribute('fill',near?color:outline);
    }
  }
  function beginRepairStroke(id,x,y,tool){
    const rect=canvas.getBoundingClientRect();
    viewWidth=Math.max(1,rect.width);viewHeight=Math.max(1,rect.height);
    updateProjection(viewWidth,viewHeight);
    if(repairPolygon && !sameRepairContext(repairPolygon,tool))repairPolygon=null;
    const start=[x,y], shape=repairShape(tool.mode);
    repairStroke={id,shape,context:repairContext(tool),start,last:start,points:[start],moved:false};
    if(shape==='brush')
      window.geometryDiagnostics.brushFaces(sweptFaceIds(repairVisibility(tool.part),start,start,tool.radius),tool.mode);
    drawBrowserRepairOutline(tool);
  }
  function finishRepairPolygon(tool,points=repairPolygon?.points){
    if(!repairPolygon || !sameRepairContext(repairPolygon,tool) || points?.length<3)return;
    repairPolygon=null;
    window.geometryDiagnostics.brushFaces(enclosedFaceIds(repairVisibility(tool.part),points),tool.mode);
    drawBrowserRepairOutline(tool);
  }
  function moveRepairStroke(id,x,y,finished,packet={}){
    const stroke=repairStroke, tool=faceSelectionTool();
    if(stroke?.id!==id || !sameRepairContext(stroke,tool))return;
    const next=[x,y], {shape}=stroke;
    const distance=Math.hypot(x-stroke.start[0],y-stroke.start[1]);
    stroke.moved ||= packet.moved || distance>3;
    let indices;
    if(shape==='brush' && (x!==stroke.last[0] || y!==stroke.last[1])){
      indices=sweptFaceIds(repairVisibility(tool.part),stroke.last,next,tool.radius);
    }else if(shape==='box' && finished && x!==stroke.start[0] && y!==stroke.start[1]){
      indices=boxedFaceIds(repairVisibility(tool.part),stroke.start,next);
    }else if(shape==='line' && finished && stroke.moved && distance){
      indices=sweptFaceIds(repairVisibility(tool.part),stroke.start,next,repairLineRadius);
    }else if(shape==='lasso'){
      if(!packet.points){
        for(const point of [...(packet.samples??[]),next]){
          const last=stroke.points.at(-1);
          if(point[0]!==last[0] || point[1]!==last[1])stroke.points.push(point);
        }
      }
      if(finished)indices=enclosedFaceIds(repairVisibility(tool.part),packet.points??stroke.points);
    }else if(shape==='polygon' && finished && !stroke.moved){
      repairPolygon??={context:stroke.context,points:[]};
      const points=repairPolygon.points, first=points[0];
      if(packet.finish || points.length>=3 && Math.hypot(x-first[0],y-first[1])<=repairPolygonClose){
        finishRepairPolygon(tool,packet.points??points);
      }else if(packet.points){
        repairPolygon.points=packet.points;
      }else if(!points.some(point=>point[0]===x && point[1]===y)){
        points.push(next);
      }
    }
    if(indices?.size)window.geometryDiagnostics.brushFaces(indices,tool.mode);
    stroke.last=next;
    if(finished)repairHover=next;
    drawBrowserRepairOutline(tool);
  }
  function stopRepairStroke(){
    if(!repairStroke)return;
    repairStroke=null;
    drawBrowserRepairOutline();
  }
  function cancelRepair(invalidate=true){
    if(!repairStroke && !repairPolygon)return false;
    repairPolygon=null;
    if(invalidate)++repairInputEpoch;
    endNavigation();redraw();
    return true;
  }
  function software(){
    softwareRender(xyz,faces,modelFaces,modelNormals,modelCavity);
  }
  function drawSoftwareSupportContacts({data,width,height},depth){
    if(editing || !renderSupportContacts?.length)return;
    const bias=supportContactDepthBias*projectionDepth(world.mesh?world.extent+worldCeiling:0);
    for(const {point,normal} of renderSupportContacts){
      if(sectionZ!==null && point[2]>sectionZ)continue;
      const [x,y,z]=project(point);
      const facing=dot(zAxis,normal);
      const slope=(facing<0?-1:1)*2/Math.max(Math.abs(facing),supportContactGrazingAngle);
      const dzX=-dot(xAxis,normal)*slope/(sx*width),dzY=dot(yAxis,normal)*slope/(sy*height);
      const cx=x*pixelX,cy=y*pixelY,r=.48*supportContactSize*pixelX,inner=.34*supportContactSize*pixelX;
      for(let py=Math.max(0,Math.floor(cy-r));py<Math.min(height,cy+r);py++){
        for(let px=Math.max(0,Math.floor(cx-r));px<Math.min(width,cx+r);px++){
          const dx=px+.5-cx,dy=py+.5-cy,d=dx*dx+dy*dy,k=py*width+px;
          const markerDepth=z+bias+dx*dzX+dy*dzY;
          if(d>r*r || markerDepth<=depth[k])continue;
          depth[k]=markerDepth;
          data[4*k]=d>inner*inner?43:255;
          data[4*k+1]=d>inner*inner?28:179;
          data[4*k+2]=d>inner*inner?15:56;
          data[4*k+3]=255;
        }
      }
    }
  }
  function softwareRender(xyz,faces,modelFaces,modelNormals,modelCavity){
    const w=canvas.width,h=canvas.height;
    if(!faces && !world.mesh){
      ctx.clearRect(0,0,viewWidth,viewHeight);
      if(!plate){ctx.fillStyle='#1b2528';ctx.fillRect(0,0,viewWidth,viewHeight);}
      return;
    }
    if(softwareImage?.width!==w || softwareImage.height!==h){
      softwareImage=ctx.createImageData(w,h);softwareDepth=new Float32Array(w*h);
    }
    const img=softwareImage,depth=softwareDepth;
    img.data.fill(0);depth.fill(-Infinity);
    if(world.mesh)world.raster(img,depth,worldProject,pixelX,pixelY);
    if(!faces){ctx.putImageData(img,0,0);return;}
    const p=projectedVertices(true);
    const basis=lightBasis(null),edited=editNormals?lightBasis(editNormals):basis;
    const tableLight=tableLightDirection(),tableHalf=resinTableHalf(tableLight);
    const viewNormals=new Float64Array(9);
    const lit=new Float64Array(3);
    const count=editing?modelFaces.length:faces.length;
    // Behind a translucent model, keep the nearest support color for compositing.
    const ranges=!editing && hollowMesh?.lattice?.ranges;
    const supportsFirst=(resinOpacity<1 || !!ranges) && count>modelFaces.length;
    let latticeRange=0;
    let supportPixels=null,span=0;
    for(let i=0;i<count;i+=3){
      const f=supportsFirst?(modelFaces.length+i)%count:i;
      if(supportsFirst && f===0)supportPixels=img.data.slice();
      while(f<modelFaces.length && highlight?.[span] && f>=highlight[span].end*3)span++;
      const a=faces[f]*3,b=faces[f+1]*3,c=faces[f+2]*3;
      const crossing=sectionZ!==null && (xyz[a+2]>sectionZ || xyz[b+2]>sectionZ || xyz[c+2]>sectionZ);
      if(crossing && xyz[a+2]>sectionZ && xyz[b+2]>sectionZ && xyz[c+2]>sectionZ)continue;
      const ax=p[a],ay=p[a+1], bx=p[b]-ax,by=p[b+1]-ay,cx=p[c]-ax,cy=p[c+1]-ay;
      const den=bx*cy-by*cx;if(Math.abs(den)<1e-8)continue;
      const left=Math.max(0,Math.floor(Math.min(ax,p[b],p[c]))),right=Math.min(w-1,Math.ceil(Math.max(ax,p[b],p[c])));
      const top=Math.max(0,Math.floor(Math.min(ay,p[b+1],p[c+1]))),bottom=Math.min(h-1,Math.ceil(Math.max(ay,p[b+1],p[c+1])));
      if(left>right || top>bottom)continue;
      const dz1=p[b+2]-p[a+2],dz2=p[c+2]-p[a+2];
      const isSupport=f>=modelFaces.length, dim=highlight?.[span]?.dim, cutter=!isSupport && !!highlight?.[span]?.cutter;
      let baseR=isSupport?255:dim?(resinRGB[0]+89)/2:resinRGB[0];
      let baseG=isSupport?171:dim?(resinRGB[1]+89)/2:resinRGB[1];
      let baseB=isSupport?71:dim?(resinRGB[2]+89)/2:resinRGB[2];
      if(overhangs && !isSupport){
        const ux=xyz[b]-xyz[a],uy=xyz[b+1]-xyz[a+1],uz=xyz[b+2]-xyz[a+2];
        const vx=xyz[c]-xyz[a],vy=xyz[c+1]-xyz[a+1],vz=xyz[c+2]-xyz[a+2];
        const nx=uy*vz-uz*vy,ny=uz*vx-ux*vz,nz=ux*vy-uy*vx;
        // Screen Y points down in the CPU renderer. Orient the visible face toward the camera.
        if((den<0?nz:-nz)<0 && nz*nz>=nx*nx+ny*ny){baseR=237;baseG=74;baseB=43;}
      }
      if(!isSupport && ranges)while(latticeRange<ranges.length && f>=ranges[latticeRange][1])latticeRange++;
      const shellOpacity=cutter ? 1 : !isSupport && ranges?.[latticeRange]?.[0]<=f ? .28 : resinOpacity;
      const clear=!isSupport && shellOpacity<1;
      const lighting=clear?clearResinLighting:resinLighting;
      const normals=isSupport?renderSupport.normals:modelNormals, axes=dim||isSupport?basis:edited;
      const start=3*(isSupport?f-modelFaces.length:f);
      const field=isSupport?null:modelCavity;
      const hasRecess=field && (field[start]>0 || field[start+1]>0 || field[start+2]>0
        || field[start+3]>0 || field[start+4]>0 || field[start+5]>0
        || field[start+6]>0 || field[start+7]>0 || field[start+8]>0);
      for(let corner=0;corner<3;corner++){
        const i=start+corner*3,nx=normals[i],ny=normals[i+1],nz=normals[i+2];
        let x=axes[0][0]*nx+axes[0][1]*ny+axes[0][2]*nz;
        let y=axes[1][0]*nx+axes[1][1]*ny+axes[1][2]*nz;
        let z=axes[2][0]*nx+axes[2][1]*ny+axes[2][2]*nz;
        const sign=(den<0?1:-1)/(Math.hypot(x,y,z)||1);
        x*=sign;y*=sign;z*=sign;
        viewNormals[corner*3]=x;viewNormals[corner*3+1]=y;viewNormals[corner*3+2]=z;
      }
      // Common STL faces have one normal: shade once, regardless of pixel area.
      const flat=viewNormals[0]===viewNormals[3]&&viewNormals[0]===viewNormals[6]
        &&viewNormals[1]===viewNormals[4]&&viewNormals[1]===viewNormals[7]
        &&viewNormals[2]===viewNormals[5]&&viewNormals[2]===viewNormals[8];
      if(flat)lighting(viewNormals[0],viewNormals[1],viewNormals[2],lit,tableLight,tableHalf,shellOpacity);
      // Clip rows against barycentric half planes before the exact pixel test.
      const du=cy/den,dv=-by/den;
      for(let y=top;y<=bottom;y++){
        const rowDY=y+.5-ay,rowDX=left+.5-ax;
        const u0=(rowDX*cy-rowDY*cx)/den,v0=(rowDY*bx-rowDX*by)/den;
        let lo=0,hi=right-left;
        if(du>0)lo=Math.max(lo,-u0/du);else if(du<0)hi=Math.min(hi,-u0/du);else if(u0<0)continue;
        if(dv>0)lo=Math.max(lo,-v0/dv);else if(dv<0)hi=Math.min(hi,-v0/dv);else if(v0<0)continue;
        const dw=-du-dv,w0=1-u0-v0;
        if(dw>0)lo=Math.max(lo,-w0/dw);else if(dw<0)hi=Math.min(hi,-w0/dw);else if(w0<0)continue;
        // Expand one pixel so roundoff cannot remove a boundary sample.
        const rowLeft=Math.max(left,left+Math.floor(lo)-1),rowRight=Math.min(right,left+Math.ceil(hi)+1);
        for(let x=rowLeft;x<=rowRight;x++){
        const dx=x+.5-ax,dy=y+.5-ay,u=(dx*cy-dy*cx)/den,v=(dy*bx-dx*by)/den;
        if(u<0||v<0||u+v>1)continue;
        if(crossing && xyz[a+2]+u*(xyz[b+2]-xyz[a+2])+v*(xyz[c+2]-xyz[a+2])>sectionZ)continue;
        const z=p[a+2]+u*dz1+v*dz2,k=y*w+x;if(z<=depth[k])continue;depth[k]=z;
        // Match GLSL normal interpolation; flat triangles reuse their lighting.
        if(!flat)lighting(
          viewNormals[0]+u*(viewNormals[3]-viewNormals[0])+v*(viewNormals[6]-viewNormals[0]),
          viewNormals[1]+u*(viewNormals[4]-viewNormals[1])+v*(viewNormals[7]-viewNormals[1]),
          viewNormals[2]+u*(viewNormals[5]-viewNormals[2])+v*(viewNormals[8]-viewNormals[2]),lit,tableLight,tableHalf,shellOpacity);
        let shade=1;
        if(hasRecess){
          const w0=1-u-v;
          const recess=Math.max(0,w0*field[start]+u*field[start+3]+v*field[start+6],
            w0*field[start+1]+u*field[start+4]+v*field[start+7],
            w0*field[start+2]+u*field[start+5]+v*field[start+8]);
          shade-=.27*recess*recess;
        }
        if(cutter){
          const stripe=(x+y)%12>=6, tone=(stripe?188:89)*(dim?.8:1);
          baseR=baseG=baseB=tone;
        }
        const alpha=clear?lit[2]:1;
        const light=lit[0]*(clear?1:1-lit[1]/255)*shade,shine=lit[1]*shade;
        img.data[4*k]=baseR*light+shine;img.data[4*k+1]=baseG*light+shine;img.data[4*k+2]=baseB*light+shine;img.data[4*k+3]=alpha*255;
        if(alpha<1 && supportPixels?.[4*k+3]){
          for(let ch=0;ch<3;ch++){
            const j=4*k+ch;
            img.data[j]=img.data[j]*alpha+supportPixels[j]*(1-alpha);
          }
          img.data[4*k+3]=255;
        }
        }
      }
    }
    drawSoftwareSupportContacts(img,depth);
    ctx.putImageData(img,0,0);
    if(!plate){
      ctx.save();ctx.globalCompositeOperation='destination-over';ctx.fillStyle='#1b2528';
      ctx.fillRect(0,0,viewWidth,viewHeight);ctx.restore();
    }
    if(sectionZ===null && showEditableSupportMarks())for(const point of points){
      if(faceHidden(point[0]))continue;
      const [x,y,z]=project(location(point));
      if(z+radius*.008<depth[Math.floor(y*pixelY)*w+Math.floor(x*pixelX)])continue;
      const selected=editContacts && !contactBatch && points[selectedContact]===point;
      ctx.beginPath();ctx.arc(x,y,selected?7:5,0,2*Math.PI);ctx.fillStyle=selected?'#fff':'#ffb338';ctx.fill();ctx.strokeStyle='#493321';ctx.stroke();
    }
    if(sectionZ===null)for(const point of supportRegion?.marks??[]){
      const [x,y,z]=project(location(point));
      if(z+radius*.008<depth[Math.floor(y*pixelY)*w+Math.floor(x*pixelX)])continue;
      ctx.beginPath();ctx.arc(x,y,5,0,2*Math.PI);ctx.fillStyle='#5ddfff';ctx.fill();ctx.strokeStyle='#10343d';ctx.stroke();
    }
  }
  let shadow=null;
  function drawShadow(ctx,light,floor){
    if(!shadow){
      const shadowVertices=visible && editing?xyz.subarray(0,modelXYZ.length):xyz;
      shadow=plateShadowTexture(shadowVertices,
        faces,visible && editing?sourceMesh.faces.length:faces.length,floor,editing||sectionZ!==null?176:448,sectionZ);
      if(!shadow)return;
      shadow.anchorX=xyz[0];shadow.anchorY=xyz[1];
    }
    const {canvas:mask,left,bottom,mmPerTexel}=shadow;
    const origin=project([left+(xyz[0]-shadow.anchorX),bottom+(xyz[1]-shadow.anchorY),floor]);
    const px=sx*viewWidth/2*mmPerTexel,py=-sy*viewHeight/2*mmPerTexel;
    ctx.transform(xAxis[0]*px,yAxis[0]*py,xAxis[1]*px,yAxis[1]*py,origin[0],origin[1]);
    ctx.globalAlpha=resinOpacity*(light ? .33 : .46)*Math.min(1,zAxis[2]*12);
    ctx.drawImage(mask,0,0);
  }
  function updateProjection(w,h){
    const ca=Math.cos(az),sa=Math.sin(az),cp=Math.cos(polar),sp=Math.sin(polar);
    xAxis=[-sa,ca,0];yAxis=[-ca*sp,-sa*sp,cp];zAxis=[ca*cp,sa*cp,sp];
    if(plate&&!faces){radius=Math.hypot(...bed)/2;centerZ=0;}
    if(pendingWorldView){
      applyWorldView(pendingWorldView);
      if(token || !worldAwaitModel)pendingWorldView=null;
    }
    sy=zoom*.90/radius*Math.min(1,w/h);sx=sy*h/w;
  }
  let sentSection=null;
  function render(){
    frame=0;const rect=canvas.getBoundingClientRect();
    if(cameraMove)advanceCamera();
    if(pendingShading && !cameraInMotion()){
      const apply=pendingShading;
      pendingShading=null;apply();
    }
    const w=Math.max(1,rect.width),h=Math.max(1,rect.height);
    viewWidth=w;viewHeight=h;
    if((contactStroke || contactPolygon) && !contactGestureCurrent(contactStroke??contactPolygon))cancelContactGesture();
    // Bound the backing stores on large multi-monitor desktops (16 megapixels).
    const resolution=Math.min(window.devicePixelRatio||1, Math.sqrt(16777216/(w*h)));
    const width=Math.max(1,Math.round(w*resolution)),height=Math.max(1,Math.round(h*resolution));
    if(!nativeScene && (canvas.width!==width||canvas.height!==height)){canvas.width=width;canvas.height=height;}
    pixelX=width/w;pixelY=height/h;
    if(ctx)ctx.setTransform(pixelX,0,0,pixelY,0,0);
    updateProjection(w,h);
    gpu?.syncWorld(world.mesh);
    updateCube?.(xAxis,yAxis,zAxis,az,polar);
    const bottomView=Math.abs(polar+Math.PI/2)<1e-6;
    const isoView=Math.abs(polar-isoAngle)<1e-6 && Math.cos(az-isoAzimuth)>1-1e-10;
    const currentView=bottomView?'bottom':isoView?'iso':'free';
    if(currentView!==lastView){
      isoButton?.setAttribute('aria-pressed',String(isoView));
      bottomButton?.setAttribute('aria-pressed',String(bottomView));
      lastView=currentView;
    }
    const floor=worldFloor();
    if(nativeScene){
      const corners=[[-1,-1],[1,-1],[1,1],[-1,1]];
      const plane=(z,expand=1,dx=0,dy=0)=>corners.map(([x,y])=>{
        const [px,py]=project([x*bed[0]/2*expand-offset[0]+dx,y*bed[1]/2*expand-offset[1]+dy,z]);
        return [2*px/w-1,1-2*py/h];
      });
      let footprint=null;
      if(faces && zAxis[2]>0){
        if(!shadow){
          shadow=plateShadowMap(visible && editing?xyz.subarray(0,modelXYZ.length):xyz,faces,
            visible && editing?sourceMesh.faces.length:faces.length,floor,editing||sectionZ!==null?176:448,sectionZ);
          if(shadow){shadow.anchorX=xyz[0];shadow.anchorY=xyz[1];nativeScene.shadow(shadow);}
        }
        if(shadow)footprint={size:[shadow.width,shadow.height],
          bounds:[shadow.left+xyz[0]-shadow.anchorX+offset[0],shadow.bottom+xyz[1]-shadow.anchorY+offset[1],
            shadow.width/shadow.scale,shadow.height/shadow.scale],
          opacity:resinOpacity*Math.min(1,zAxis[2]*12)};
      }
      const neighbors=world.beds.filter(b=>b.i!==world.active).map(({at:[x,y]})=>({
        top:plane(floor,1,x,y),base:plane(floor-1.6,1,x,y)}));
      nativeScene.begin({neighbors,top:plane(floor),base:plane(floor-1.6),size:bed,eye:zAxis,footprint,
        underlay:zAxis[2]>.015?plane(floor-3,1.35,1.5,1):null,
        light:document.documentElement.dataset.appearance==='light',grid:document.documentElement.dataset.bedGrid!=='off'},rect,!faces && !world.mesh);
    }else if(plate){
      if(plate.width!==width||plate.height!==height){plate.width=width;plate.height=height;}
      drawLiquidBed(plate,p=>project([p[0]-offset[0],p[1]-offset[1],p[2]]),[xAxis,yAxis,zAxis],bed,floor,sx*w/2,
        faces && zAxis[2]>0 ? (ctx,light)=>drawShadow(ctx,light,floor) : null);
      for(const {i,at} of world.beds)if(i!==world.active)
        drawLiquidBed(plate,p=>worldProject([p[0]+at[0],p[1]+at[1],p[2]]),[xAxis,yAxis,zAxis],bed,0,sx*w/2,null,false);
    }
    let ruler=null;
    if(inputChannel || scaleBar){
      const pixelsPerMm=sx*w/2,length=screenScaleMm(pixelsPerMm);
      ruler={width:length*pixelsPerMm,label:scaleLabel.format(length)+' мм'};
      if(!inputChannel){
        scaleBar.style.width=ruler.width+'px';
        if(scaleBar.textContent!==ruler.label)scaleBar.textContent=ruler.label;
      }
    }
    if(gpu)gpu.draw();else if(ctx)software();
    nativeScene?.present();
    const measure=projectedMeasurement();
    const brush=faceSelectionTool(), repairSelection=window.geometryDiagnostics?.brushSelection;
    if((repairStroke && !sameRepairContext(repairStroke,brush)) ||
       (repairPolygon && !sameRepairContext(repairPolygon,brush)))cancelRepair();
    if(!brush && !repairSelection){faceIdMap=null;faceMask=null;}
    const repairMask=paintShellSelection(window.geometryDiagnostics?.shellFaces)??paintRepairSelection(repairSelection);
    drawBrowserRepairOutline(brush);
    const paths=meshDiagnostics().concat(supportOverlayPaths(),surfaceMarkPaths(),contactBatchPaths());
    drawSceneOverlay(w,h,inputChannel?null:measure,inputChannel?[]:paths,repairMask);
    const plateLabels=[];
    if(world.beds.length>1)for(const {i,at,name} of world.beds){
      const corners=world.corners(at,worldProject);
      const [x,y]=worldProject([at[0],at[1]-bed[1]/2-3,0]);
      plateLabels.push([x,y,name]);
      if(i===world.active){
        const path='M'+corners.map(([px,py])=>px.toFixed(2)+' '+py.toFixed(2)).join('L')+'Z';
        const rim={path,color:'#ed843d',width:2};
        if(inputChannel)paths.push(rim);
        else if(plate)drawOverlayPath(plate.getContext('2d'),rim);
      }
      if(!inputChannel && plate){
        const c=plate.getContext('2d');c.save();c.fillStyle='#f4f4f4';c.textAlign='center';c.font='bold 12px sans-serif';c.fillText(name,x,y,150);c.restore();
      }
    }
    const shapes=tableTools?.draw(!!inputChannel);
    if(inputChannel){
      // A camera move changes the projection, while the section stays in plane coordinates.
      const plane=shapes?.find(item=>item.kind==='plane');
      const section=plane?.segments??null;
      if(plane && section===sentSection)delete plane.segments;
      sentSection=rect.width && rect.height?section:null;
      const bounds=el=>{const b=el.getBoundingClientRect();return [b.left-rect.left,b.top-rect.top,b.width,b.height];};
      inputChannel.postMessage(JSON.stringify(rect.width && rect.height ? {
        token:token??null,tool:tableTools?.name??'orbit',page:[innerWidth,innerHeight],
        rect:[rect.left,rect.top,w,h],cube:bounds(cube),axes:[xAxis,yAxis,zAxis],
        ruler,measure,paths,plateLabels,selection:tableTools?.selectionRect??null,
        faceSelection:brush?[brush.mode,brush.radius,repairInputEpoch]:null,contactBatch:!!contactBoxAvailable(),
        contactShape:contactSelectionShape,contactEpoch:currentContactEpoch(),
        trianglePicking:repairViewport && !!window.geometryDiagnostics?.trianglePicking,
        through:bounds(document.getElementById('lowestFace')),shapes:shapes||[],
        dark:document.documentElement.dataset.appearance==='dark',enabled:!canvas.closest('fieldset:disabled')
      }:null));
    }
  }
  function redraw(){if(!frame)frame=requestAnimationFrame(render);}
  function pick(x,y,ids=sourceMesh.faces){
    // Resolve the foremost intersection, including occlusion by other mesh parts.
    const p=projectedVertices();let hit=null,best=-Infinity;
    for(let f=0;f<ids.length;f+=3){
      if(faceHidden(f/3))continue;
      const a=ids[f]*3,b=ids[f+1]*3,c=ids[f+2]*3;
      const bx=p[b]-p[a],by=p[b+1]-p[a+1],cx=p[c]-p[a],cy=p[c+1]-p[a+1];
      const dx=x-p[a],dy=y-p[a+1],det=bx*cy-by*cx;if(Math.abs(det)<1e-9)continue;
      const u=(dx*cy-dy*cx)/det,v=(dy*bx-dx*by)/det;if(u<0||v<0||u+v>1)continue;
      if(sectionZ!==null && xyz[a+2]*(1-u-v)+xyz[b+2]*u+xyz[c+2]*v>sectionZ)continue;
      const z=p[a+2]*(1-u-v)+p[b+2]*u+p[c+2]*v;
      if(z>best){best=z;hit=[f/3,u,v];}
    }
    return hit;
  }
  function contactBoxAvailable(){
    return contactBatch && editContacts && manual && !drain && !plateLocked && sourceMesh && sectionZ===null &&
      (!tableTools || tableTools.placingPoints?.()) && !canvas.closest('fieldset:disabled');
  }
  let contactDepthScene=null;
  function contactVisibility(indices,start=null,end=null,moved=false,inside=null){
    if(!contactBoxAvailable())return [];
    let front=null;
    return contactHits(indices,[viewWidth,viewHeight],index=>{
      const mark=points[index];
      return mark && mark[0]>=0 && mark[0]*3+2<sourceMesh.faces.length && !faceHidden(mark[0]) ?
        project(location(mark)) : null;
    },([x,y,z])=>{
      front??=contactFrontDepth();
      return z+Math.max(1e-5,radius*1e-6)>=front(x,y);
    },start,end,moved,inside);
  }
  function contactFrontDepth(){
    const floor=worldFloor();
    const pose=[xyz,faces,world.mesh,viewWidth,viewHeight,sx,sy,az,polar,...camera,centerZ,...offset,floor];
    if(contactDepthScene && pose.every((value,i)=>value===contactDepthScene.pose[i]))return contactDepthScene.front;
    const vertices=projectMesh(xyz,new Float32Array(xyz.length),viewWidth,viewHeight,camera[0],camera[1],centerZ+camera[2]);
    const index=projectedDepth(vertices,faces);
    let neighbors=null;
    if(world.mesh){
      const {xyz:mesh}=world.mesh;
      neighbors=projectedDepth(projectMesh(mesh,new Float32Array(mesh.length),viewWidth,viewHeight,
        camera[0]+offset[0],camera[1]+offset[1],centerZ+camera[2]-floor),null);
    }
    const front=neighbors ? (x,y)=>Math.max(index(x,y),neighbors(x,y)) : index;
    contactDepthScene={pose,front};
    return front;
  }
  function contactBatchPaths(){
    if(!contactBoxAvailable()){contactDepthScene=null;return [];}
    if(!selectedContacts.size || cameraInMotion())return [];
    const circles=contactVisibility(selectedContacts).map(index=>{
      const [x,y]=project(location(points[index]));
      return circlePath(x,y,7);
    });
    return circles.length ? [{path:circles.join(''),color:'#8ce8ff',outline:'#10343d',width:1.75,outlineWidth:3.75}] : [];
  }
  function repairBoundaryAt(x,y,tool){
    if(!tool.corners.length)return null;
    const {ids,depth,width,height,scale}=repairVisibility(tool.part);
    const p=projectedVertices(), tolerance=3/(sx*viewWidth);
    return pickRepairBoundary(tool.corners,sourceMesh.faces,p,x,y,(px,py,z,corner)=>{
      const ix=Math.floor(px*scale),iy=Math.floor(py*scale);
      if(ix<0 || iy<0 || ix>=width || iy>=height)return true;
      const index=iy*width+ix;
      return ids[index]!==Math.floor(corner/3) && depth[index]>z+tolerance;
    });
  }
  function rememberMarks(previousMode){beforeMarkEdit(points,drains,token,previousMode,supportLinks);}
  function sameAnchor(a,b){return a.slice(0,3).every((n,i)=>n===b[i]);}
  function retargetLinks(previous,replacement){
    const dependent=(link,key)=>(key==='target'||link.kind==='brace') && sameAnchor(link[key],previous);
    supportLinks=supportLinks.map(link=>{
      const mapped={...link};
      for(const key of ['source','target'])if(dependent(link,key))mapped[key]=replacement.slice(0,3);
      return mapped;
    }).filter(link=>link.kind==='branch'||!sameAnchor(link.source,link.target));
  }
  function removeContacts(indices){
    if(plateLocked || !indices.size)return false;
    const remaining=[],removedAnchors=new Set();
    const anchor=mark=>mark.slice(0,3).join(',');
    let nextSelection=-1;
    const nextBatch=[];
    for(const [index,mark] of points.entries()){
      if(indices.has(index)){
        removedAnchors.add(anchor(mark));
        continue;
      }
      if(index===selectedContact)nextSelection=remaining.length;
      if(selectedContacts.has(index))nextBatch.push(remaining.length);
      remaining.push(mark);
    }
    if(remaining.length===points.length)return false;
    rememberMarks();
    for(const mark of remaining)removedAnchors.delete(anchor(mark));
    supportLinks=supportLinks.filter(link=>!removedAnchors.has(anchor(link.target)) &&
      (link.kind==='branch' || !removedAnchors.has(anchor(link.source))));
    points=remaining;
    selectedContact=nextSelection>=0 || selectedContact<0 ? nextSelection :
      Math.min(selectedContact,points.length-1);
    selectedContacts.clear();
    for(const index of nextBatch)selectedContacts.add(index);
    movingContact=false;
    if(!points.length)endContactEdit();
    changed();redraw();
    return true;
  }
  function removeContact(index){return removeContacts(new Set([index]));}
  let drag=null,contactStroke=null,contactPolygon=null,contactHover=null;
  let contactEpoch=0,nativeContactContext=null;
  function contactGestureContext(){
    const {left,top,width,height}=canvas.getBoundingClientRect();
    return [token,sourceMesh,points,xyz,faces,hiddenFaces,tableTools?.name,contactSelectionShape,
      left,top,width,height,az,polar,zoom,centerZ,radius,...camera,...offset,world.mesh];
  }
  function currentContactEpoch(){
    const context=contactBoxAvailable() ? contactGestureContext() : [];
    if(!nativeContactContext || nativeContactContext.length!==context.length ||
       context.some((value,i)=>value!==nativeContactContext[i])){
      nativeContactContext=context;
      ++contactEpoch;
    }
    return contactEpoch;
  }
  function contactGestureCurrent(gesture){
    return contactBoxAvailable() && !faceSelectionTool() && contactGestureContext().every((value,i)=>value===gesture.context[i]);
  }
  function beginContactStroke(x,y,modifiers){
    if(contactPolygon && !contactGestureCurrent(contactPolygon))contactPolygon=null;
    const start=[x,y];
    contactStroke={start,end:start,vertices:[start],moved:false,shape:contactSelectionShape,
      context:contactGestureContext(),operation:contactOperation(modifiers)};
  }
  function nearContactFirst(vertices,cursor){
    return cursor && vertices.length>=3 && Math.hypot(cursor[0]-vertices[0][0],cursor[1]-vertices[0][1])<=repairPolygonClose;
  }
  function clampContactPoint([x,y]){
    return [Math.max(0,Math.min(x,viewWidth)),Math.max(0,Math.min(y,viewHeight))];
  }
  function moveContactStroke(x,y,moved,samples=[]){
    const stroke=contactStroke;
    if(!stroke || !contactGestureCurrent(stroke)){cancelContactGesture();return;}
    const end=clampContactPoint([x,y]);
    stroke.moved ||= moved ?? Math.hypot(x-stroke.start[0],y-stroke.start[1])>3;
    stroke.end=end;
    if(stroke.shape==='polygon')contactHover=end;
    else if(stroke.shape==='lasso'){
      for(const sample of [...samples,[x,y]]){
        const point=clampContactPoint(sample),last=stroke.vertices.at(-1);
        if(point[0]!==last[0] || point[1]!==last[1])stroke.vertices.push(point);
      }
    }
    drawBrowserRepairOutline();
  }
  function applyContactContour(vertices,operation){
    const inside=contactContourRegion(vertices);
    if(inside)selectContacts(contactVisibility(points.keys(),null,null,false,inside),operation);
  }
  function finishContactPolygon(){
    const polygon=contactPolygon;
    if(!polygon || polygon.vertices.length<3)return;
    contactPolygon=null;contactHover=null;
    if(contactGestureCurrent(polygon))applyContactContour(polygon.vertices,polygon.operation);
    drawBrowserRepairOutline();
  }
  function finishContactStroke(x,y,moved,samples){
    moveContactStroke(x,y,moved,samples);
    if(!contactStroke)return;
    const {start,end,moved:expanded,operation,shape,vertices,context}=contactStroke;
    contactStroke=null;
    if(shape==='box')selectContacts(contactVisibility(points.keys(),expanded?start:end,end,expanded),operation);
    else if(shape==='lasso')applyContactContour(vertices,operation);
    else if(!expanded){
      contactPolygon??={context,operation,vertices:[]};
      const {vertices}=contactPolygon;
      if(nearContactFirst(vertices,end))finishContactPolygon();
      else if(!vertices.some(([px,py])=>px===end[0] && py===end[1]))vertices.push(end);
    }
  }
  function cancelContactGesture(){
    if(!contactStroke && !contactPolygon)return false;
    contactPolygon=null;contactHover=null;
    nativePointer=null;
    endNavigation();
    drawBrowserRepairOutline();
    return true;
  }
  function invalidateContactGesture(){
    nativeContactContext=null;
    cancelContactGesture();
  }
  const stage=canvas.parentElement;
  const onScene=target=>target===canvas || !!target.closest('#gizmo');
  const onEmptyBed=target=>target===stage && document.body.classList.contains('empty');
  function shiftCamera(dx,dy,rect){
    const right=2*dx/(rect.width*sx),up=-2*dy/(rect.height*sy);
    for(let i=0;i<3;i++)camera[i]+=right*xAxis[i]+up*yAxis[i];
  }
  function startNavigation(e){
    if(!onScene(e.target) && !(e.button===1 && onEmptyBed(e.target)))return;
    if(!e.isPrimary || drag || tableTools?.dragging() || e.button<0 || e.button>2)return;
    const rect=canvas.getBoundingClientRect();
    const brush=e.button===0 && e.target===canvas && faceSelectionTool();
    const batch=e.button===0 && e.target===canvas && !brush && contactBoxAvailable();
    const contacts=batch && !e.altKey;
    if(!brush)cancelRepair();
    if(!contacts)cancelContactGesture();
    canvas.focus({preventScroll:true});
    canvas.setPointerCapture(e.pointerId);
    drag={id:e.pointerId,button:e.button,x:e.clientX,y:e.clientY,az,polar,moved:false,
      repair:!!brush,contacts,noTap:batch};
    if(brush)beginRepairStroke(e.pointerId,e.clientX-rect.left,e.clientY-rect.top,brush);
    if(contacts)beginContactStroke(e.clientX-rect.left,e.clientY-rect.top,{shift:e.shiftKey,ctrl:e.ctrlKey});
    e.preventDefault();
  }
  function navigate(e){
    if(drag.contacts){
      const rect=canvas.getBoundingClientRect();
      const samples=contactStroke?.shape==='lasso' ? e.getCoalescedEvents?.().map(
        sample=>[sample.clientX-rect.left,sample.clientY-rect.top]) : undefined;
      moveContactStroke(e.clientX-rect.left,e.clientY-rect.top,undefined,samples);
      return;
    }
    if(drag.repair){
      const rect=canvas.getBoundingClientRect();
      const samples=repairStroke?.shape==='lasso' ? e.getCoalescedEvents?.().map(
        sample=>[sample.clientX-rect.left,sample.clientY-rect.top]) : undefined;
      moveRepairStroke(e.pointerId,e.clientX-rect.left,e.clientY-rect.top,false,{samples});
      return;
    }
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    if(Math.hypot(dx,dy)>3)drag.moved=true;
    if(!drag.moved)return;
    moveView(drag.button===1?'pan':'orbit',drag,e.clientX,e.clientY);
  }
  function moveView(action,start,x,y,gtkTick=false){
    const dx=x-start.x,dy=y-start.y;
    if(action==='pan'){
      if(!dx && !dy)return;
      const rect=canvas.getBoundingClientRect();
      if(!rect.width || !rect.height)return;
      updateProjection(rect.width,rect.height);
      shiftCamera(-dx,-dy,rect);
      start.x=x;start.y=y;
    }else{
      az=start.az-dx*.01;polar=Math.min(Math.PI/2,Math.max(-Math.PI/2,start.polar+dy*.01));
    }
    navigating=true;
    // GTK already coalesces drag motion. Submit that pose now so
    // the GLArea can paint without waiting for a second WebKit animation tick.
    if(gtkTick && nativeScene){
      if(frame)cancelAnimationFrame(frame);
      render();
    }else redraw();
  }
  function endNavigation(){
    if(navigating){navigating=false;redraw();}
    const id=drag?.id,wasContactGesture=!!contactStroke || drag?.contacts;
    contactStroke=null;
    drag=null;
    stopRepairStroke();
    if(id!==undefined && canvas.hasPointerCapture(id))canvas.releasePointerCapture(id);
    if(wasContactGesture)drawBrowserRepairOutline();
  }
  window.addEventListener('blur',()=>{
    // GTK owns focus and gesture cancellation while drawing a native contour.
    if(inputChannel && (contactStroke || repairPolygon || ['line','polygon','lasso'].includes(repairStroke?.shape)))return;
    if(!cancelContactGesture() && !cancelRepair())endNavigation();
  });
  canvas.addEventListener('keydown',e=>{
    if(e.key==='Escape'){
      if(!cancelContactGesture() && !cancelRepair())return;
    }else if(!inputChannel && e.key==='Enter' && contactPolygon && !contactStroke){
      finishContactPolygon();
    }else if(!inputChannel && e.key==='Enter' && repairPolygon && !repairStroke){
      finishRepairPolygon(faceSelectionTool());
    }else return;
    e.preventDefault();e.stopImmediatePropagation();
  });
  function finishNavigation(e){
    if(drag?.id!==e.pointerId)return;
    if(drag.contacts){
      const rect=canvas.getBoundingClientRect();
      finishContactStroke(e.clientX-rect.left,e.clientY-rect.top);
      endNavigation();
      return;
    }
    if(drag.repair){
      const rect=canvas.getBoundingClientRect();
      moveRepairStroke(e.pointerId,e.clientX-rect.left,e.clientY-rect.top,true);
      endNavigation();
      return;
    }
    navigate(e);
    const {moved,button,noTap}=drag;
    endNavigation();
    if(!moved && !noTap && button!==1){
      const rect=canvas.getBoundingClientRect();
      tap(e.clientX-rect.left,e.clientY-rect.top,button);
    }
  }
  function tap(x,y,button){
    const triangle=repairViewport && window.geometryDiagnostics?.trianglePicking;
    if(triangle){
      if(button===0)window.geometryDiagnostics.pickTriangleEdge(repairBoundaryAt(x,y,triangle));
      return;
    }
    if(button===0 && world.beds.length>1 && !get('plateSelect').matches(':disabled')){
      const hit=faces && pick(x,y);
      const depth=hit?project(location(hit))[2]:-Infinity;
      const target=world.pick(x,y,worldProject,depth);
      if(target!==world.active){window.plateBarAction('plateSelect',target,world.active);return;}
    }
    const measuring=tableTools?.measuring?.() && !pickingSupportRegion;
    const pickingText=window.solidTools?.picking;
    const pickingRepair=window.geometryDiagnostics?.picking;
    if((!manual&&!drain&&!plate&&!pickingSupportRegion&&!measuring&&!pickingText&&!pickingRepair)||!faces||canvas.closest('fieldset:disabled'))return;
    if(pickingRepair){
      if(button===0)window.geometryDiagnostics.pickFace(pick(x,y)?.[0]??-1);
      return;
    }
    if(window.supportConnectionTools?.picking){
      if(button===0)window.supportConnectionTools.pick(x,y);
      return;
    }
    if(pickingText){
      if(button===0)window.solidTools.pickFace(pick(x,y));
      return;
    }
    if(measuring){
      const hit=button===0 && pick(x,y,modelFaces);
      if(hit)takeMeasurement(hit);
      return;
    }
    if(plateLocked){
      if(button===0)canvas.dispatchEvent(new CustomEvent('pickface',{detail:pick(x,y)?.[0]??-1}));
      return;
    }
    if(tableTools?.cutTap?.(x,y,button))return;
    if(pickingSupportRegion && button===0){
      canvas.dispatchEvent(new CustomEvent('pickregion',{detail:pick(x,y)?.[0]??-1}));
      return;
    }
    if(button===0 && manual && !drain && !editContacts && selectSupportStem?.(x,y))return;
    const hit=pick(x,y);
    if(!drain && !(manual && (!tableTools || tableTools.placingPoints()))){
      if(button===0)canvas.dispatchEvent(new CustomEvent('pickface',{detail:hit?.[0]??-1}));
      return;
    }
    if(!hit)return;
    if(drain){
      if(button===2){
        let best=14,idx=-1;const surface=project(location(hit))[2];
        drains.forEach((q,i)=>{if(faceHidden(q[0]))return;const [px,py,z]=project(location(q)),d=Math.hypot(x-px,y-py);
          if(d<best&&z>=surface-radius*.05){best=d;idx=i;}});
        if(idx<0)return;rememberMarks();drains.splice(idx,1);
      }else{
        if(drainDirection?.value==='view'){
          const direction=directionAlongView(hit);
          if(!direction){status('Поверните модель под менее острым углом к поверхности.');return;}
          hit.push(...direction);
        }
        rememberMarks();drains.push(hit);
      }
      changed();redraw();return;
    }
    if(contactBatch)return;
    if(editContacts && movingContact){
      if(button!==0 || selectedContact<0)return;
      rememberMarks();
      retargetLinks(points[selectedContact],hit);
      points[selectedContact]=[...hit,...points[selectedContact].slice(3)];
      movingContact=false;changed();redraw();return;
    }
    if(button===2 || editContacts){
      let best=14,idx=-1;const surface=project(location(hit))[2];
      points.forEach((q,i)=>{if(faceHidden(q[0]))return;const [px,py,z]=project(location(q)),d=Math.hypot(x-px,y-py);
        if(d<best&&z>=surface-radius*.05){best=d;idx=i;}});
      if(idx<0)return;
      if(editContacts){
        if(button===0){selectedContact=idx;controls();redraw();}
        return;
      }
      removeContact(idx);return;
    }else{rememberMarks();points.push(hit);}
    changed();redraw();
  }
  function zoomAt(x,y,delta,mode){
    if(repairStroke || tableTools?.dragging() || !delta)return;
    cancelContactGesture();
    cancelRepair();
    cameraMove=null;
    const rect=canvas.getBoundingClientRect();
    if(!rect.width || !rect.height)return;
    updateProjection(rect.width,rect.height);
    const unit=mode===1?16:mode===2?rect.height:1;
    const minZoom=world.beds.length>1?Math.min(.3,radius/(fitWorld().extent*3)):plate&&faces?Math.min(.3,radius/Math.hypot(...bed)):.3;
    const next=Math.min(12,Math.max(minZoom,zoom*Math.exp(-delta*unit*.0015)));
    if(next===zoom)return;
    // Orthographic zoom anchors the entire ray through the pointer, at any depth.
    // Use the current zoom even for several wheel events before the next frame.
    const shift=1-zoom/next;
    shiftCamera((x-rect.left-rect.width/2)*shift,(y-rect.top-rect.height/2)*shift,rect);
    if(cavityCancel || pendingShading || window.geometryDiagnostics?.brushSelection || window.geometryDiagnostics?.shellFaces){
      clearZoomTimer();
      zoomTimer=setTimeout(()=>{zoomTimer=null;redraw();},120);
    }
    zoom=next;redraw();
  }
  if(!inputChannel){
    // Freeze the displayed pose before a transform or cut handle captures the pointer.
    stage.addEventListener('pointerdown',e=>{
      if(cameraMove && (onScene(e.target)||onEmptyBed(e.target)))cameraMove=null;
    },true);
    stage.addEventListener('pointerdown',startNavigation);
    canvas.onpointermove=e=>{
      if(drag?.id===e.pointerId)navigate(e);
      else if(contactPolygon){
        const rect=canvas.getBoundingClientRect();
        contactHover=clampContactPoint([e.clientX-rect.left,e.clientY-rect.top]);
        drawBrowserRepairOutline();
      }else if(faceSelectionTool()){
        const rect=canvas.getBoundingClientRect();
        repairHover=[e.clientX-rect.left,e.clientY-rect.top];
        drawBrowserRepairOutline();
      }
    };
    canvas.addEventListener('pointerleave',()=>{repairHover=contactHover=null;drawBrowserRepairOutline();});
    stage.addEventListener('auxclick',e=>{
      if(e.button===1 && (onScene(e.target)||onEmptyBed(e.target)))e.preventDefault();
    });
    stage.addEventListener('contextmenu',e=>{if(onScene(e.target))e.preventDefault();});
    canvas.onpointerup=finishNavigation;
    for(const event of ['pointercancel','lostpointercapture'])
      canvas.addEventListener(event,e=>{if(drag?.id===e.pointerId && !cancelContactGesture() && !cancelRepair())endNavigation();});
    stage.addEventListener('wheel',e=>{
      if(!onScene(e.target) && !onEmptyBed(e.target))return;
      e.preventDefault();zoomAt(e.clientX,e.clientY,e.deltaY,e.deltaMode);
    },{passive:false});
  }
  let nativePointer=null,nativeCamera=null;
  if(inputChannel)window.prepareSceneInput=m=>{
    if(m.phase==='cancel'){
      if(m.id===nativePointer){
        nativePointer=null;nativeCamera=null;
        if(!cancelRepair(false))endNavigation();
        tableTools?.cancel();
      }
      return;
    }
    if((token??null)!==m.token || document.getElementById('settings').hidden)return;
    const r=canvas.getBoundingClientRect();
    const matchesRepair=tool=>tool && m.repair?.[0]===tool.mode &&
      m.repair[1]===tool.radius && m.repair[2]===repairInputEpoch;
    if(m.phase==='repair-finish' || m.phase==='repair-cancel'){
      const tool=faceSelectionTool();
      if(matchesRepair(tool)){
        if(m.phase==='repair-finish')finishRepairPolygon(tool,m.points);
        else{
          repairPolygon=null;
          stopRepairStroke();
        }
      }
      return;
    }
    if(m.phase==='triangle-cancel'){window.geometryDiagnostics?.cancelTriangle();return;}
    if(m.phase==='cube'){if(!canvas.closest('fieldset:disabled'))chooseCube(m.direction);return;}
    if(m.phase==='scroll'){zoomAt(r.left+m.x,r.top+m.y,m.delta,0);return;}
    if(m.phase==='up' && m.contacts && m.contactShape && m.contactShape!=='box'){
      if(m.action==='contacts' && m.tool===(tableTools?.name??'orbit') && m.contactShape===contactSelectionShape &&
         contactBoxAvailable() && !faceSelectionTool() && m.contactEpoch===currentContactEpoch())
        applyContactContour(m.points,contactOperation(m));
      return;
    }
    const e={native:true,pointerId:m.id,isPrimary:true,button:m.button,handle:m.handle,
      clientX:r.left+m.x,clientY:r.top+m.y,target:canvas,shiftKey:m.shift,ctrlKey:m.ctrl,metaKey:m.meta};
    if(m.phase==='down'){
      if(tableTools && tableTools.name!==m.tool)return;
      nativePointer=m.id;
      const brush=m.button===0 && !m.handle && faceSelectionTool();
      cameraMove=null;
      if(m.contacts){
        nativeCamera=null;
        if(contactBoxAvailable() && contactSelectionShape==='box')beginContactStroke(m.x,m.y,m);
        else nativePointer=null;
        return;
      }
      if(!m.repair || ['brush','box'].includes(repairShape(m.repair[0])))canvas.focus({preventScroll:true});
      if(brush || m.repair){
        nativeCamera=null;
        if(brush && (!m.repair || matchesRepair(brush)))
          beginRepairStroke(m.id,m.x,m.y,brush);
        return;
      }
      tableTools?.pointer('down',e);
      nativeCamera=tableTools?.dragging()?null:{az,polar,x:m.x,y:m.y};
    }else if(nativePointer!==m.id)return;
    else if(m.contacts){
      if(m.phase==='up')finishContactStroke(m.x,m.y,m.moved);
    }
    else if(repairStroke?.id===m.id)moveRepairStroke(m.id,m.x,m.y,m.phase==='up',m);
    else if(tableTools?.dragging())tableTools.pointer(m.phase,e);
    else if(nativeCamera){
      if(m.action==='orbit' || m.action==='pan')moveView(m.action,nativeCamera,m.x,m.y,m.phase==='move');
      else if(m.phase==='up' && m.action==='tap' && !(m.alt && contactBoxAvailable()))tap(m.x,m.y,m.button);
    }
    if(m.phase==='up'){nativePointer=null;nativeCamera=null;endNavigation();}
  };
  new ResizeObserver(redraw).observe(canvas);
  function watchDensity(){
    matchMedia('(resolution: '+window.devicePixelRatio+'dppx)').addEventListener('change',()=>{watchDensity();redraw();},{once:true});
  }
  watchDensity();
  function extendField(field,length){
    if(!field)return null;
    const result=new Float32Array(length);result.set(field);return result;
  }
  function displayedModel(){
    return hollowMesh && (sectionZ!==null || hollowMesh.drilled.length)?hollowMesh:sourceMesh;
  }
  function updateHighlights(mesh){
    highlight=sourceHighlight;
    if(!highlight?.length || !mesh?.drilled?.length)return;
    highlight=highlight.slice();
    let end=sourceMesh.faces.length/3;
    for(const [first,,start,stop] of mesh.drilled){
      const offset=sourceMesh.faces.length/3;
      if(end<offset+start)highlight.push({first:end,end:offset+start,dim:false});
      const original=sourceHighlight.find(span=>first>=span.first && first<span.end);
      if(start<stop)highlight.push({first:offset+start,end:offset+stop,dim:original?.dim,cutter:original?.cutter});
      end=offset+stop;
    }
  }
  function maskHiddenFaces(mesh){
    if(hiddenFaces.length){
      // Keep triangle and vertex identities stable for marks, selection and transforms.
      const masked=mesh.faces.slice();
      for(const [first,end] of hiddenFaces)masked.fill(0,first*3,end*3);
      for(const [first,,start,end] of mesh.drilled??[]){
        if(faceHidden(first))masked.fill(0,sourceMesh.faces.length+start*3,sourceMesh.faces.length+end*3);
      }
      return {...mesh,faces:masked};
    }
    return mesh;
  }
  function updateRenderMesh(){
    const mesh=maskHiddenFaces(displayedModel());
    updateHighlights(mesh);
    modelFaces=mesh.faces;modelNormals=mesh.normals;modelCavity=mesh.field;
    const allHidden=hiddenFaces.reduce((count,[first,end])=>count+end-first,0)*3===sourceMesh.faces.length;
    const mode=activeSupportDisplayMode();
    renderSupport=null;
    if(!allHidden){
      if(!visible)renderSupport=hollowMesh?.lattice;
      else if(mode==='full')renderSupport=support;
      else if(mode==='tops' && support.topRanges.length)renderSupport=support.tops??=supportTopMesh(support);
    }
    const display=renderSupport?appendRenderMesh(mesh.xyz,mesh.faces,renderSupport.xyz,renderSupport.faces):mesh;
    xyz=display.xyz;faces=display.faces;
    renderSupportContacts=!allHidden && mode==='contacts' ?
      support.contactMarks.filter(([face])=>!faceHidden(face)).map(mark=>{
        const {point,normal,area}=details(mark,sourceMesh.faces);
        return {point,normal:area?normal:[0,0,0]};
      }) : null;
    shadow=null;sectionPaths=null;gpu?.set();redraw();
  }
  function showSupports(show){
    cameraMove=null;
    visible=show&&!!support;
    centerZ=visible?support.center:0;
    radius=visible?support.radius:Math.max(.001,Math.hypot(...modelSize)/2);
    updateRenderMesh();
  }
  function endContactEdit(){
    editContacts=false;selectedContact=-1;movingContact=false;
    contactBatch=false;selectedContacts.clear();invalidateContactGesture();
  }
  function selectContact(index){
    if(!Number.isInteger(index) || index<0 || index>=points.length)return false;
    selectedContact=index;movingContact=false;controls();redraw();
    return true;
  }
  function selectContacts(indices,operation='replace'){
    if(!editContacts || !contactBatch || plateLocked || sectionZ!==null)return false;
    if(!['replace','add','remove','toggle'].includes(operation))return false;
    const next=new Set(operation==='replace' ? [] : selectedContacts);
    for(const index of new Set(indices)){
      if(!Number.isInteger(index) || !points[index] || faceHidden(points[index][0]))continue;
      if(operation==='remove' || operation==='toggle' && next.has(index))next.delete(index);
      else next.add(index);
    }
    if(next.size===selectedContacts.size && [...next].every(index=>selectedContacts.has(index)))return false;
    selectedContacts.clear();
    for(const index of next)selectedContacts.add(index);
    controls();redraw();
    return true;
  }
  function setContactTips(indices,value){
    if(plateLocked || !editContacts || (value!==undefined && (!Number.isFinite(value) || value<.1 || value>2)))return false;
    const updates=new Map();
    for(const index of indices){
      const current=points[index];
      if(!current || (current[3]||undefined)===value)continue;
      if(current[8] && value>current[8])return false;
      const mark=current.slice();
      if(value===undefined && mark.length<=4)mark.length=3;
      else mark[3]=value??0;
      updates.set(index,mark);
    }
    if(!updates.size)return false;
    rememberMarks();
    points=points.map((mark,index)=>updates.get(index)??mark);
    changed();redraw();
    return true;
  }
  return {
    lockPlate(locked){
      plateLocked=locked;
      if(locked){drain=false;endContactEdit();tableTools?.orbit();}
    },
    hideFaces(ranges){
      if(JSON.stringify(ranges)===JSON.stringify(hiddenFaces))return;
      hiddenFaces=ranges;
      for(const index of selectedContacts)if(faceHidden(points[index][0]))selectedContacts.delete(index);
      if(sourceMesh)updateRenderMesh();
    },
    beginContactEdit(){
      if(plateLocked)return false;
      if(!manual && !this.hasAutoContacts)return false;
      if(!manual)this.adoptAutoContacts();
      if(!points.length)return false;
      editContacts=true;selectedContact=0;movingContact=false;
      return true;
    },
    endContactEdit,
    get editingContacts(){return editContacts;},
    get selectedContact(){return selectedContact;},
    get movingContact(){return movingContact;},
    get contactBatch(){return contactBatch;},
    get contactSelectionShape(){return contactSelectionShape;},
    get selectedContacts(){return [...selectedContacts];},
    setContactBatch(on){
      on=!!on;
      if(!editContacts || plateLocked || contactBatch===on)return false;
      contactBatch=on;selectedContacts.clear();movingContact=false;
      invalidateContactGesture();controls();redraw();
      return true;
    },
    setContactSelectionShape(value){
      if(!['box','polygon','lasso'].includes(value) || value===contactSelectionShape)return false;
      contactSelectionShape=value;
      invalidateContactGesture();redraw();
      return true;
    },
    selectContacts,
    clearContactSelection(){return selectContacts([]);},
    selectAllContacts(){return selectContacts(points.keys());},
    setSelectedContactTip(value){return contactBatch && setContactTips(selectedContacts,value);},
    deleteSelectedContacts(){return contactBatch && removeContacts(selectedContacts);},
    supportRegionGeometry(){
      return sourceMesh && (sourceMesh.supportGeometry??=supportRegionGeometry(modelXYZ,sourceMesh.faces,sourceMesh.topology));
    },
    surfaceFaces(seed,part){
      return this.supportRegionGeometry()?.surface(seed,part.first,part.end) ?? [];
    },
    setSupportRegion(edges=[],marks=[],picking=false,lines=[]){
      supportRegion=edges.length || marks.length || lines.length?{edges,marks,lines}:null;
      pickingSupportRegion=picking;redraw();
    },
    modelBottom(part){
      let bottom=Infinity;
      for(let i=part.vertex;i<part.vertex+part.vertexCount;i++)bottom=Math.min(bottom,modelXYZ[i*3+2]);
      return bottom;
    },
    showSymmetryPlane(part,plane){
      symmetryOverlay=[];
      if(part && plane){
        const n=plane.normal,world=[...part.xy,part.bottom+part.size[2]/2];
        const origin=[world[0]-offset[0],world[1]-offset[1],this.modelBottom(part)+part.size[2]/2];
        const d=plane.offset-dot(n,world);
        const corners=Array.from({length:8},(_,i)=>part.size.map((size,k)=>size*((i & (1<<k)) ? .56 : -.56)));
        const vertices=new Map();
        for(let i=0;i<8;i++)for(let k=0;k<3;k++){
          if(i&(1<<k))continue;
          const a=corners[i],b=corners[i|(1<<k)];
          const lo=dot(n,a)-d,hi=dot(n,b)-d;
          if(lo*hi>0 || lo===hi)continue;
          const t=lo/(lo-hi),p=a.map((v,j)=>v+(b[j]-v)*t);
          vertices.set(p.map(v=>v.toFixed(6)).join(','),p);
        }
        const ref=Math.abs(n[2])<.9?[0,0,1]:[0,1,0],u=sceneCross(n,ref),v=sceneCross(n,u);
        const points=[...vertices.values()],center=[0,1,2].map(k=>points.reduce((sum,p)=>sum+p[k],0)/points.length);
        const angle=p=>{const q=p.map((v,j)=>v-center[j]);return Math.atan2(dot(q,v),dot(q,u));};
        symmetryOverlay=points.sort((a,b)=>angle(a)-angle(b)).map(p=>p.map((v,k)=>v+origin[k]));
      }
      redraw();
    },
    supportSectionHeight(part,height){
      return height-part.bottom+this.modelBottom(part);
    },
    supportRegionFloor(elevation,raft){return -modelSize[2]/2-elevation+raft;},
    centerSupportFace(){return sourceMesh?(pick(viewWidth/2,viewHeight/2)?.[0]??-1):-1;},
    focusDiagnosticFaces(indices, oblique=false){
      const min=[Infinity,Infinity,Infinity],max=[-Infinity,-Infinity,-Infinity];
      for(const face of indices)for(let corner=0;corner<3;corner++){
        const position=vertex(sourceMesh.faces[face*3+corner]);
        position.forEach((v,i)=>{min[i]=Math.min(min[i],v);max[i]=Math.max(max[i],v);});
      }
      if(indices.length)this.focusSupportRegion({min,max},oblique);
    },
    focusSupportRegion({min,max},oblique=false){
      const center=min.map((n,i)=>(n+max[i])/2);
      center[2]-=centerZ;
      const extent=Math.hypot(...max.map((n,i)=>n-min[i]));
      moveCamera(oblique?isoAzimuth:-Math.PI/2,oblique?isoAngle:-Math.PI/2,
        Math.min(12,1.5*radius/Math.max(extent,1)),center);
    },
    coverageContacts(mode){
      return mode==='auto' ? support?.autoMarks??slicedContacts??[] :
        mode==='manual' ? support?.manualMarks??points : [];
    },
    get knownManualContacts(){return support?.manualMarks!==undefined;},
    regionContactBase(mode){
      const base=points.slice();
      if(mode==='auto'){
        const anchors=new Set(points.map(mark=>mark.slice(0,3).join(',')));
        for(const mark of this.coverageContacts(mode)){
          const anchor=mark.slice(0,3).join(',');
          if(anchors.has(anchor))continue;
          anchors.add(anchor);base.push(mark);
        }
      }
      return base;
    },
    appendRegionContacts(marks,mode){
      if(plateLocked || !marks.length)return false;
      rememberMarks(mode==='manual'?undefined:mode);
      points=[...this.regionContactBase(mode),...marks];
      endContactEdit();redraw();
      return true;
    },
    get hasAutoContacts(){return this.coverageContacts('auto').length>0;},
    get knownAutoContacts(){return !!support || slicedContacts!==null;},
    adoptAutoContacts(){
      if(plateLocked || manual || !this.hasAutoContacts)return false;
      rememberMarks('auto');points=this.regionContactBase('auto');
      return true;
    },
    setSlicedContacts(marks){slicedContacts=marks;},
    addIslandContact(mode){
      if(plateLocked)return;
      if(mode!=='manual'){
        rememberMarks(mode);
        if(mode==='auto')points=this.regionContactBase(mode);
      }
      endContactEdit();
    },
    get hasIslandFrame(){return !!islandFrame;},
    clearIslandFrame(){islandFrame=null;redraw();},
    selectContact,
    toggleContactMove(){
      if(!editContacts || contactBatch || plateLocked || selectedContact<0)return;
      movingContact=!movingContact;controls();
    },
    setContactTip(value){return !contactBatch && setContactTips([selectedContact],value);},
    setLowerContact(value){
      if(!editContacts || contactBatch || plateLocked || selectedContact<0)return;
      const current=points[selectedContact];
      const mark=supportMarkWithOverrides(current,current[3],value,current[8]);
      if(mark.length===current.length && mark.every((n,i)=>n===current[i]))return;
      rememberMarks();points[selectedContact]=mark;changed();redraw();
    },
    deleteContact(){return contactBatch ? this.deleteSelectedContacts() : removeContact(selectedContact);},
    attachTableTools(create){
      tableTools=create({
        pick, project, redraw, resetMeasurement, nativeInput:!!inputChannel,
        textureSpot(hit){textureSpotMark=hit;redraw();},
        cutGeometry(){return {vertices:modelXYZ, faces:sourceMesh.faces};},
        partCenter(part){return [part.xy[0]-offset[0],part.xy[1]-offset[1],part.bottom+(part.size[2]-modelSize[2])/2];},
        vertices(part){return xyz.subarray(part.vertex*3,(part.vertex+part.vertexCount)*3);},
        preview(part,enabled,normalPose=null,slide=false){
          // A whole model sliding across the bed only translates its cached shadow.
          if(!slide || visible || part.vertexCount*3!==modelXYZ.length)shadow=null;
          editNormals=normalPose;
          if(editing!==enabled && (hollowMesh?.drilled?.length || renderSupport)){
            // Gesture vertices and face ranges refer to the editable source mesh.
            editing=enabled;
            if(!editing){updateRenderMesh();return;}
            faces=modelFaces=maskHiddenFaces(sourceMesh).faces;modelNormals=sourceMesh.normals;modelCavity=sourceMesh.field;
            sectionPaths=null;updateHighlights(sourceMesh);gpu?.set();
          }
          editing=enabled;gpu?.update(part);redraw();
        },
        preserveCamera(){
          const floor=visible?support.bottom:-modelSize[2]/2;
          savedCamera={xy:offset.map((v,i)=>v+camera[i]),height:centerZ+camera[2]-floor,extent:radius/zoom};
        },
        forgetCamera(){savedCamera=null;},
      });
      return tableTools;
    },
    refreshView:redraw,
    gestureActive:()=>!!drag || nativePointer!==null,
    setSection(z,floor=null){
      if(sectionZ===z && sectionFloor===floor)return;
      const previous=displayedModel();
      sectionZ=z;sectionFloor=floor;sectionPaths=null;shadow=null;
      if(z!==null){selectedContacts.clear();invalidateContactGesture();}
      if(previous!==displayedModel())updateRenderMesh();else redraw();
    },
    setResin(hex,clear){
      resinRGB=[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16));
      resinOpacity=clear ? .46 : 1;
      redraw();
    },
    showRepairEdges(edges){repairEdges=edges;redraw();},
    repairBoundaryCorners(part){return sourceMesh ? repairBoundaryCorners(sourceMesh.faces,part) : [];},
    repairBoundaryEdge(part,corner){
      const indices=sourceMesh.faces,next=corner%3===2?corner-2:corner+1;
      return [indices[corner]-part.vertex,indices[next]-part.vertex];
    },
    showOverhangs(enabled){
      overhangs=enabled;
      if(!enabled)islandFrame=null;
      redraw();
    },
    frameIsland(x,y,z,width,height){
      cameraMove=null;
      x-=offset[0];y-=offset[1];
      islandFrame=[[-1,-1],[1,-1],[1,1],[-1,1]].map(([a,b])=>[x+a*width/2,y+b*height/2,z]);
      camera=[x,y,z-centerZ];az=-Math.PI/2;polar=-Math.PI/2;
      zoom=Math.min(12,1.15*radius/Math.max(width,height,1));redraw();
    },
    highlight(range){sourceHighlight=range;updateHighlights(displayedModel());redraw();},
    placement(xy){cameraMove=null;offset=xy;camera=[0,0,0];redraw();},
    get multiplePlates(){return world.beds.length>1;},
    worldChunk(message){world.chunk(message);},
    rememberWorldView(){oldWorldView=worldView();},
    setWorld(state,models,loading){
      const prior=world.beds.length;
      world.sync(state,models,bed);
      worldCeiling=models.reduce((h,items)=>items.reduce((z,m)=>Math.max(z,m.center[2]+m.size[2]/2),h),0);
      worldAwaitModel=state.rows[state.active].parts>0;
      if(state.rows.length>1 && (prior!==state.rows.length || loading)){
        pendingWorldView=prior===state.rows.length && oldWorldView || fitWorld();
        cameraMove=null;
      }else if(state.rows.length<2)pendingWorldView=null;
      oldWorldView=null;redraw();
    },
    setBed(size){bed=size;world.resize(size);redraw();},
    fitBed(){
      if(world.beds.length>1){
        cameraMove=null;pendingWorldView=fitWorld();az=isoAzimuth;polar=isoAngle;redraw();return;
      }
      moveCamera(-1.23,.83,faces?Math.min(1.25,2*radius/Math.hypot(...bed)):1,[-offset[0],-offset[1],0]);},
    load(v,f,t,size,saved=[],savedDrains=[],savedLinks=[]){
      clearZoomTimer();cancelCavity();endContactEdit();hollowMesh=null;supportRegion=null;pickingSupportRegion=false;resetMeasurement();
      const topology=surfaceTopology(v,f);
      modelXYZ=v;
      sourceMesh={xyz:v,faces:f,normals:surfaceNormals(v,f,topology),topology,field:null};
      if(f.length/3<20_000)sourceMesh.field=cavityField(v,f,cavityWidthMm,topology);
      else{
        const generation=cavityGeneration;
        const current=()=>generation===cavityGeneration && modelXYZ===v;
        const applyField=field=>{
          if(!current() || sourceMesh.field===field)return;
          sourceMesh.field=field;
          if(hollowMesh)hollowMesh.field=extendField(field,hollowMesh.normals.length);
          modelCavity=displayedModel().field;
          gpu?.setCavity();redraw();
        };
        const publish=field=>{
          if(cameraInMotion())pendingShading=()=>applyField(field);
          else applyField(field);
        };
        cavityCancel=startCavityWorker(v,f,topology,(field,failed)=>{
          if(!current())return;
          cavityCancel=null;
          if(!failed){publish(field);return;}
          // A blocked/unavailable worker must retain the feature. Yield first so
          // the new mesh can appear, and cancel this fallback on any new load.
          cavityFallback=setTimeout(()=>{
            cavityFallback=null;if(!current())return;
            const meshTopology=topology.twins.length===f.length?topology:surfaceTopology(v,f);
            publish(cavityField(v,f,cavityWidthMm,meshTopology));
          },0);
        });
      }
      modelSize=size;token=t;points=saved;drains=savedDrains;supportLinks=savedLinks;linkOverlay=[];support=null;zoom=plate ? .68 : 1;showSupports(false);
      if(savedCamera){
        camera=[savedCamera.xy[0]-offset[0],savedCamera.xy[1]-offset[1],savedCamera.height-modelSize[2]/2];
        zoom=radius/savedCamera.extent;
        savedCamera=null;
      }
    },
    clear(){clearZoomTimer();cameraMove=null;islandFrame=null;supportRegion=null;pickingSupportRegion=false;symmetryOverlay=[];endContactEdit();cancelCavity();shadow=null;endNavigation();tableTools?.cancel();token=null;faces=xyz=modelXYZ=modelFaces=modelNormals=modelCavity=sourceMesh=hollowMesh=support=renderSupport=renderSupportContacts=projected=null;editNormals=null;editing=false;visible=false;points=[];drains=[];supportLinks=[];linkOverlay=[];resetMeasurement();redraw();},
    clearDrainPreview(keepExisting=false,keepLattice=false){
      if(!hollowMesh?.live)return;
      if(keepExisting && (!hollowMesh.lattice || keepLattice) && hollowMesh.marks.every((mark,i)=>mark===drains[i]))return;
      this.setHollowSurface();
    },
    setHollowSurface(v,f,drilled=[],live=false,lattice=null){
      if(!f?.length && !drilled.length && !hollowMesh && !lattice)return;
      const previous=displayedModel(),previousLattice=hollowMesh?.lattice;
      hollowMesh=null;
      if(f?.length || drilled.length || lattice){
        const mesh=f?.length || drilled.length?appendRenderMesh(modelXYZ,sourceMesh.faces,v,f):{...sourceMesh};
        if(lattice){
          const owners=new Set(lattice.parts.map(([first])=>first));
          const offset=sourceMesh.faces.length/3;
          lattice.ranges=[...lattice.parts,...drilled.filter(([first])=>owners.has(first))
            .map(([,,a,b])=>[offset+a,offset+b])].map(([a,b])=>[a*3,b*3]);
          lattice.normals=surfaceNormals(lattice.xyz,lattice.faces);
          mesh.lattice=lattice;
        }
        mesh.drilled=drilled;mesh.live=live;
        if(live)mesh.marks=drains.slice();
        // Keep preparation face indices stable while replacing their rendered triangles.
        for(const [first,end] of drilled)mesh.faces.fill(0,first*3,end*3);
        if(mesh.xyz!==modelXYZ){
          mesh.normals=new Float32Array(mesh.faces.length*3);
          mesh.normals.set(sourceMesh.normals);
          mesh.normals.set(surfaceNormals(v,f),sourceMesh.normals.length);
          mesh.field=extendField(sourceMesh.field,mesh.normals.length);
        }
        hollowMesh=mesh;
      }
      if(previous!==displayedModel() || previousLattice!==hollowMesh?.lattice)updateRenderMesh();
    },
    setSupports(v,f,autoMarks=[],keepView=false,stems=[],manualMarks,{topRanges,exteriorFaces,branchMarks=[]}={}){
      let [x,y,top]=modelSize.map(n=>n/2),bottom=-top;
      for(let i=0;i<v.length;i+=3){
        x=Math.max(x,Math.abs(v[i]));y=Math.max(y,Math.abs(v[i+1]));
        bottom=Math.min(bottom,v[i+2]);top=Math.max(top,v[i+2]);
      }
      const contactMarks=[...(autoMarks??[]),...(manualMarks??[]),...branchMarks].filter(mark=>
        Number.isInteger(mark[0]) && mark[0]>=0 && mark[0]*3<sourceMesh.faces.length &&
        Number.isFinite(mark[1]) && Number.isFinite(mark[2]));
      const hasDisplayModes=validSupportTopRanges(topRanges,exteriorFaces,f.length/3) && exteriorFaces>0 &&
        (topRanges.length>0 || contactMarks.length>0);
      support={autoMarks,manualMarks,stems,xyz:v,faces:f,normals:surfaceNormals(v,f),bottom,center:(top+bottom)/2,
        radius:Math.hypot(x,y,(top-bottom)/2),topRanges,contactMarks,hasDisplayModes};
      const previousCenter=centerZ,previousRadius=radius;
      if(!keepView && Math.abs(polar+Math.PI/2)<.001){polar=isoAngle;az=isoAzimuth;}
      showSupports(true);
      if(keepView){zoom*=radius/previousRadius;camera[2]+=previousCenter-centerZ;}
    },
    discardSupports(keepLive=false){
      slicedContacts=null;
      if(support || hollowMesh && !(keepLive && hollowMesh.live)){
        support=null;if(!keepLive || !hollowMesh?.live)hollowMesh=null;showSupports(false);
      }
    },
    toggleSupports(){showSupports(!visible);},
    get hasSupports(){return !!support;},get showsSupports(){return visible;},
    get hasSupportDisplayModes(){return support?.hasDisplayModes??false;},
    get supportDisplayMode(){return supportDisplayMode;},
    setSupportDisplayMode(value){
      if(!['full','tops','contacts'].includes(value) || supportDisplayMode===value)return;
      supportDisplayMode=value;
      if(visible && support.hasDisplayModes)updateRenderMesh();
    },
    mode(value,placePoints=false){manual=value==='manual';if(!manual)endContactEdit();drain=false;tableTools?.manual(manual,placePoints);redraw();},
    drainMode(on){if(plateLocked)return;endContactEdit();drain=!!on;manual=false;tableTools?.manual(false);tableTools?.orbit();redraw();},
    clearDrains(){if(plateLocked || !drains.length)return;rememberMarks();drains=[];changed();redraw();},
    view(bottom){moveCamera(bottom?-Math.PI/2:isoAzimuth,bottom?-Math.PI/2:isoAngle,plate ? .82 : 1,[0,0,0]);},
    undo(){removeContact(points.length-1);},
    get supportLinks(){return supportLinks;},
    get supportStems(){return visible && renderSupport===support?(support?.stems??[]):[];},
    get hasVisibleSupportStems(){
      return this.supportStems.some((stem,index)=>stem && (sectionZ===null || stem[0][2]<sectionZ) &&
        points[index] && !faceHidden(points[index][0]));
    },
    pickSupportStem(x,y,diameter){
      if(!visible || renderSupport!==support || editing)return -1;
      const hit=pick(x,y,faces);
      if(!hit || hit[0]*3<modelFaces.length)return -1;
      return supportStemIndexAt(location(hit,faces),support.stems,
        index=>points[index] && !faceHidden(points[index][0])?diameter(index):NaN);
    },
    highlightSupportStem(index){
      if(index===selectedStem)return;
      selectedStem=index;redraw();
    },
    setSupportStem(index,value){
      if(plateLocked || !manual || !points[index])return false;
      const current=points[index];
      if((current[8]||0)===value)return false;
      rememberMarks();
      points[index]=supportMarkWithOverrides(current,current[3],current[4]?current.slice(4,8):null,value);
      changed();
      return true;
    },
    viewSupportStems(){if(polar>.25 || polar<-.25)moveCamera(az,.12);},
    supportLinkProjection:project,
    pickSupportLinkSurface(x,y){return pick(x,y);},
    supportLinkLocation:location,
    showLinkOverlay(lines){linkOverlay=lines;redraw();},
    addSupportLink(link){
      if(supportLinks.length>=2000 || supportLinks.some(row=>JSON.stringify(row)===JSON.stringify(link)))return false;
      rememberMarks();supportLinks=[...supportLinks,link];changed();return true;
    },
    removeSupportLink(index){
      if(!Number.isInteger(index) || index<0 || index>=supportLinks.length)return;
      rememberMarks();supportLinks=supportLinks.filter((_,i)=>i!==index);changed();
    },
    get points(){return points;},get drains(){return drains;},get draining(){return drain;},get token(){return token;}
  };
}

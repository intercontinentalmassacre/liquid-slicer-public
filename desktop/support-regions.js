// All faces and barycentric coordinates refer to the editable source mesh.
function supportRegionGeometry(xyz, faces, {normals, twins}){
  const next=c=>c%3===2?c-2:c+1;
  const vertex=c=>xyz.subarray(faces[c]*3,faces[c]*3+3);
  function point([face,u,v]){
    const a=vertex(face*3),b=vertex(face*3+1),c=vertex(face*3+2);
    return [0,1,2].map(k=>a[k]*(1-u-v)+b[k]*u+c[k]*v);
  }
  function flood(seed, visited, eligible){
    const queue=[seed];
    visited[seed]=1;
    for(let i=0;i<queue.length;i++){
      const first=queue[i]*3;
      for(let c=first;c<first+3;c++){
        const neighbor=Math.floor(twins[c]/3);
        if(neighbor<0 || visited[neighbor] || !eligible(neighbor,queue[i]))continue;
        visited[neighbor]=1;
        queue.push(neighbor);
      }
    }
    return queue;
  }
  function planar(seed,include=()=>true){
    if(!Number.isInteger(seed) || seed<0 || seed>=faces.length/3)return [];
    const normal=normals.subarray(seed*3,seed*3+3);
    if(!Math.hypot(...normal))return [];
    const origin=vertex(seed*3);
    return flood(seed,new Uint8Array(faces.length/3),face=>{
      const c=face*3;
      const cosine=normal[0]*normals[c]+normal[1]*normals[c+1]+normal[2]*normals[c+2];
      if(!include(face) || cosine<Math.cos(Math.PI/180))return false;
      for(let i=c;i<c+3;i++){
        const p=vertex(i);
        const distance=normal[0]*(p[0]-origin[0])+normal[1]*(p[1]-origin[1])+normal[2]*(p[2]-origin[2]);
        if(Math.abs(distance)>.01)return false;
      }
      return true;
    });
  }
  // The seam between cylinder facets is parallel to its axis. Fit the
  // cross-section using distant vertices so fine STL tessellations stay stable.
  function cylinderAt(seam,seed,include){
    const twin=twins[seam], p=vertex(seam), q=vertex(next(seam));
    const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
    const axis=[q[0]-p[0],q[1]-p[1],q[2]-p[2]], length=Math.hypot(...axis);
    if(!length)return null;
    for(let i=0;i<3;i++)axis[i]/=length;
    function radial(v){
      const delta=[v[0]-p[0],v[1]-p[1],v[2]-p[2]], z=dot(delta,axis);
      return delta.map((d,i)=>d-z*axis[i]);
    }
    const candidate=flood(seed,new Uint8Array(faces.length/3),(f,previous)=>{
      if(!include(f))return false;
      const n=normals.subarray(f*3,f*3+3);
      return Math.abs(dot(n,axis))<=1e-4 && dot(n,normals.subarray(previous*3,previous*3+3))>=.49;
    });
    let a,b, span=0, area=0;
    for(const f of candidate)for(let c=3*f;c<3*f+3;c++){
      const delta=radial(vertex(c)), size=dot(delta,delta);
      if(size>span){a=delta;span=size;}
    }
    if(!a)return null;
    for(const f of candidate)for(let c=3*f;c<3*f+3;c++){
      const delta=radial(vertex(c)), size=span*dot(delta,delta)-dot(a,delta)**2;
      if(size>area){b=delta;area=size;}
    }
    if(!b)return null;
    const aa=dot(a,a), bb=dot(b,b), ab=dot(a,b), det=aa*bb-ab*ab;
    if(det<=aa*bb*1e-10)return null;
    const u=bb*(aa-ab)/(2*det), v=aa*(bb-ab)/(2*det);
    const center=a.map((n,i)=>n*u+b[i]*v), radius=Math.hypot(...center);
    const tol=Math.max(1e-6,radius*1e-4);
    if(radius<=tol)return null;
    const matches=face=>{
      if(!include(face))return false;
      const start=face*3;
      if(Math.abs(dot(normals.subarray(start,start+3),axis))>1e-4)return false;
      for(let c=start;c<start+3;c++){
        const d=radial(vertex(c));
        if(Math.abs(Math.hypot(d[0]-center[0],d[1]-center[1],d[2]-center[2])-radius)>tol)return false;
      }
      return true;
    };
    if(!matches(seed))return null;
    const region=flood(seed,new Uint8Array(faces.length/3),matches);
    // Two flat panels define a circle too. Require a third facet orientation.
    const n0=normals.subarray(seam-seam%3,seam-seam%3+3), n1=normals.subarray(twin-twin%3,twin-twin%3+3);
    const isCylinder=region.some(f=>{
      const n=normals.subarray(f*3,f*3+3);
      return dot(n,n0)<1-1e-7 && dot(n,n1)<1-1e-7;
    });
    return isCylinder ? {region,axis,radius,center:center.map((value,i)=>value+p[i])} : null;
  }
  function classify(seed,first,end){
    const include=f=>f>=first && f<end;
    if(!Number.isInteger(seed) || !include(seed) || seed<0 || seed>=faces.length/3)return null;
    const patch=planar(seed,include);
    if(!patch.length)return {region:[seed]};
    const normal=normals.subarray(seed*3,seed*3+3);
    let attempts=0, smoothEdges=0;
    const edges=boundary(patch);
    for(const seam of edges){
      const neighbor=Math.floor(twins[seam]/3);
      if(neighbor<0 || !include(neighbor))continue;
      const j=3*neighbor, cosine=normal[0]*normals[j]+normal[1]*normals[j+1]+normal[2]*normals[j+2];
      if(cosine<.49 || cosine>1-1e-8)continue;
      if(cosine>.96)smoothEdges++;
      if(attempts++<4){
        const cylinder=cylinderAt(seam,seed,include);
        if(cylinder)return cylinder;
      }
    }
    return {region:patch,smooth:edges.length>0 && smoothEdges===edges.length};
  }
  function surface(seed,first=0,end=faces.length/3){
    return classify(seed,first,end)?.region ?? [];
  }
  function sketchFrame(hit,tangent){
    const face=hit[0], shape=classify(face,0,faces.length/3);
    if(!shape || !!shape.axis!==tangent || shape.smooth)return null;
    let origin=point(hit), normal=Array.from(normals.subarray(3*face,3*face+3));
    if(!Math.hypot(...normal))return null;
    const dot=(a,b)=>a.reduce((sum,v,i)=>sum+v*b[i],0);
    let x;
    if(tangent){
      const delta=origin.map((v,i)=>v-shape.center[i]), along=dot(delta,shape.axis);
      const radial=delta.map((d,i)=>d-along*shape.axis[i]), length=Math.hypot(...radial);
      if(!length)return null;
      const unit=radial.map(v=>v/length);
      origin=origin.map((v,i)=>v+unit[i]*(shape.radius-length));
      normal=dot(normal,unit)<0 ? unit.map(v=>-v) : unit;
      const dominant=shape.axis.reduce((j,v,i,a)=>Math.abs(v)>Math.abs(a[j]) ? i : j,0);
      x=shape.axis.map(v=>shape.axis[dominant]<0 ? -v : v);
    }else{
      // Prefer local X unless the face is almost perpendicular to it.
      const k=Math.abs(normal[0])>.95 ? 1 : 0;
      const projected=normal.map((n,i)=>(i===k ? 1 : 0)-n*normal[k]);
      const len=Math.hypot(...projected);
      x=projected.map(v=>v/len);
    }
    return {origin,x,normal};
  }
  function bounds(region){
    const min=[Infinity,Infinity,Infinity],max=[-Infinity,-Infinity,-Infinity];
    for(const face of region)for(let i=0;i<3;i++){
      const p=vertex(face*3+i);
      for(let k=0;k<3;k++){min[k]=Math.min(min[k],p[k]);max[k]=Math.max(max[k],p[k]);}
    }
    return {min,max};
  }
  function overhangs(angle,include=()=>true){
    const threshold=-Math.cos(angle*Math.PI/180),visited=new Uint8Array(faces.length/3);
    const eligible=f=>normals[f*3+2]<0 && normals[f*3+2]<=threshold+1e-12 && include(f);
    const zones=[];
    for(let f=0;f<visited.length;f++){
      if(visited[f] || !eligible(f))continue;
      const region=flood(f,visited,eligible);
      zones.push({region,...bounds(region)});
    }
    return zones.sort((a,b)=>a.min[2]-b.min[2] || b.region.length-a.region.length);
  }
  function boundary(region){
    const included=new Set(region),edges=[];
    for(const face of region)for(let c=face*3;c<face*3+3;c++){
      if(!included.has(Math.floor(twins[c]/3)))edges.push(c);
    }
    return edges;
  }
  function weights(c,t){
    if(c%3===0)return [c/3,t,0];
    if(c%3===1)return [Math.floor(c/3),1-t,t];
    return [Math.floor(c/3),0,1-t];
  }
  function boundaryPoints(edges,spacing,add,projected){
    // Trace directed loops so short tessellation edges share their accumulated length.
    const starts=new Map(),incoming=new Set(),remaining=new Set(edges);
    for(const c of edges){
      const a=faces[c],list=starts.get(a)??[];
      list.push(c);starts.set(a,list);incoming.add(faces[next(c)]);
    }
    const seeds=[...edges.filter(c=>!incoming.has(faces[c])),...edges];
    for(const seed of seeds){
      if(!remaining.has(seed))continue;
      const chain=[];
      let c=seed,total=0;
      while(c!==undefined && remaining.delete(c)){
        const a=vertex(c),b=vertex(next(c));
        const length=Math.hypot(b[0]-a[0],b[1]-a[1],projected?0:b[2]-a[2]);
        if(length){chain.push({c,length});total+=length;}
        c=starts.get(faces[next(c)])?.find(edge=>remaining.has(edge));
      }
      const count=Math.max(1,Math.round(total/spacing)),step=total/count;
      let offset=0,sample=step/2;
      for(const {c,length} of chain){
        while(sample<offset+length){
          if(!add(weights(c,(sample-offset)/length)))return;
          sample+=step;
        }
        offset+=length;
      }
    }
  }
  function projectWeights(c,a,b,x,y){
    const p=vertex(c),q=vertex(c+1),r=vertex(c+2);
    const ux=q[a]-p[a],uy=q[b]-p[b],vx=r[a]-p[a],vy=r[b]-p[b],det=ux*vy-uy*vx;
    if(Math.abs(det)<1e-12)return null;
    const u=((x-p[a])*vy-(y-p[b])*vx)/det;
    const v=(ux*(y-p[b])-uy*(x-p[a]))/det;
    if(u< -1e-8 || v< -1e-8 || u+v>1+1e-8)return null;
    const w=Math.max(0,Math.min(1,v));
    return [c/3,Math.max(0,Math.min(1-w,u)),w];
  }
  let rayBins=null,binSize=8;
  function validVertical([x,y,z],plateOnly,floor,include){
    if(z-floor<=.01)return false;
    if(!rayBins){
      rayBins=new Map();
      let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
      for(let i=0;i<xyz.length;i+=3){
        minX=Math.min(minX,xyz[i]);minY=Math.min(minY,xyz[i+1]);
        maxX=Math.max(maxX,xyz[i]);maxY=Math.max(maxY,xyz[i+1]);
      }
      binSize=Math.max(8,(maxX-minX)/128,(maxY-minY)/128);
      for(let c=0;c<faces.length;c+=3){
        if(!normals[c+2])continue;
        const a=vertex(c),b=vertex(c+1),r=vertex(c+2);
        for(let i=bin(Math.min(a[0],b[0],r[0]));i<=bin(Math.max(a[0],b[0],r[0]));i++){
          for(let j=bin(Math.min(a[1],b[1],r[1]));j<=bin(Math.max(a[1],b[1],r[1]));j++){
            const key=i+','+j, bucket=rayBins.get(key)??[];
            bucket.push(c);rayBins.set(key,bucket);
          }
        }
      }
    }
    let upward=false,downward=false;
    for(const c of rayBins.get(bin(x)+','+bin(y))??[]){
      if(include && !include(c/3))continue;
      const hit=projectWeights(c,0,1,x,y);
      if(!hit)continue;
      const [,u,v]=hit;
      const h=xyz[faces[c]*3+2]*(1-u-v)+xyz[faces[c+1]*3+2]*u+xyz[faces[c+2]*3+2]*v;
      if(h<z-.01 && h>floor && plateOnly)return false;
      if(Math.abs(h-z)<.01){
        upward ||= normals[c+2]>0;
        downward ||= normals[c+2]<0;
      }
    }
    return downward || !upward;
  }
  function bin(value){return Math.floor(value/binSize);}
  function section(first,end,height){
    const segments=[],seen=new Set(),joins=new Map();
    const key=p=>p.slice(0,2).map(n=>Math.round(n*100000)).join(',');
    for(let face=first;face<end;face++){
      const hits=new Map(),c=face*3;
      const points=[vertex(c),vertex(c+1),vertex(c+2)];
      const d=points.map(p=>Math.abs(p[2]-height)<1e-6?0:p[2]-height);
      if(d.every(n=>n===0))continue;
      for(let i=0;i<3;i++){
        const j=(i+1)%3;
        if(d[i]!==0 && d[i]*d[j]>=0)continue;
        const t=d[i]===0?0:d[i]/(d[i]-d[j]);
        const mark=weights(c+i,t),p=point(mark);
        hits.set(key(p),{p,mark});
      }
      if(hits.size!==2)continue;
      const keys=[...hits.keys()],ends=[...hits.values()],id=keys.slice().sort().join('|');
      if(seen.has(id))continue;
      seen.add(id);
      const index=segments.length,length=Math.hypot(ends[1].p[0]-ends[0].p[0],ends[1].p[1]-ends[0].p[1]);
      segments.push({keys,ends,length});
      for(const k of keys){
        const adjacent=joins.get(k)??[];
        adjacent.push(index);joins.set(k,adjacent);
      }
    }
    const visited=new Uint8Array(segments.length),chains=[];
    const seeds=[...joins].sort((a,b)=>(a[1].length===2)-(b[1].length===2));
    for(const [start,adjacent] of seeds)for(const seed of adjacent){
      if(visited[seed])continue;
      const chain=[];
      let id=seed,k=start;
      while(id!==undefined){
        visited[id]=1;
        const {keys,ends,length}=segments[id];
        const dir=Number(keys[1]===k);
        chain.push({a:ends[dir].mark,b:ends[1-dir].mark,length});
        k=keys[1-dir];
        id=joins.get(k).find(i=>!visited[i]);
      }
      chains.push(chain);
    }
    return {chains,lines:segments.map(({ends})=>ends.map(({p})=>p))};
  }
  const maxPoints=2000;
  function sample(region,mode,spacing,existing,plateOnly,floor=-Infinity,include,edges=mode==='section'?[]:boundary(region)){
    const marks=[],nearby=new Map();
    const attempted=mode==='projection-fill'?new Set():null;
    const gap=Math.max(.02,spacing*.32);
    const cells=p=>p.map(n=>Math.floor(n/gap));
    function remember(p){
      const key=cells(p).join(','),bucket=nearby.get(key)??[];
      bucket.push(p);nearby.set(key,bucket);
    }
    for(const mark of existing)if(mark[0]>=0 && mark[0]*3+2<faces.length)remember(point(mark));
    let limited=false,unreachable=0,attempts=0;
    function add(mark){
      if(++attempts>maxPoints*20){limited=true;return false;}
      const p=point(mark);
      if(attempted){
        const key=p.map(n=>Math.round(n*1e6)).join(',');
        if(attempted.has(key))return true;
        attempted.add(key);
      }
      const [x,y,z]=cells(p);
      for(let i=x-1;i<=x+1;i++)for(let j=y-1;j<=y+1;j++)for(let k=z-1;k<=z+1;k++){
        for(const q of nearby.get(i+','+j+','+k)??[]){
          if(Math.hypot(p[0]-q[0],p[1]-q[1],p[2]-q[2])<gap)return true;
        }
      }
      if(!validVertical(p,plateOnly,floor,include)){unreachable++;return true;}
      if(marks.length===maxPoints){limited=true;return false;}
      remember(p);marks.push(mark);return true;
    }
    if(mode==='section'){
      scan: for(const chain of region.chains){
        const total=chain.reduce((sum,s)=>sum+s.length,0);
        const step=total/Math.max(1,Math.round(total/spacing));
        let offset=0,next=step/2;
        for(const {a,b,length} of chain){
          while(next<offset+length){
            const t=(next-offset)/length;
            if(!add([a[0],a[1]+(b[1]-a[1])*t,a[2]+(b[2]-a[2])*t]))break scan;
            next+=step;
          }
          offset+=length;
        }
      }
    }else if(mode==='edge' || mode==='projection-edge')boundaryPoints(edges,spacing,add,mode==='projection-edge');
    else{
      // Use one grid for the whole selection. Internal triangulation never sets the grid phase.
      const n=region[0]*3;
      const axes=[0,1,2].sort((a,b)=>Math.abs(normals[n+a])-Math.abs(normals[n+b]));
      const [a,b]=mode==='zone' || mode==='projection-fill'?[0,1]:axes;
      const boundaryEdges=new Set(edges);
      const boundaryVertices=new Set(edges.flatMap(c=>[faces[c],faces[next(c)]]));
      function exterior([face,u,v]){
        const c=face*3,w=1-u-v,e=1e-8;
        if(w>=1-e)return boundaryVertices.has(faces[c]);
        if(u>=1-e)return boundaryVertices.has(faces[c+1]);
        if(v>=1-e)return boundaryVertices.has(faces[c+2]);
        return (v<=e && boundaryEdges.has(c)) || (w<=e && boundaryEdges.has(c+1)) || (u<=e && boundaryEdges.has(c+2));
      }
      let fallback=null,bestArea=0,gridHit=false,rows=0;
      scan: for(const face of region){
        const c=face*3,tri=[vertex(c),vertex(c+1),vertex(c+2)];
        const [p,q,r]=tri;
        const area=Math.abs((q[a]-p[a])*(r[b]-p[b])-(q[b]-p[b])*(r[a]-p[a]));
        if(area>bestArea){bestArea=area;fallback=[face,1/3,1/3];}
        const min=Math.min(...tri.map(p=>p[b])),max=Math.max(...tri.map(p=>p[b]));
        for(let row=Math.ceil(min/spacing);row<=Math.floor(max/spacing);row++){
          if(++rows>maxPoints*200){limited=true;break scan;}
          const y=row*spacing,xs=[];
          for(let i=0;i<3;i++){
            const p=tri[i],q=tri[(i+1)%3];
            if(y<Math.min(p[b],q[b]) || y>Math.max(p[b],q[b]))continue;
            if(p[b]===q[b])xs.push(p[a],q[a]);
            else xs.push(p[a]+(q[a]-p[a])*(y-p[b])/(q[b]-p[b]));
          }
          for(let col=Math.ceil(Math.min(...xs)/spacing);col<=Math.floor(Math.max(...xs)/spacing);col++){
            const mark=projectWeights(c,a,b,col*spacing,y);
            if(!mark || (mode!=='zone' && exterior(mark)))continue;
            gridHit=true;if(!add(mark))break scan;
          }
        }
      }
      if(!gridHit && fallback)add(fallback);
    }
    return {marks,edges,limited,unreachable};
  }
  function projection(region,{contourStep,fillStep},existing,plateOnly,floor,include){
    const edges=boundary(region);
    const empty={marks:[],limited:false,unreachable:0};
    const contour=contourStep?sample(region,'projection-edge',contourStep,existing,plateOnly,floor,include,edges):empty;
    const fill=fillStep?sample(region,'projection-fill',fillStep,[...existing,...contour.marks],plateOnly,floor,include,edges):empty;
    const marks=[...contour.marks,...fill.marks];
    return {edges,marks,contour:contour.marks.length,fill:fill.marks.length,
      limited:contour.limited || fill.limited || marks.length>maxPoints,
      unreachable:contour.unreachable+fill.unreachable};
  }
  let downwards;
  function coverage(part, contacts, radius, floor, plateOnly, manual){
    downwards??=overhangs(45).flatMap(zone=>zone.region);
    const cells=new Map();
    const cell=p=>p.map(n=>Math.floor(n/radius));
    for(const mark of contacts){
      if(mark[0]<part.first || mark[0]>=part.end)continue;
      const p=point(mark);
      if(manual && !validVertical(p,plateOnly,floor))continue;
      const key=cell(p).join(','),nearby=cells.get(key)??[];
      nearby.push(p);cells.set(key,nearby);
    }
    function covered(p){
      const [x,y,z]=cell(p);
      for(let i=x-1;i<=x+1;i++)for(let j=y-1;j<=y+1;j++)for(let k=z-1;k<=z+1;k++){
        for(const q of cells.get(i+','+j+','+k)??[]){
          if(Math.hypot(p[0]-q[0],p[1]-q[1],p[2]-q[2])<=radius)return true;
        }
      }
      return false;
    }
    const patches=[];
    let examined=0;
    for(const face of downwards){
      if(face<part.first || face>=part.end)continue;
      const pending=[[0,1,2].map(c=>vertex(face*3+c))];
      while(pending.length){
        if(++examined>60000)return {patches,limited:true};
        const tri=pending.pop();
        if(tri.every(p=>p[2]<=floor+.01))continue;
        const lengths=tri.map((a,i)=>Math.hypot(...a.map((n,k)=>n-tri[(i+1)%3][k])));
        const longest=Math.max(...lengths);
        if(longest>radius){
          const i=lengths.indexOf(longest),a=tri[i],b=tri[(i+1)%3],c=tri[(i+2)%3];
          const m=a.map((n,k)=>(n+b[k])/2);
          pending.push([a,m,c],[m,b,c]);
          continue;
        }
        const center=tri[0].map((_,k)=>(tri[0][k]+tri[1][k]+tri[2][k])/3);
        if(center[2]>floor+.01 && !covered(center))patches.push(tri);
      }
    }
    return {patches,limited:false};
  }
  return {planar,surface,sketchFrame,overhangs,bounds,boundary,section,sample,projection,coverage,edgeVertices:c=>[faces[c],faces[next(c)]]};
}

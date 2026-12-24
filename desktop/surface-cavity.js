// One strength per opposite triangle edge (three values per face). The viewer
// fades this signal by metric distance to that edge, keeping large faces clean.
function surfaceCavity(xyz, faces, topology=surfaceTopology(xyz,faces)) {
  const count=faces.length,out=new Float32Array(count);
  const normal=topology.normals,pair=topology.twins;
  const parent=new Int32Array(count/3);
  const next=i=>i%3===2?i-2:i+1;
  function root(f){while(parent[f]!==f){parent[f]=parent[parent[f]];f=parent[f];}return f;}
  for(let f=0;f<parent.length;f++)parent[f]=f;
  for(let i=0;i<count;i++)if(pair[i]>i)parent[root(Math.floor(i/3))]=root(Math.floor(pair[i]/3));
  const closed=new Uint8Array(count/3).fill(1),volume=new Float64Array(count/3),absolute=new Float64Array(count/3);
  for(let f=0;f<count;f+=3){
    if(!normal[f] && !normal[f+1] && !normal[f+2])continue;
    const r=root(f/3),origin=faces[r*3]*3;
    for(let i=f;i<f+3;i++)if(pair[i]<0)closed[r]=0;
    // Component-local origin avoids cancellation for models far from zero.
    const a=faces[f]*3,b=faces[f+1]*3,c=faces[f+2]*3;
    const ax=xyz[a]-xyz[origin],ay=xyz[a+1]-xyz[origin+1],az=xyz[a+2]-xyz[origin+2];
    const bx=xyz[b]-xyz[origin],by=xyz[b+1]-xyz[origin+1],bz=xyz[b+2]-xyz[origin+2];
    const cx=xyz[c]-xyz[origin],cy=xyz[c+1]-xyz[origin+1],cz=xyz[c+2]-xyz[origin+2];
    const v=ax*(by*cz-bz*cy)+ay*(bz*cx-bx*cz)+az*(bx*cy-by*cx);
    volume[r]+=v;absolute[r]+=Math.abs(v);
  }
  for(let i=0;i<count;i++){
    const j=pair[i];if(j<i || j<0)continue;
    const f=i-i%3,g=j-j%3,r=root(f/3);
    const a=faces[i]*3,b=faces[next(i)]*3;
    const ex=xyz[b]-xyz[a],ey=xyz[b+1]-xyz[a+1],ez=xyz[b+2]-xyz[a+2],len=Math.hypot(ex,ey,ez);
    const nx=normal[f+1]*normal[g+2]-normal[f+2]*normal[g+1];
    const ny=normal[f+2]*normal[g]-normal[f]*normal[g+2];
    const nz=normal[f]*normal[g+1]-normal[f+1]*normal[g];
    const sign=closed[r] && volume[r]<-absolute[r]*1e-12?-1:1;
    const sine=sign*(ex*nx+ey*ny+ez*nz)/len;
    // Coplanar triangulation and near-flat floating point noise have no crease.
    if(sine>=-1e-5)continue;
    const cosine=normal[f]*normal[g]+normal[f+1]*normal[g+1]+normal[f+2]*normal[g+2];
    const strength=Math.min(1,Math.atan2(-sine,cosine)/(Math.PI/2));
    out[next(next(i))]=strength;out[next(next(j))]=strength;
  }
  return out;
}

// Three independent linearly interpolated finite-segment fields per corner.
// Fan nodes keep shells that touch at one vertex independent. The priority
// flood accepts at most four sources per fan, bounding work and memory even
// when a scanned surface has many short concave edges inside one band.
function cavityField(xyz, faces, width, topology=surfaceTopology(xyz,faces)) {
  if(!(width>0) || !Number.isFinite(width))return null;
  const strengths=surfaceCavity(xyz,faces,topology), count=faces.length;
  const own=new Int32Array(count).fill(-1),sources=[];
  const next=i=>i%3===2?i-2:i+1;
  for(let i=0;i<count;i++){
    if(own[i]>=0)continue;
    const strength=strengths[i];
    // Smoothly suppress tiny tessellation bends between four and seven degrees.
    const t=Math.max(0,Math.min(1,(strength*90-4)/3));
    if(!t)continue;
    const edge=next(i),a=faces[edge]*3,b=faces[next(edge)]*3;
    const dx=xyz[b]-xyz[a],dy=xyz[b+1]-xyz[a+1],dz=xyz[b+2]-xyz[a+2];
    const twin=topology.twins[edge];
    own[i]=own[next(next(twin))]=sources.length;
    sources.push({a,dx,dy,dz,inverse:1/(dx*dx+dy*dy+dz*dz),h:Math.sqrt(strength*t*t*(3-2*t)),edge});
  }
  if(!sources.length)return null;
  const parent=new Int32Array(count);
  for(let i=0;i<count;i++)parent[i]=i;
  function root(i){while(parent[i]!==i){parent[i]=parent[parent[i]];i=parent[i];}return i;}
  for(let i=0;i<count;i++){
    const j=topology.twins[i];if(j<i || j<0)continue;
    parent[root(i)]=root(next(j));parent[root(next(i))]=root(j);
  }
  // Corners in a fan form its one-ring. Walk their outgoing half-edges and
  // the unpaired incoming edge at an open boundary, visiting each neighbor once.
  const head=new Int32Array(count).fill(-1),link=new Int32Array(count);
  for(let f=0;f<count;f+=3){
    const n=topology.normals;
    if(!n[f] && !n[f+1] && !n[f+2])continue;
    for(let i=f;i<f+3;i++){
      const node=root(i);
      parent[i]=node;link[i]=head[node];head[node]=i;
    }
  }
  function value(v,s){
    const p=v*3,{a,dx,dy,dz}=s;
    const px=xyz[p]-xyz[a],py=xyz[p+1]-xyz[a+1],pz=xyz[p+2]-xyz[a+2];
    const t=Math.max(0,Math.min(1,(px*dx+py*dy+pz*dz)*s.inverse));
    const ex=px-t*dx,ey=py-t*dy,ez=pz-t*dz;
    return s.h*(1-Math.sqrt(ex*ex+ey*ey+ez*ez)/width);
  }
  const heap=[];
  function push(node,id,score){
    const item={node,id,score};
    let i=heap.length;
    heap.push(item);
    while(i>0){
      const parent=(i-1)>>1;
      if(heap[parent].score>=score)break;
      heap[i]=heap[parent];i=parent;
    }
    heap[i]=item;
  }
  function pop(){
    const top=heap[0],last=heap.pop();
    if(!heap.length)return top;
    let i=0;
    while(i*2+1<heap.length){
      let child=i*2+1;
      if(child+1<heap.length && heap[child+1].score>heap[child].score)child++;
      if(heap[child].score<=last.score)break;
      heap[i]=heap[child];i=child;
    }
    heap[i]=last;
    return top;
  }
  for(let id=0;id<sources.length;id++){
    const {edge,h}=sources[id];
    push(parent[edge],id,h);
    push(parent[next(edge)],id,h);
  }
  const accepted=new Map();
  function spread(node,id,score){
    const present=accepted.get(node);
    if(present && (present.length===4 || present.includes(id)))return;
    const priority=Math.min(score,value(faces[node],sources[id]));
    if(priority>0)push(node,id,priority);
  }
  while(heap.length){
    const {node,id,score}=pop();let list=accepted.get(node);
    if(list && (list.length===4 || list.includes(id)))continue;
    if(!list){list=[];accepted.set(node,list);}list.push(id);
    for(let c=head[node];c!==-1;c=link[c]){
      spread(parent[next(c)],id,score);
      const previous=next(next(c));
      if(topology.twins[previous]<0)spread(parent[previous],id,score);
    }
  }
  const result=new Float32Array(3*count);
  for(let f=0;f<count;f+=3){
    if(!accepted.has(parent[f]) && !accepted.has(parent[f+1]) && !accepted.has(parent[f+2]))continue;
    const seen=new Set(),selected=[],nearby=[];
    function candidate(id){
      const s=sources[id],a=value(faces[f],s),b=value(faces[f+1],s),c=value(faces[f+2],s);
      return {sum:a+b+c,samples:[a,b,c,(a+b)/2,(b+c)/2,(c+a)/2,(a+b+c)/3]};
    }
    for(let k=0;k<3;k++)if(own[f+k]>=0 && !seen.has(own[f+k])){
      seen.add(own[f+k]);selected.push(candidate(own[f+k]));
    }
    for(let k=0;k<3 && selected.length<3;k++)for(const id of accepted.get(parent[f+k])||[]){
      if(!seen.has(id)){seen.add(id);nearby.push(candidate(id));}
    }
    // Favor the crease that adds the most coverage. On a turned groove several
    // collinear rim segments may meet one corner with identical strength. Taking
    // the three strongest peaks can drop the entire opposite rim on alternating faces.
    const coverage=[0,0,0,0,0,0,0];
    function include(samples){for(let i=0;i<coverage.length;i++)coverage[i]=Math.max(coverage[i],samples[i]);}
    for(const s of selected)include(s.samples);
    while(selected.length<3 && nearby.length){
      let best=-1,gain=0;
      for(let j=0;j<nearby.length;j++){
        let extra=0;
        for(let i=0;i<coverage.length;i++)extra+=Math.max(0,nearby[j].samples[i]-coverage[i]);
        if(extra>0 && (best<0 || extra>gain+1e-6 ||
           Math.abs(extra-gain)<=1e-6 && nearby[j].sum>nearby[best].sum)){
          best=j;gain=extra;
        }
      }
      if(best<0)break;
      const s=nearby.splice(best,1)[0];selected.push(s);include(s.samples);
    }
    for(let channel=0;channel<selected.length;channel++)for(let k=0;k<3;k++)
      result[3*(f+k)+channel]=selected[channel].samples[k];
  }
  return result;
}

// Shared unit face normals and consistently wound manifold half-edge pairs.
// Zero-area faces do not participate in adjacency.
function surfaceTopology(xyz, faces) {
  const corners=faces.length,vertices=xyz.length/3;
  const normals=new Float64Array(corners),twins=new Int32Array(corners).fill(-1);
  const firstEdge=new Int32Array(vertices).fill(-1),nextEdge=new Int32Array(corners);
  const next=c=>c%3===2?c-2:c+1;
  for(let f=0;f<corners;f+=3){
    const a=faces[f]*3,b=faces[f+1]*3,c=faces[f+2]*3;
    const ux=xyz[b]-xyz[a],uy=xyz[b+1]-xyz[a+1],uz=xyz[b+2]-xyz[a+2];
    const vx=xyz[c]-xyz[a],vy=xyz[c+1]-xyz[a+1],vz=xyz[c+2]-xyz[a+2];
    const x=uy*vz-uz*vy,y=uz*vx-ux*vz,z=ux*vy-uy*vx;
    const area=Math.hypot(x,y,z);
    if(!area)continue;
    normals[f]=x/area;normals[f+1]=y/area;normals[f+2]=z/area;
    for(let i=f;i<f+3;i++){
      const lo=Math.min(faces[i],faces[next(i)]);
      nextEdge[i]=firstEdge[lo];firstEdge[lo]=i;
    }
  }
  // Bucket undirected edges by their lower endpoint; reject boundaries,
  // inconsistent winding, and edges touched by more than two visible faces.
  const first=new Int32Array(vertices).fill(-1),second=new Int32Array(vertices);
  for(let lo=0;lo<vertices;lo++){
    for(let i=firstEdge[lo];i!==-1;i=nextEdge[i]){
      const hi=Math.max(faces[i],faces[next(i)]);
      if(first[hi]===-1){first[hi]=i;second[hi]=-1;}
      else second[hi]=second[hi]===-1?i:-2;
    }
    for(let i=firstEdge[lo];i!==-1;i=nextEdge[i]){
      const hi=Math.max(faces[i],faces[next(i)]);
      if(first[hi]!==i)continue;
      const k=second[hi];first[hi]=-1;
      if(k<0 || faces[i]!==faces[next(k)])continue;
      twins[i]=k;twins[k]=i;
    }
  }
  return {normals,twins};
}

// One shading normal per triangle corner. Vertices and face IDs stay in slicer order.
function surfaceNormals(xyz, faces, topology=surfaceTopology(xyz, faces)) {
  const corners=faces.length,faceNormals=topology.normals,twins=topology.twins;
  const parent=new Int32Array(corners);
  const next=c=>c%3===2?c-2:c+1;
  for(let i=0;i<corners;i++)parent[i]=i;
  function root(c){
    while(parent[c]!==c){parent[c]=parent[parent[c]];c=parent[c];}
    return c;
  }
  const threshold=Math.cos(35*Math.PI/180);
  for(let i=0;i<corners;i++){
    const k=twins[i];
    if(k<=i)continue;
    const a=i-i%3,b=k-k%3;
    const cosine=faceNormals[a]*faceNormals[b]+faceNormals[a+1]*faceNormals[b+1]+faceNormals[a+2]*faceNormals[b+2];
    if(cosine>=threshold){parent[root(i)]=root(next(k));parent[root(next(i))]=root(k);}
  }

  // Weight by corner angle so retriangulating a planar quad does not bias the light.
  const sums=new Float32Array(corners*3);
  for(let i=0;i<corners;i++){
    const a=3*faces[i],b=3*faces[next(i)],c=3*faces[next(next(i))];
    const ux=xyz[b]-xyz[a],uy=xyz[b+1]-xyz[a+1],uz=xyz[b+2]-xyz[a+2];
    const vx=xyz[c]-xyz[a],vy=xyz[c+1]-xyz[a+1],vz=xyz[c+2]-xyz[a+2];
    const angle=Math.atan2(Math.hypot(uy*vz-uz*vy,uz*vx-ux*vz,ux*vy-uy*vx),ux*vx+uy*vy+uz*vz);
    const base=root(i)*3,f=i-i%3;
    for(let d=0;d<3;d++)sums[base+d]+=angle*faceNormals[f+d];
  }
  for(let i=0;i<corners;i++){
    if(parent[i]!==i)continue;
    const a=3*i,len=Math.hypot(sums[a],sums[a+1],sums[a+2])||1;
    for(let d=0;d<3;d++)sums[a+d]/=len;
  }
  for(let i=0;i<corners;i++){
    const base=3*root(i);
    if(base!==3*i)for(let d=0;d<3;d++)sums[3*i+d]=sums[base+d];
  }
  return sums;
}

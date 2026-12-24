// Neighbouring plates are display geometry. Face indices used by the editing
// tools and jobs always belong to the active plate alone.
function createPlateWorld(redraw){
  const meshes=new Map();
  let rows=[],models=[],active=0,bed=[0,0],beds=[],extent=0,mesh=null,signature='';
  function rebuild(){
    const cols=Math.ceil(Math.sqrt(rows.length)),pitch=bed.map(n=>n+12);
    const position=i=>[(i%cols)*pitch[0],-Math.floor(i/cols)*pitch[1]];
    const origin=position(active);
    beds=rows.map((row,i)=>({i,name:row.name,at:position(i).map((n,j)=>n-origin[j])}));
    const neighbors=[];
    for(const {i,at} of beds){
      if(i===active)continue;
      for(const item of models[i]||[]){
        const data=meshes.get(item.token);
        if(data?.ready)neighbors.push({i,data,size:item.size,center:[item.center[0]+at[0],item.center[1]+at[1],item.center[2]]});
      }
    }
    extent=beds.reduce((r,{at})=>Math.max(r,Math.hypot(...at)),0);
    const count=neighbors.reduce((n,{data})=>n+data.indices.length,0);
    mesh=null;
    if(count){
      const xyz=new Float32Array(count*3),normals=new Int16Array(count*3),ranges=[];
      let p=0;
      for(const {i,data,center,size} of neighbors){
        const start=p;
        for(const index of data.indices){
          for(let k=0;k<3;k++)xyz[p++]=data.xyz[index*3+k]+center[k];
        }
        for(let j=start;j<p;j+=9){
          const ax=xyz[j+3]-xyz[j],ay=xyz[j+4]-xyz[j+1],az=xyz[j+5]-xyz[j+2];
          const bx=xyz[j+6]-xyz[j],by=xyz[j+7]-xyz[j+1],bz=xyz[j+8]-xyz[j+2];
          const nx=ay*bz-az*by,ny=az*bx-ax*bz,nz=ax*by-ay*bx;
          const scale=32767/(Math.hypot(nx,ny,nz)||1);
          for(let t=j;t<j+9;t+=3){normals[t]=nx*scale;normals[t+1]=ny*scale;normals[t+2]=nz*scale;}
        }
        ranges.push({i,start,end:p,center,size});
      }
      mesh={xyz,normals,ranges};
    }
    redraw();
  }
  function sync(state,newModels,size){
    const key=JSON.stringify([state.active,state.rows.map(p=>p.name),newModels,size]);
    if(signature===key)return;
    signature=key;rows=state.rows;active=state.active;models=newModels;bed=size.slice();
    const used=new Set(models.flat().map(p=>p.token));
    for(const key of meshes.keys())if(!used.has(key))meshes.delete(key);
    for(const [i,items] of models.entries())if(i!==active)for(const item of items){
      if(meshes.has(item.token))continue;
      meshes.set(item.token,{vertices:new Uint8Array(item.vertices),faces:new Uint8Array(item.faces)});
      post({cmd:'plate_scene_chunk',token:item.token,stream:'vertices',offset:0});
    }
    rebuild();
  }
  function chunk(m){
    const data=meshes.get(m.token);
    if(!data||data.ready)return;
    const next=readMeshChunk(m,data);
    if(next)post({cmd:'plate_scene_chunk',token:m.token,...next});
    else{
      data.xyz=new Float32Array(data.vertices.buffer);data.indices=new Uint32Array(data.faces.buffer);
      data.ready=true;rebuild();
    }
  }
  function triangleAt(x,y,a,b,c){
    const dx=b[0]-a[0],dy=b[1]-a[1],ex=c[0]-a[0],ey=c[1]-a[1],det=dx*ey-dy*ex;
    if(Math.abs(det)<1e-8)return -Infinity;
    const u=((x-a[0])*ey-(y-a[1])*ex)/det,v=(dx*(y-a[1])-dy*(x-a[0]))/det;
    return u>=0 && v>=0 && u+v<=1?a[2]+u*(b[2]-a[2])+v*(c[2]-a[2]):-Infinity;
  }
  function corners(at,project){
    return [[-1,-1],[1,-1],[1,1],[-1,1]].map(([x,y])=>project([at[0]+x*bed[0]/2,at[1]+y*bed[1]/2,0]));
  }
  function pick(x,y,project,best){
    let index=active;
    for(const {i,at} of beds){
      const [a,b,c,d]=corners(at,project);
      const z=Math.max(triangleAt(x,y,a,b,c),triangleAt(x,y,a,c,d));
      if(z>best){best=z;index=i;}
    }
    if(mesh)for(const {i,start,end,center,size} of mesh.ranges){
      // Reject parts outside the pointer ray before testing individual faces.
      let left=Infinity,right=-Infinity,top=Infinity,bottom=-Infinity;
      for(let corner=0;corner<8;corner++){
        const [px,py]=project(center.map((n,k)=>n+size[k]*((corner & (1<<k))?.5:-.5)));
        left=Math.min(left,px);right=Math.max(right,px);top=Math.min(top,py);bottom=Math.max(bottom,py);
      }
      if(x<left || x>right || y<top || y>bottom)continue;
      for(let j=start;j<end;j+=9){
        const v=mesh.xyz;
        const z=triangleAt(x,y,project(v.subarray(j,j+3)),project(v.subarray(j+3,j+6)),project(v.subarray(j+6,j+9)));
        if(z>best){best=z;index=i;}
      }
    }
    return index;
  }
  // Share the active mesh's depth buffer when GTK falls back to the CPU.
  function raster(image,depth,project,scaleX,scaleY){
    if(!mesh)return;
    const {xyz,normals}=mesh,{width,height,data}=image;
    for(let j=0;j<xyz.length;j+=9){
      const triangle=[];
      for(let k=j;k<j+9;k+=3){
        const [x,y,z]=project(xyz.subarray(k,k+3));triangle.push([x*scaleX,y*scaleY,z]);
      }
      const [a,b,c]=triangle;
      const x0=Math.max(0,Math.floor(Math.min(a[0],b[0],c[0]))),x1=Math.min(width-1,Math.ceil(Math.max(a[0],b[0],c[0])));
      const y0=Math.max(0,Math.floor(Math.min(a[1],b[1],c[1]))),y1=Math.min(height-1,Math.ceil(Math.max(a[1],b[1],c[1])));
      const light=.77+.23*(normals[j+2]-.5*normals[j]-.3*normals[j+1])/38000;
      for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){
        const z=triangleAt(x+.5,y+.5,a,b,c),p=y*width+x;
        if(z<=depth[p])continue;
        depth[p]=z;
        data[4*p]=121*light;data[4*p+1]=160*light;data[4*p+2]=161*light;data[4*p+3]=255;
      }
    }
  }
  return {sync,chunk,pick,raster,corners,get active(){return active;},get beds(){return beds;},
    get mesh(){return mesh;},get extent(){return extent;},
    resize(size){if(rows.length)sync({rows,active},models,size);}};
}

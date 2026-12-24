// Bounding box in build-plate coordinates. A multi-selection has plate-aligned axes.
function selectionFrame(items){
  if(items.length<2)return items[0];
  const low=[Infinity,Infinity,Infinity],high=[-Infinity,-Infinity,-Infinity];
  for(const p of items){
    const corner=[p.xy[0]-p.size[0]/2,p.xy[1]-p.size[1]/2,p.bottom];
    for(let k=0;k<3;k++){
      low[k]=Math.min(low[k],corner[k]);high[k]=Math.max(high[k],corner[k]+p.size[k]);
    }
  }
  const size=high.map((v,k)=>v-low[k]);
  return {xy:[low[0]+size[0]/2,low[1]+size[1]/2],bottom:low[2],size,baseSize:size,
          scale:[100,100,100],angles:[0,0,0]};
}

// A world-axis stretch affects each local axis by its projection on that world axis.
function groupScaleLimits(items,axis){
  let min=.0001,max=100;
  for(const p of items){
    const row=axis>=0 && axis<3 ? rotationBasis(p.angles)[axis] : [1,1,1];
    for(let k=0;k<3;k++){
      const weight=row[k]*row[k];
      if(weight<1e-16)continue;
      const lo=.01/p.scale[k],hi=10000/p.scale[k];
      min=Math.max(min,Math.sqrt(Math.max(0,1+(lo*lo-1)/weight)));
      max=Math.min(max,Math.sqrt(1+(hi*hi-1)/weight));
    }
  }
  return [min,max];
}

function previewGroup(members,pivot,frame,pose){
  const basis=rotationBasis(pose.angles), factors=pose.scale.map(v=>v/100);
  const dx=pose.xy[0]-frame.xy[0], dy=pose.xy[1]-frame.xy[1];
  let lowest=Infinity;
  for(const {vertices,original} of members){
    for(let i=0;i<original.length;i+=3){
      const x=(original[i]-pivot[0])*factors[0];
      const y=(original[i+1]-pivot[1])*factors[1];
      const z=(original[i+2]-pivot[2])*factors[2];
      vertices[i]=pivot[0]+dx+basis[0][0]*x+basis[0][1]*y+basis[0][2]*z;
      vertices[i+1]=pivot[1]+dy+basis[1][0]*x+basis[1][1]*y+basis[1][2]*z;
      vertices[i+2]=pivot[2]+basis[2][0]*x+basis[2][1]*y+basis[2][2]*z;
      lowest=Math.min(lowest,vertices[i+2]);
    }
  }
  const lift=pivot[2]-frame.size[2]/2-lowest;
  for(const {vertices} of members){
    for(let i=2;i<vertices.length;i+=3)vertices[i]+=lift;
  }
  return [pivot[0]+dx,pivot[1]+dy,pivot[2]+lift];
}

// Cache each mesh's actual projected extents once when the box gesture begins.
function projectedBounds(items,scene){
  const origin=scene.project([0,0,0]);
  const [ex,ey,ez]=[[1,0,0],[0,1,0],[0,0,1]].map(axis=>scene.project(axis).map((v,i)=>v-origin[i]));
  return items.map(p=>{
    const vertices=scene.vertices(p);
    let left=Infinity,right=-Infinity,top=Infinity,bottom=-Infinity;
    for(let i=0;i<vertices.length;i+=3){
      const x=origin[0]+ex[0]*vertices[i]+ey[0]*vertices[i+1]+ez[0]*vertices[i+2];
      const y=origin[1]+ex[1]*vertices[i]+ey[1]*vertices[i+1]+ez[1]*vertices[i+2];
      left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=Math.max(bottom,y);
    }
    return {id:p.id,left,right,top,bottom};
  });
}

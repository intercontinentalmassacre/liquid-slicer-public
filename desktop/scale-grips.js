// The axes follow the part. Project the three local basis vectors into the workbench.
function scaleGripLayout(project,center,part){
  const basis=rotationBasis(part.angles);
  const origin=project(center);
  const projected=[0,1,2].map(i=>{
    const p=project(center.map((v,j)=>v+basis[j][i]));
    return [p[0]-origin[0],p[1]-origin[1]];
  });
  const pixelsPerMm=Math.hypot(...projected.map(v=>v[0]));
  const radius=Math.max(60,Math.min(145,Math.hypot(...part.size)*pixelsPerMm*.46));
  const grips=[];
  const clearance=(dx,dy)=>Math.min(Infinity,...grips.map(g=>
    Math.hypot(dx-g.direction[0]*g.length,dy-g.direction[1]*g.length)));
  for(const [dx,dy] of projected){
    const norm=Math.hypot(dx,dy), fraction=norm/pixelsPerMm;
    // An axis pointing at the camera gets a short vertical screen handle.
    const direction=fraction<.06 ? [0,-1] : [dx/norm,dy/norm];
    const length=fraction<.06 ? 32 : Math.max(52,radius*fraction);
    const [x,y]=direction.map(v=>v*length);
    if(clearance(x,y)<38 && clearance(-x,-y)>clearance(x,y)){
      direction[0]*=-1;direction[1]*=-1;
    }
    grips.push({direction,length});
  }
  const length=radius+22;
  const diagonals=[[1,-1],[-1,-1],[1,1],[-1,1]].map(d=>d.map(v=>v*Math.SQRT1_2));
  const direction=diagonals.find(([x,y])=>clearance(x*length,y*length)>48) || diagonals[0];
  grips.push({direction,length});
  return grips;
}

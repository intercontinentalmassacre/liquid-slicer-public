// Orthographic shadow map in bed millimetres. Store the nearest caster above
// each texel so a foot and an overhang can have different penumbras.
function plateShadowMap(xyz, faces, count, floor, limit=448, sectionZ=null) {
  if(!count)return null;
  const p=new Float32Array(xyz.length);
  let left=Infinity,right=-Infinity,bottom=Infinity,top=-Infinity,maxHeight=0;
  for(let i=0;i<xyz.length;i+=3){
    const z=Math.max(0,xyz[i+2]-floor);
    const x=xyz[i]+.40*z, y=xyz[i+1]+.16*z;
    p[i]=x;p[i+1]=y;p[i+2]=z;
    left=Math.min(left,x);right=Math.max(right,x);
    bottom=Math.min(bottom,y);top=Math.max(top,y);maxHeight=Math.max(maxHeight,z);
  }
  const penumbra=z=>.24+.22*z;
  const pad=penumbra(maxHeight);
  const scale=Math.min(24,(limit-6)/(Math.max(right-left,top-bottom)+2*pad));
  const margin=pad+2/scale;
  const width=Math.ceil((right-left+2*margin)*scale),height=Math.ceil((top-bottom+2*margin)*scale);
  left-=margin;bottom-=margin;
  // Shift by half a texel so integers are sample centres.
  for(let i=0;i<p.length;i+=3){
    p[i]=(p[i]-left)*scale-.5;p[i+1]=(p[i+1]-bottom)*scale-.5;
  }
  const topHeight=sectionZ===null?Infinity:sectionZ-floor;
  const depth=new Float32Array(width*height).fill(Infinity);
  for(let f=0;f<count;f+=3){
    let a=faces[f]*3,b=faces[f+1]*3,c=faces[f+2]*3;
    if(p[a+1]>p[b+1])[a,b]=[b,a];
    if(p[b+1]>p[c+1])[b,c]=[c,b];
    if(p[a+1]>p[b+1])[a,b]=[b,a];
    const dy=p[c+1]-p[a+1];
    if(!dy)continue;
    const longX=(p[c]-p[a])/dy,longZ=(p[c+2]-p[a+2])/dy;
    const middleY=p[b+1]-p[a+1],span=p[b]-p[a]-middleY*longX;
    if(Math.abs(span)<1e-7)continue;
    const dzdx=(p[b+2]-p[a+2]-middleY*longZ)/span;
    for(let half=0;half<2;half++){
      const start=half?b:a,end=half?c:b;
      const first=Math.ceil(p[start+1]),stop=Math.ceil(p[end+1]);
      if(first===stop)continue;
      const shortX=(p[end]-p[start])/(p[end+1]-p[start+1]);
      for(let y=first;y<stop;y++){
        const x1=p[a]+(y-p[a+1])*longX,x2=p[start]+(y-p[start+1])*shortX;
        const x=Math.ceil(Math.min(x1,x2)),last=Math.ceil(Math.max(x1,x2));
        let z=p[a+2]+(y-p[a+1])*longZ+(x-x1)*dzdx;
        for(let i=y*width+x,stopX=y*width+last;i<stopX;i++,z+=dzdx)
          if(z<=topHeight && z<depth[i])depth[i]=z;
      }
    }
  }

  // Three nested box footprints approximate a soft kernel. A difference map
  // spreads each texel in constant time, even high above the plate.
  const stride=width+1,sums=new Float64Array(stride*(height+1));
  for(let y=0,i=0;y<height;y++)for(let x=0;x<width;x++,i++){
    const z=depth[i];if(!Number.isFinite(z))continue;
    const radius=penumbra(z)*scale,opacity=1/(1+z/36);
    for(let band=1;band<=3;band++){
      const r=Math.round(radius*band/3),value=opacity/(3*(2*r+1)**2);
      const lo=(y-r)*stride,hi=(y+r+1)*stride;
      sums[lo+x-r]+=value;sums[lo+x+r+1]-=value;
      sums[hi+x-r]-=value;sums[hi+x+r+1]+=value;
    }
  }
  const alpha=new Uint8ClampedArray(width*height);
  for(let y=0;y<height;y++){
    let row=0;
    for(let x=0;x<width;x++){
      const i=y*stride+x;
      row+=sums[i];sums[i]=row+(y?sums[i-stride]:0);
      alpha[y*width+x]=255*sums[i];
    }
  }
  return {left,bottom,scale,width,height,alpha};
}

function plateShadowTexture(xyz,faces,count,floor,limit,sectionZ=null){
  const map=plateShadowMap(xyz,faces,count,floor,limit,sectionZ);
  if(!map)return null;
  const {left,bottom,scale,width,height,alpha}=map;
  const canvas=document.createElement('canvas');
  canvas.width=width;canvas.height=height;
  const ctx=canvas.getContext('2d'),image=ctx.createImageData(width,height);
  for(let i=0;i<alpha.length;i++)image.data[4*i+3]=alpha[i];
  ctx.putImageData(image,0,0);
  return {canvas,left,bottom,mmPerTexel:1/scale};
}

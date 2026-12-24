// A bevel has its own selectable face normal, giving six faces, twelve edges and eight corners.
function createViewCube(svg, choose){
  const ns=svg.namespaceURI;
  const bevel=.68, panels=[];
  const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
  const names=[['слева','справа'],['спереди','сзади'],['снизу','сверху']];
  function element(tag,parent){
    const node=document.createElementNS(ns,tag);
    parent.appendChild(node);
    return node;
  }
  for(const x of [-1,0,1])for(const y of [-1,0,1])for(const z of [-1,0,1]){
    const direction=[x,y,z], fixed=[0,1,2].filter(i=>direction[i]!==0);
    if(!fixed.length)continue;
    // Each vertex lies on one outer plane, with the other two coordinates inset.
    const vertices=[];
    for(const axis of fixed){
      const sides=direction.map((sign,i)=>sign?[sign*(i===axis?1:bevel)]:[-bevel,bevel]);
      for(const a of sides[0])for(const b of sides[1])for(const c of sides[2])vertices.push([a,b,c]);
    }
    if(vertices.length===4)[vertices[2],vertices[3]]=[vertices[3],vertices[2]];
    const group=element('g',svg);
    const name='Вид '+fixed.map(i=>names[i][Number(direction[i]>0)]).join(', ');
    group.setAttribute('role','button');group.setAttribute('aria-label',name);
    element('title',group).textContent=name;
    const polygon=element('polygon',group);
    let label;
    if(fixed.length===1){
      const axis=fixed[0];
      group.dataset.axis='xyz'[axis];
      label=element('text',group);
      label.textContent=(direction[axis]>0?'+':'−')+'XYZ'[axis];
    }
    group.onclick=()=>choose(direction);
    group.onkeydown=e=>{
      if(e.key==='Enter' || e.key===' '){e.preventDefault();choose(direction);return;}
      if(!['ArrowRight','ArrowDown','ArrowLeft','ArrowUp'].includes(e.key))return;
      e.preventDefault();
      const visible=panels.filter(p=>!p.group.hasAttribute('hidden'));
      const step=e.key==='ArrowRight'||e.key==='ArrowDown'?1:-1;
      const index=visible.findIndex(p=>p.group===group);
      visible[(index+step+visible.length)%visible.length].group.focus();
    };
    group.onfocus=()=>{for(const panel of panels)panel.group.setAttribute('tabindex',panel.group===group?'0':'-1');};
    panels.push({group,polygon,label,direction,vertices,length:Math.sqrt(fixed.length)});
  }
  let lastAz,lastPolar;
  return function update(right,up,eye,az,polar){
    if(az===lastAz && polar===lastPolar)return;
    lastAz=az;lastPolar=polar;
    let nearest,front=-Infinity;
    const focused=document.activeElement;
    for(const panel of panels){
      const {group,polygon,label,direction,vertices,length}=panel;
      const facing=dot(eye,direction)/length;
      group.toggleAttribute('hidden',facing<.015);
      group.setAttribute('aria-pressed',String(facing>1-1e-8));
      if(facing<.015){group.setAttribute('tabindex','-1');continue;}
      if(facing>front){nearest=group;front=facing;}
      const points=vertices.map(v=>[44+27*dot(right,v),44-27*dot(up,v)]);
      polygon.setAttribute('points',points.map(p=>p.map(n=>n.toFixed(2)).join(',')).join(' '));
      if(label){
        label.toggleAttribute('hidden',facing<.24);
        label.setAttribute('x',44+27*dot(right,direction));
        label.setAttribute('y',44-27*dot(up,direction));
      }
    }
    const tabStop=svg.contains(focused) && !focused.hasAttribute('hidden')?focused:nearest;
    for(const {group} of panels)group.setAttribute('tabindex',group===tabStop?'0':'-1');
    if(svg.contains(focused) && focused.hasAttribute('hidden'))tabStop.focus();
  };
}

// A single setting is shared by the inspector, scene and profile canvas.
(() => {
  const enabled=document.getElementById('sketchGridEnabled'), size=document.getElementById('sketchGridSize');
  const allowed=[.1,.5,1,2,5,10], storageKey='liquid-sketch-grid-v1';
  try{
    const saved=JSON.parse(localStorage.getItem(storageKey));
    if(saved && allowed.includes(saved.size))size.value=String(saved.size);
    if(saved && typeof saved.enabled==='boolean')enabled.checked=saved.enabled;
  }catch(_){}
  window.sketchGridStep=()=>enabled.checked && allowed.includes(Number(size.value)) ? Number(size.value) : 0;
  window.sketchGridPoint=(point,step=window.sketchGridStep())=>{
    if(!Number.isFinite(step) || step<=0)return point.slice();
    return point.map(value=>{
      if(!Number.isFinite(value))return value;
      const snapped=Math.sign(value)*Math.round(Math.abs(value)/step)*step;
      return snapped===0 ? 0 : Number(snapped.toPrecision(14));
    });
  };
  function changed(){
    try{localStorage.setItem(storageKey,JSON.stringify({enabled:enabled.checked,size:Number(size.value)}));}catch(_){}
    if(window.webkit?.messageHandlers?.liquid)
      window.liquidDesktop?.postMessage({cmd:'sketch_grid_preferences',enabled:enabled.checked,size:Number(size.value)});
    window.refreshSketchProfile?.();
    window.syncSceneTools?.();
  }
  window.liquidDesktop?.onMessage(message=>{
    const prefs=message.preferences;
    if(!prefs || typeof prefs.sketchGridEnabled!=='boolean' || !allowed.includes(prefs.sketchGridSize))return;
    enabled.checked=prefs.sketchGridEnabled;size.value=String(prefs.sketchGridSize);
    window.refreshSketchProfile?.();window.syncSceneTools?.();
  });
  enabled.addEventListener('input',changed);
  size.addEventListener('input',changed);
  window.sketchGridToggle=()=>{
    if(enabled.disabled)return;
    enabled.checked=!enabled.checked;
    enabled.dispatchEvent(new Event('input',{bubbles:true}));
  };
})();

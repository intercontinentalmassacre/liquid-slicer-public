// Both scene surfaces edit the same live sketch draft. Only its editor owns geometry.
(() => {
  const panel=get('sketchDimensionField'), input=get('sketchDimensionValue'), note=get('sketchDimensionError');
  let active=null, latestNative=0;

  function reply(session,fields){
    post({cmd:'sketch_dimension_field',session,...fields});
  }
  function finish(accept,focus=false){
    if(!active)return;
    const {session}=active;
    active=null;
    window.sketchDimensionEditor.finish(accept);
    if(session!==null)reply(session,{close:true});
    else{
      panel.hidden=true;
      if(focus)get('view').focus({preventScroll:true});
    }
  }
  function start(target,session){
    finish(false);
    const value=viewer.canEditSketchDimension(target) ? window.sketchDimensionEditor?.begin(target) : null;
    if(!Number.isFinite(value)){
      if(session!==null)reply(session,{close:true});
      return null;
    }
    active={session,lastValue:value,unit:target.kind==='angle' ? '°' : 'мм'};
    return value;
  }
  function position(){
    const anchor=active?.anchor;
    if(!anchor)return;
    const {clientWidth:w,clientHeight:h}=panel.parentElement;
    const x=Math.min(w-panel.offsetWidth-5,anchor[0]-panel.offsetWidth/2);
    const y=anchor[1]+14+panel.offsetHeight<h ? anchor[1]+14 : anchor[1]-14-panel.offsetHeight;
    panel.style.left=Math.max(5,x)+'px';
    panel.style.top=Math.max(5,Math.min(h-panel.offsetHeight-5,y))+'px';
  }
  function update(text,accept){
    const entry=active;
    if(!entry)return;
    const numeric=typeof text==='string' && /^\+?(?:\d+(?:[.,]\d*)?|[.,]\d+)$/.test(text.trim());
    const value=numeric ? Number(text.trim().replace(',','.')) : NaN;
    let error=entry.unit==='°' ? 'Введите угол в градусах.' : 'Введите размер в миллиметрах.';
    if(Number.isFinite(value)){
      error=value===entry.lastValue ? '' : window.sketchDimensionEditor.input(value);
      if(!error)entry.lastValue=value;
    }
    if(entry!==active)return;
    if(accept && !error){finish(true,true);return;}
    if(entry.session!==null){reply(entry.session,{error:error || ''});return;}
    input.setAttribute('aria-invalid',String(!!error));
    note.textContent=error || '';
    note.hidden=!error;
    position();
  }

  window.closeSketchDimension=()=>finish(false);
  window.sketchDimensionInteraction=({action,target,session,text})=>{
    if(!Number.isSafeInteger(session) || session<1)return;
    if(action==='begin'){
      if(session<=latestNative)return;
      latestNative=session;
      const value=start(target,session);
      if(value!==null)reply(session,{value,unit:active.unit});
    }else if(active?.session===session){
      if(action==='cancel')finish(false);
      if(action==='input' || action==='accept')update(text,action==='accept');
    }
  };
  window.openSketchDimension=(target,anchor)=>{
    const value=start(target,null);
    if(value===null)return;
    active.anchor=anchor;
    get('sketchDimensionUnit').textContent=active.unit;
    input.setAttribute('aria-label',active.unit==='°' ? 'Угол в градусах' : 'Размер в миллиметрах');
    input.value=value.toLocaleString('ru-RU',{useGrouping:false,maximumSignificantDigits:17});
    input.setAttribute('aria-invalid','false');
    note.textContent='';note.hidden=true;panel.hidden=false;
    position();
    input.focus({preventScroll:true});input.select();
  };
  input.addEventListener('input',()=>update(input.value,false));
  input.addEventListener('keydown',e=>{
    if(e.isComposing)return;
    if(e.key==='Escape' || e.key==='Enter'){
      e.preventDefault();e.stopPropagation();
      if(e.key==='Escape')finish(false,true);
      else update(input.value,true);
    }
  });
  input.addEventListener('blur',()=>{if(active?.session===null)finish(false);});
  document.addEventListener('pointerdown',e=>{
    if(active?.session!==null || panel.contains(e.target))return;
    finish(false);
    if(e.target===get('view')){e.preventDefault();e.stopPropagation();}
  },true);
  window.addEventListener('resize',position);
})();

(() => {
  const toolbar=get('modelTools'), canvas=get('view');
  const buttons=Array.from(toolbar.querySelectorAll('[data-tool]'));
  const camera=document.querySelector('.camera-tools'), panel=get('orientation'), form=nativeForm();
  if(window.webkit?.messageHandlers?.liquid)document.documentElement.classList.add('native-scene-tools');
  let revision=0;
  let previous='', queued=false;
  function sync(){
    queued=false;
    const rect=canvas.getBoundingClientRect();
    const hasScene=!!viewer.token && !showingLayers && parts.length>0;
    const state={page:workspacePage,visible:hasScene && workspacePage==='prepareTab',
      cameraVisible:!showingLayers && (!!viewer.token || viewer.multiplePlates),
      enabled:!toolbar.inert && !get('settings').disabled, cameraEnabled:!get('settings').disabled,
      width:Math.round(rect.width),
      height:Math.round(rect.height), revision, camera:[], fields:[], footer:[],
      bottom:Math.max(0,Math.round(innerHeight-rect.bottom)),active:'orbit',tools:[]};
    if(toolbar.hidden===state.visible)toolbar.hidden=!state.visible;
    for(const button of buttons){
      if(button.hidden || workspacePage!=='prepareTab')continue;
      const name=button.dataset.tool;
      const symbol=button.querySelector('use').getAttribute('href').slice(1).replace(/Icon$/, '').toLowerCase();
      state.tools.push({name,icon:'liquid-'+symbol+'-symbolic',label:button.getAttribute('aria-label'),
        hint:button.title,enabled:!button.disabled});
      if(button.getAttribute('aria-pressed')==='true')state.active=name;
    }
    for(const button of camera.querySelectorAll('button')){
      state.camera.push({id:button.id,active:button.getAttribute('aria-pressed')==='true',
        label:button.querySelector('span').textContent, hint:button.title});
    }
    form.targets.clear();
    if(hasScene && !panel.hidden){
      const page=panel.querySelector('[data-fields]:not([hidden])');
      if(page){
        state.token=JSON.stringify([viewer.token,[...selectedParts],page.dataset.fields]);
        state.fields=form.rows(page);
        state.footer=form.rows(panel.querySelector('.transform-actions'));
      }
    }
    const serialized=JSON.stringify(state);
    if(serialized!==previous){previous=serialized;post({cmd:'scene_tools',state});}
  }
  function schedule(){if(!queued){queued=true;queueMicrotask(sync);}}
  window.syncSceneTools=schedule;
  new MutationObserver(schedule).observe(toolbar,{attributes:true,subtree:true,
    attributeFilter:['aria-pressed','disabled','inert','hidden']});
  new MutationObserver(schedule).observe(panel,{attributes:true,subtree:true,childList:true,characterData:true,
    attributeFilter:['hidden','disabled','open','min','max','aria-pressed']});
  new MutationObserver(schedule).observe(camera,{attributes:true,subtree:true,childList:true,attributeFilter:['aria-pressed','aria-label']});
  new ResizeObserver(schedule).observe(canvas);
  window.sceneFieldAction=({id,action,value,token,revision:serial})=>{
    revision=serial;
    const page=panel.querySelector('[data-fields]:not([hidden])');
    const node=form.targets.get(id);
    if(page && token===JSON.stringify([viewer.token,[...selectedParts],page.dataset.fields]) && node &&
       !showingLayers && !panel.hidden && !node.matches(':disabled') && !get('settings').disabled){
      if(action==='click')node.click();
      else if(action==='section')node.open=value;
      else if(action==='enter')node.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
      else applyNativeField(node,action,value);
    }
    schedule();
  };
  window.sceneCamera=id=>{
    const button=get(id);
    if(camera.contains(button) && !get('settings').disabled && !showingLayers)button.click();
    previous='';schedule();
  };
  window.selectSceneTool=name=>{
    const button=buttons.find(b=>b.dataset.tool===name);
    if(button && !button.hidden && !button.disabled && !toolbar.inert && workspacePage==='prepareTab' && !get('settings').disabled){
      button.click();
    }
    previous='';schedule();
  };
  schedule();
})();

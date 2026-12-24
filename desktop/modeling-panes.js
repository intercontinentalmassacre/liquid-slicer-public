// The same tree and parameters share a single dock on smaller displays.
(() => {
  const editor=get('modelingEditor'), tree=get('modelingShowTree'), fields=get('modelingShowFields');
  const fieldPane=get('modelingFields'), heading=get('modelingTitle'), context=get('modelingContext');
  const headerActions=get('modelingHeaderActions');
  const headerButtons=Array.from(headerActions.querySelectorAll('button'),button=>({
    button, text:button.querySelector('span'), railButton:get(button.dataset.railButton),
    name:button.dataset.action,
  }));
  let actions=[];
  let stage=null;

  for(const {button,name} of headerButtons)button.onclick=()=>window.sceneSketchAction(name);

  function syncHeaderActions(){
    const showActions=stage && stage!=='idle' && !document.documentElement.classList.contains('native-scene-tools') &&
      fieldPane.getClientRects().length;
    let hasActions=false;
    for(const {button,text,railButton,name} of headerButtons){
      const action=showActions && actions.find(action=>action.name===name);
      button.hidden=!action;
      railButton.classList.toggle('in-modeling-header',!!action);
      if(!action)continue;
      hasActions=true;
      button.disabled=!action.enabled;
      button.title=action.hint || action.label;
      button.setAttribute('aria-label',action.label);
      if(text && text.textContent!==action.label)text.textContent=action.label;
    }
    headerActions.hidden=!hasActions;
  }

  function show(next){
    editor.dataset.pane=next;
    tree.setAttribute('aria-pressed',String(next==='tree'));
    fields.setAttribute('aria-pressed',String(next==='fields'));
    syncHeaderActions();
  }
  tree.onclick=()=>show('tree');
  fields.onclick=()=>show('fields');
  window.showModelingFields=()=>show('fields');
  window.syncModelingPanes=(next,caption,description='',sketchTools=[])=>{
    const title=next==='idle' ? 'Моделирование' : caption || 'Параметры';
    if(heading.textContent!==title)heading.textContent=title;
    if(context.textContent!==description){
      context.textContent=description;
      context.title=description;
    }
    context.hidden=!description;
    actions=sketchTools;
    const other=get('modelingOtherFields'), drafting=get('modelingFeatureStart').hidden;
    if(other.hidden!==drafting)other.hidden=drafting;
    if(stage!==next){
      stage=next;
      show(stage && stage!=='idle' ? 'fields' : 'tree');
    }else syncHeaderActions();
  };
  const auxiliary=['modelingDimensions','modelingHole','modelingPrimitive','booleanTools'];
  window.updateModelingPreview=(owner,action,args)=>{
    const active=args && !editor.hidden && get(owner).open && !get('modelingFeatureStart').hidden &&
      !get('modelingToggle').matches(':disabled') && !showingLayers;
    if(active)window.cadPreview.request(owner,{action,token:viewer.token,part:selectedPartId || null,
      selection:[...selectedParts],...args});
    else window.cadPreview.clear(owner);
  };
  window.addEventListener('cadpreviewchange',()=>{
    for(const owner of auxiliary)showCadPreviewStatus(get(owner+'PreviewStatus'),owner);
  });
  window.syncSolidPreviews=open=>{
    const primitive=primitiveSpec(), valid=primitive.dimensions.every(n=>n>=.01 && n<=10000);
    window.updateModelingPreview('modelingPrimitive','add_primitive',
      open && valid && !get('addPrimitive').disabled ? primitive : null);
    window.updateModelingPreview('booleanTools','boolean',open && !get('applyBoolean').disabled ?
      {operation:get('booleanOperation').value,base:get('booleanBase').value} : null);
  };
  show('tree');
})();

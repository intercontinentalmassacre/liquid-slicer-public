(() => {
  let plates={active:0,rows:[{name:'Стол 1',locked:false,parts:0,printable:0}]};
  const editCommands=new Set([
    'open','replace_model','plane_cut','repair','edit_faces','auto_orient','boolean','surface_text','finish_edge','edit_edge_feature','cad_extrude', 'cad_linear_pattern', 'cad_circular_pattern','set_feature_tip',
    'add_drain_plug','bake_cavity','bake_texture','mirror_supports','group','ungroup','group_transform',
    'orient','reset_scale','mirror','place_face','align_faces','duplicate','arrange','remove','cut','paste','undo_plate','redo_plate',
    'split_objects','set_instances','merge_objects','rename','add_primitive','center_selection',
    'drop_selection','fit_selection','convert_units','size_selection','position_hole','remove_feature','part_settings','part_flags',
    'preview_repair_triangle','add_repair_triangle'
  ]);
  window.isLockedPlateEdit=cmd=>editCommands.has(cmd);
  window.plateLocked=false;
  window.canRunBatch=()=>plates.rows.some((p,i)=>
    !p.locked && p.printable>0 && (get('batchScope').value==='all'||i===plates.active));
  get('batchScope').onchange=()=>controls();
  const select=get('plateSelect'),name=get('plateName');
  select.onchange=()=>edit('plate_switch',{target:Number(select.value)});
  get('plateAdd').onclick=()=>edit('plate_add');
  get('plateCopy').onclick=()=>edit('plate_copy');
  get('plateLock').onclick=()=>edit('plate_lock');
  get('plateRemove').onclick=()=>edit('plate_remove');
  name.onkeydown=e=>{if(e.key==='Enter')get('plateRename').click();};
  get('plateRename').onclick=()=>{
    if(name.reportValidity())edit('plate_rename',{name:name.value});
  };
  get('sliceAll').onclick=()=>prepare('slice_all');
  for(const [id,field] of [['partHide','hidden'],['partExclude','print_enabled']]){
    get(id).onclick=()=>{
      const turnOn=get(id).getAttribute('aria-pressed')!=='true';
      edit('part_flags',{field,value:field==='hidden'?turnOn:!turnOn});
    };
  }
  window.plateBarAction=(id,value,activePlate)=>{
    const node=get(id);
    if(activePlate!==plates.active || showingLayers || node.matches(':disabled'))return;
    if(id==='plateSelect'){
      if(!plates.rows[value] || value===plates.active)return;
      select.value=String(value);select.onchange();
    }else{
      if(id==='plateRename')name.value=value;
      node.click();
    }
  };
  window.syncVirtualPlates=busy=>{
    const plate=plates.rows[plates.active];
    const chosen=parts.filter(p=>selectedParts.has(p.id));
    for(const node of [select,name,get('plateRename'),get('plateAdd'),get('plateLock')])node.disabled=busy;
    get('plateCopy').disabled=busy||!plate.parts;
    get('plateRemove').disabled=busy||plate.locked||plate.parts>0||plates.rows.length<=1;
    get('sliceAll').disabled=busy||!db||!plates.rows.some(p=>p.printable>0);
    get('partFlags').hidden=chosen.length===0;
    const hide=get('partHide'),exclude=get('partExclude');
    const hidden=chosen.length>0&&chosen.every(p=>p.hidden);
    const printCandidates=chosen.filter(p=>!p.cutter);
    const excluded=chosen.length>0&&printCandidates.every(p=>p.printEnabled===false);
    for(const [button,current,on,off] of [
      [hide,hidden,'Показать в сцене','Скрыть в сцене'],
      [exclude,excluded,'Включить в печать','Исключить из печати']
    ]){
      button.disabled=busy||plate.locked||(button===exclude&&!printCandidates.length);
      button.textContent=current?on:off;
      button.setAttribute('aria-pressed',String(current));
    }
    return {...plates,busy:!!busy,copy:!get('plateCopy').disabled,
      remove:!get('plateRemove').disabled,slice:!get('sliceAll').disabled};
  };
  host.onMessage(m=>{
    if(m.chunk)viewer.worldChunk(m);
    if(!m.plates)return;
    plates=m.plates;
    if(m.worldModels)viewer.setWorld(plates,m.worldModels,!!m.parts);
    const multi=plates.rows.length>1,fit=get('fitBed');
    document.body.classList.toggle('multiple-plates',multi);
    const label=multi?'Все столы':'Весь стол';
    if(fit.querySelector('span').textContent!==label)fit.querySelector('span').textContent=label;
    fit.title=multi?'Показать все столы проекта':'Показать стол целиком';
    fit.setAttribute('aria-label',fit.title);
    const plate=plates.rows[plates.active],lock=get('plateLock');
    window.plateLocked=plate.locked;
    select.replaceChildren(...plates.rows.map((p,i)=>new Option(
      p.name+' · '+p.parts+(p.locked?' · заблокирован':''),i)));
    select.value=String(plates.active);
    name.value=plate.name;
    lock.textContent=plate.locked?'Разблокировать':'Заблокировать';
    lock.setAttribute('aria-pressed',String(plate.locked));
    viewer.lockPlate(plate.locked);
    controls();
  });
})();

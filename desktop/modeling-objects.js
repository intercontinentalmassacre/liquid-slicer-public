function modelingObjectEditor(){
  const section=get('modelingObjects'), list=get('modelingObjectList');
  const empty=get('modelingObjectEmpty'), count=get('modelingObjectCount');
  const pages=get('modelingObjectPages'), pageLabel=get('modelingObjectPage');
  const previous=get('modelingObjectPrev'), next=get('modelingObjectNext');
  const clear=get('modelingClearSelection');
  const commands=[
    ['modelingUndo','undo_plate'],['modelingRedo','redo_plate'],
    ['modelingDuplicate','duplicate'],['modelingRemove','remove']
  ];
  const pageSize=8;
  const inputs=new Map();
  let open=false, page=0, plateKey, focusKey, rowsKey, history={};

  function update(node,property,value){
    if(node[property]!==value)node[property]=value;
  }
  function canSelect(){
    return open && section.open && !get('modelingToggle').matches(':disabled') && !!viewer.token;
  }
  function rowsForPage(){
    const names=new Map();
    const start=page*pageSize, end=start+pageSize;
    const rows=[];
    parts.forEach((part,index)=>{
      const seen=(names.get(part.name)||0)+1;
      names.set(part.name,seen);
      if(index<start || index>=end)return;
      const title=seen===1 ? part.name : part.name+' ('+seen+')';
      const role=[part.cutter ? 'Заготовка отверстия' : part.printEnabled===false ? 'Без печати' : '',
        part.hidden ? 'Скрыта' : '',part.group ? 'Группа '+part.group : ''].filter(Boolean).join(' · ');
      rows.push([part.id,title,role]);
    });
    return rows;
  }
  function render(rows){
    inputs.clear();
    list.replaceChildren(...rows.map(([id,title,role])=>{
      const row=document.createElement('label');
      const input=document.createElement('input');
      input.type='checkbox';
      input.id='modelingObject-'+id;
      input.oninput=()=>{
        if(canSelect() && parts.some(part=>part.id===id) && input.checked!==selectedParts.has(id))
          pickPart(id,true);
        else update(input,'checked',selectedParts.has(id));
      };
      row.append(input,document.createTextNode(title));
      if(role){
        const note=document.createElement('small');
        note.textContent=role;
        row.append(note);
      }
      inputs.set(id,input);
      return row;
    }));
  }
  function sync(panelOpen){
    open=panelOpen;
    const plate=get('plateSelect').value;
    if(plate!==plateKey){
      plateKey=plate;
      page=0;
      focusKey=null;
    }
    const selected=parts.filter(part=>selectedParts.has(part.id));
    const single=selected.length===1 ? selected[0].id : null;
    if(single!==focusKey && single!==null)
      page=Math.floor(parts.findIndex(part=>part.id===single)/pageSize);
    focusKey=single;
    const pageCount=Math.max(1,Math.ceil(parts.length/pageSize));
    page=Math.min(page,pageCount-1);
    const rows=rowsForPage();
    const key=JSON.stringify(rows);
    if(rowsKey!==key){
      rowsKey=key;
      render(rows);
    }
    const picking=canSelect();
    for(const [id,input] of inputs){
      update(input,'checked',selectedParts.has(id));
      update(input,'disabled',!picking);
    }
    update(empty,'hidden',parts.length>0);
    update(count,'hidden',!parts.length);
    update(count,'textContent',selected.length ? 'Выбрано '+selected.length+' из '+parts.length : 'На столе: '+parts.length);
    update(clear,'hidden',!selected.length);
    update(clear,'disabled',!picking || !selected.length);
    update(pages,'hidden',pageCount<2);
    update(pageLabel,'textContent',(page+1)+' / '+pageCount);
    update(previous,'disabled',!open || !section.open || page===0);
    update(next,'disabled',!open || !section.open || page===pageCount-1);

    const editable=open && !get('modelingToggle').matches(':disabled') && (!!viewer.token || !parts.length);
    const matchingHistory=String(history.plate)===plate;
    const enabled=[matchingHistory && history.undo,matchingHistory && history.redo,selected.length>0,selected.length>0];
    for(const [i,[id]] of commands.entries())update(get(id),'disabled',!editable || !enabled[i]);
  }
  previous.onclick=()=>{if(!previous.disabled){page--;sync(open);}};
  next.onclick=()=>{if(!next.disabled){page++;sync(open);}};
  clear.onclick=()=>{
    if(!canSelect())return;
    selectParts([]);
    controls();
  };
  for(const [id,command] of commands){
    const button=get(id);
    button.onclick=()=>{
      sync(open);
      if(!button.disabled)edit(command);
    };
  }
  host.onMessage(message=>{
    if(!message.plateHistory)return;
    history=message.plateHistory;
    window.syncSceneTools?.();
  });
  return {sync};
}

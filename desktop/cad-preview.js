function createCadPreview({send,viewer,notify,delay=150}){
  let current=null, serial=0;
  const signatures=new Map();
  const sceneToken=()=>viewer.token ?? null;

  function cancel(entry){
    send({cmd:'cancel_cad_preview',request:entry.request});
  }

  function publish(entry,data){
    delete entry.transfer;
    const error=data.error || (viewer.setCadPreview(data.noChange ? null : data)===false ?
      'Не удалось показать предпросмотр.' : '');
    entry.phase=error ? 'error' : 'ready';
    entry.noChange=data.noChange;
    entry.error=error || undefined;
    notify();
  }

  function requestChunk(entry,next){
    entry.transfer.next=next;
    send({cmd:'cad_preview_chunk',request:entry.request,token:entry.token,...next});
  }

  function matches(data){
    return current?.phase==='running' && data.request===current.request &&
      (data.token ?? null)===current.token && (data.part ?? null)===current.part;
  }

  function discard(){
    const previous=current;
    if(!previous)return;
    current=null;
    clearTimeout(previous.timer);
    if(previous.phase==='running')cancel(previous);
    if(previous.phase==='ready' && !previous.noChange)viewer.setCadPreview(null);
  }

  return {
    request(owner,args){
      const token=args.token ?? null, part=args.part ?? null;
      if(token!==sceneToken()){
        this.clear(owner);
        return;
      }
      const signature=JSON.stringify(args);
      // Repeated inspector syncs must not let an unchanged owner reclaim the viewport.
      if(signatures.get(owner)===signature)return;
      signatures.set(owner,signature);
      discard();
      const entry={owner,token,part,request:++serial,phase:'waiting'};
      current=entry;
      entry.timer=setTimeout(()=>{
        if(current!==entry)return;
        if(token!==sceneToken()){this.clear(owner);return;}
        entry.phase='running';
        send({...args,cmd:'cad_preview',request:entry.request,token,part});
      },delay);
      notify();
    },
    clear(owner){
      signatures.delete(owner);
      if(current?.owner!==owner)return;
      discard();
      notify();
    },
    status(owner){
      if(current?.owner!==owner)return null;
      return {phase:current.phase,error:current.error};
    },
    sync(){
      if(current && current.token!==sceneToken())this.clear(current.owner);
    },
    receive(data){
      this.sync();
      if(!matches(data) || current.transfer)return;
      if(data.error || data.noChange || (typeof data.vertices==='string' && typeof data.faces==='string')){
        publish(current,data);
        return;
      }
      const validSize=value=>Number.isSafeInteger(value) && value>0 && value%12===0;
      try{
        if(!validSize(data.vertices) || !validSize(data.faces))throw new Error('Invalid CAD preview size');
        current.transfer={data,vertices:new Uint8Array(data.vertices),faces:new Uint8Array(data.faces)};
      }catch(_){
        cancel(current);
        publish(current,{error:'Не удалось загрузить сетку предпросмотра.'});
        return;
      }
      requestChunk(current,{stream:'vertices',offset:0});
    },
    receiveChunk(chunk){
      this.sync();
      if(!matches(chunk) || !current.transfer)return;
      const transfer=current.transfer;
      if(!chunk.error && (chunk.stream!==transfer.next.stream || chunk.offset!==transfer.next.offset))return;
      try{
        if(chunk.error || !chunk.chunk)throw new Error('Missing CAD preview chunk');
        const next=readMeshChunk(chunk,transfer);
        if(next){requestChunk(current,next);return;}
        cancel(current);
        publish(current,{...transfer.data,vertices:new Float32Array(transfer.vertices.buffer),
          faces:new Uint32Array(transfer.faces.buffer)});
      }catch(_){
        cancel(current);
        publish(current,{error:chunk.error || 'Не удалось загрузить сетку предпросмотра.'});
      }
    }
  };
}

function showCadPreviewStatus(node,owner){
  if(!node)return;
  const result=window.cadPreview?.status(owner);
  const label=result?.phase==='error' ? result.error :
    result && result.phase!=='ready' ? 'Расчёт предпросмотра…' : '';
  if(node.textContent!==label)node.textContent=label;
  if(node.hidden!==!label)node.hidden=!label;
}

window.cadPreview=createCadPreview({send:post,viewer,
  notify:()=>window.dispatchEvent(new Event('cadpreviewchange'))});
host.onMessage(message=>{
  if(message.cadPreview)window.cadPreview.receive(message.cadPreview);
  else if(message.cadPreviewChunk)window.cadPreview.receiveChunk(message.cadPreviewChunk);
  else window.cadPreview.sync();
});

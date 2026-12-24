let pendingBatch=null, batchPrepared=null;
window.batchBusy=()=>!!pendingBatch;

function desktopLayoutOptions(){
  return Object.fromEntries(layoutKeys.map(key=>[key,
    get(key).type==='checkbox'?Number(get(key).checked):get(key).type==='number'?get(key).valueAsNumber:get(key).value]));
}

function layoutSupportJob(){
  if(get('mode').value!=='none'&&get('raftStyle').value!=='none')return desktopJobRequest();
  return {mode:'none',resin:{shrinkage:get('shrinkage').valueAsNumber||0}};
}

function setBatchPending(state){
  pendingBatch=state;
  get('cancelBatch').hidden=!state;
  get('cancelBatch').disabled=false;
}

get('runBatch').onclick=()=>{
  if(active||transfer||layoutPending||pendingBatch||!window.canRunBatch())return;
  try{
    const job=desktopJobRequest(),prints=presetRow('prints');
    if(prints.batchScope==='active'&&job.mode==='manual'&&!job.points.length)
      throw Error('Добавьте ручные точки или выберите другой режим опор.');
    const format=job.device.outputFormat??machines[job.device.model]?.format??'ctb';
    if(job.layerRules?.length&&!['ctb','gktwo.ctb'].includes(format))
      throw Error('Для диапазонов экспозиции и паузы выберите CTB-принтер.');
    const settings={prints,printer:desktopJobProfile('printers'),resins:presetRow('resins')};
    setBatchPending({job,project:prints.batchProject?settings:null,mesh:prints.batchMesh});
    status('Подготовка партии…');
    edit('batch_prepare',{options:prints,supportJob:job});
  }catch(error){setBatchPending(null);status(error.message);}
};

get('cancelBatch').onclick=()=>{
  get('cancelBatch').disabled=true;
  controls();
  post({cmd:'cancel_batch'});
};

window.startPreparedBatch=()=>{
  if(!pendingBatch||!batchPrepared||transfer||layoutPending)return;
  if(batchPrepared.batchReload&&batchPrepared.batchModel!==window.loadedPlateModel)return;
  const {job,project,mesh}=pendingBatch;
  const {batchTargets,batchErrors}=batchPrepared;
  batchPrepared=null;
  invalidateSlice();viewer.setHollowSurface();
  active=true;controls();status('Нарезка партии…');
  post({...job,cmd:'slice_all',token:viewer.token,points:viewer.points,drains:viewer.drains,
    supportLinks:viewer.supportLinks,batch:true,batchProject:project,batchMesh:mesh,
    targets:batchTargets,batchErrors});
};

host.onMessage(m=>{
  if(m.batchPrepared){
    batchPrepared=m;
    if(!m.batchReload)layoutPending=false;
    window.startPreparedBatch();
  }
  if(m.batchDone||(m.done&&m.job==='batch_prepare')){
    batchPrepared=null;
    setBatchPending(null);
    controls();
  }
});

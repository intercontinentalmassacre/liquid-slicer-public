// Travel distances in mm, speeds in mm/min, dwell times in seconds.
const motionFields = [
  ['height','Первый подъём, мм',.01,100], ['speed','Скорость подъёма, мм/мин',.01,2000],
  ['height2','Второй подъём, мм',0,100], ['speed2','Скорость второго подъёма, мм/мин',0,2000],
  ['retract','Скорость возврата, мм/мин',.01,2000], ['return2','Участок замедления возврата, мм',0,200],
  ['retract2','Скорость второго возврата, мм/мин',0,2000],
  ['after_cure','Пауза после засветки, с',0,120], ['after_lift','Пауза вверху, с',0,120]
];
function loadMotionSettings(saved, adaptive) {
  const spec=machines[get('machine').value], panel=get('motionSection'), body=get('motionFields');
  panel.hidden=!spec?.lift;
  body.replaceChildren();
  const enabled=get('customMotion');
  enabled.checked=!!saved && !panel.hidden;
  enabled.onchange=()=>{body.hidden=!enabled.checked; dirty();};
  body.hidden=!enabled.checked;
  loadAdaptiveLift(spec,adaptive);
  if(panel.hidden)return;
  const extended=spec.format!=='fdg' && spec.ctb_version!==3;
  for(const [i,title] of ['Нижние слои','Обычные слои'].entries()){
    const section=document.createElement('details'), heading=document.createElement('summary');
    heading.textContent=title;
    section.append(heading);body.append(section);
    const base={height:spec.lift.height[i],speed:spec.lift.speed[i],retract:spec.lift.retract,after_cure:extended?spec.after[i]:0};
    for(const [name,text,min,max] of motionFields){
      if(!extended && !['height','speed','retract'].includes(name))continue;
      if(spec.format==='fdg' && name==='retract' && i===1)continue;
      const label=document.createElement('label'), span=document.createElement('span'), field=document.createElement('input');
      field.type='number';field.min=min;field.max=max;field.step='any';field.required=true;
      field.dataset.motion=name;field.value=saved?.[i]?.[name]??base[name]??0;
      span.textContent=spec.format==='fdg' && name==='retract'?'Общая скорость возврата, мм/мин':text;
      label.append(span,field);section.append(label);
    }
  }
}
function readMotionSettings() {
  if(get('motionSection').hidden || !get('customMotion').checked)return null;
  const rows=Array.from(get('motionFields').children,section=>{
    const row={};
    for(const field of section.querySelectorAll('input')){
      if(!field.checkValidity())throw Error('Проверьте параметры движения платформы.');
      row[field.dataset.motion]=field.valueAsNumber;
    }
    if((row.return2||0)>row.height+(row.height2||0) || row.height2>0 && !row.speed2 || row.return2>0 && !row.retract2)
      throw Error('Проверьте длину второго возврата и скорости включённых этапов.');
    return row;
  });
  if(rows.length===2 && rows[1].retract===undefined)rows[1].retract=rows[0].retract;
  return rows;
}

const adaptiveFields={area:'adaptiveLiftArea',extra_height:'adaptiveLiftExtra',speed_percent:'adaptiveLiftSpeed'};
function loadAdaptiveLift(spec,saved){
  const enabled=get('adaptiveLift');
  const supported=!!spec?.lift && spec.format!=='fdg' && spec.ctb_version!==3;
  get('adaptiveLiftSection').hidden=!spec?.lift;
  enabled.checked=!!saved && supported;
  enabled.disabled=!supported;
  get('adaptiveLiftNote').textContent=supported
    ? 'Обычные слои с большей площадью поднимаются выше и медленнее. Нижние слои используют стандартный цикл.'
    : 'Для адаптивного подъёма нужен CTB v4 или GOO с послойным управлением платформой.';
  get('adaptiveLiftFields').hidden=!enabled.checked;
  for(const [key,value] of Object.entries({area:25,extra_height:2,speed_percent:60}))get(adaptiveFields[key]).value=saved?.[key]??value;
}
get('adaptiveLift').onchange=()=>{get('adaptiveLiftFields').hidden=!get('adaptiveLift').checked;dirty();};
function readAdaptiveLift(quiet=false){
  if(!get('adaptiveLift').checked || get('adaptiveLift').disabled)return null;
  const values={};
  for(const [key,id] of Object.entries(adaptiveFields)){
    const field=get(id);
    if(!field.checkValidity()){
      if(!quiet){revealPresetField('prints',field);field.reportValidity();}
      throw Error('Проверьте параметры адаптивного подъёма.');
    }
    values[key]=field.valueAsNumber;
  }
  return values;
}

let importedScreenGain=null;
let screenGainLoad=0;
function loadScreenGain(grid){
  screenGainLoad++;
  importedScreenGain=null;
  get('screenGainMode').value=grid?'grid':'none';
  get('screenGainGrid').value=grid?.map(row=>row.join(' ')).join('\n')??'';
  updateScreenGain();
}
function readScreenGain(){
  const mode=get('screenGainMode').value;
  if(mode==='none')return null;
  if(mode==='file'){
    if(!importedScreenGain)throw Error('Выберите изображение для карты яркости.');
    return importedScreenGain;
  }
  if(mode==='radial'){
    const inputs=['screenGainCenter','screenGainEdge'].map(get);
    if(!inputs.every(field=>field.checkValidity()))throw Error('Укажите яркость от 1 до 100 %.');
    const [center,edge]=inputs.map(field=>field.valueAsNumber);
    return Array.from({length:33},(_,y)=>Array.from({length:33},(_,x)=>
      Math.round(center+(edge-center)*Math.hypot(x-16,y-16)/Math.hypot(16,16))));
  }
  const grid=get('screenGainGrid').value.trim().split(/\r?\n/).map(row=>row.trim().split(/\s+/).map(Number));
  if(grid.length>64 || grid[0].length>64 ||
    !grid.every(row=>row.length===grid[0].length && row.every(value=>Number.isInteger(value)&&value>=1&&value<=100))){
    throw Error('Введите прямоугольную матрицу до 64×64 со значениями 1–100 %.');
  }
  return grid;
}
function updateScreenGain(){
  const mode=get('screenGainMode').value;
  for(const [id,type] of [['screenGainFileRow','file'],['screenGainRadial','radial'],['screenGainGridRow','grid']])get(id).hidden=mode!==type;
  const preview=get('screenGainPreview'),message=get('screenGainMessage');
  preview.hidden=true;message.hidden=true;
  try{
    const grid=readScreenGain();
    if(!grid)return;
    const ctx=preview.getContext('2d');
    grid.forEach((row,y)=>row.forEach((gain,x)=>{
      const gray=Math.round(gain*2.55);
      ctx.fillStyle='rgb('+gray+','+gray+','+gray+')';
      const x0=Math.floor(x*preview.width/row.length),x1=Math.floor((x+1)*preview.width/row.length);
      const y0=Math.floor(y*preview.height/grid.length),y1=Math.floor((y+1)*preview.height/grid.length);
      ctx.fillRect(x0,y0,x1-x0,y1-y0);
    }));
    preview.hidden=false;
  }catch(error){message.textContent=error.message;message.hidden=false;}
}
for(const id of ['screenGainCenter','screenGainEdge','screenGainMode','screenGainGrid']){
  get(id).oninput=()=>{updateScreenGain();dirty();};
}
get('screenGainFile').onclick=()=>post({cmd:'open_screen_gain',revision:++screenGainLoad});
host.onMessage(message=>{
  if(message.screenGainRevision!==screenGainLoad)return;
  if(message.screenGainError){
    const status=get('screenGainMessage');
    status.textContent=message.screenGainError;status.hidden=false;
  }else if(message.screenGainImage){
    importedScreenGain=message.screenGainImage;
    updateScreenGain();dirty();
  }
});

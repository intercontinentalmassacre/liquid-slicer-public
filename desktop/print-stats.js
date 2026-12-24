// The encoders report cumulative volume and time in the units used by the file.
const statsChart=get('areaChart');
const statsVolumeFormat=new Intl.NumberFormat('ru',{maximumFractionDigits:3});
function resinVolume(ml){
  return ml>0 && ml<.001?'<0,001 мл':statsVolumeFormat.format(ml)+' мл';
}
// Snapshot of the material used for this slice, never the currently edited form.
function resinMaterial(ml){
  const m=layerGeometry?.material;
  if(!m)return '';
  const parts=[];
  if(Number.isFinite(m.density_g_ml)&&m.density_g_ml>0){
    const grams=ml*m.density_g_ml;
    parts.push((grams>0&&grams<.001?'<0,001':statsVolumeFormat.format(grams))+' г');
  }
  if(Number.isFinite(m.bottle_ml)&&m.bottle_ml>0&&Number.isFinite(m.bottle_cost)&&m.bottle_cost>0){
    const cost=ml*m.bottle_cost/m.bottle_ml;
    parts.push((cost>0&&cost<.001?'<0,001':statsVolumeFormat.format(cost))+' ден. ед.');
  }
  return parts.join(' · ');
}
function durationLabel(seconds){
  const s=Math.max(0,Math.round(seconds)),h=Math.floor(s/3600),m=Math.floor(s%3600/60);
  if(h)return h+' ч'+(m?' '+m+' мин':'');
  if(m)return m+' мин'+(s%60?' '+s%60+' с':'');
  return s+' с';
}
function chartX(index,count){
  return count===1?400:800*index/(count-1);
}
const metricPicker=get('statsMetric');
let chartValues=[],chartUnit='',chartPeakLayer=0,hoverLayer=0;
function layerDelta(index,key){
  return layerMetrics[index][key]-(index?layerMetrics[index-1][key]:0);
}
function chartValueLabel(value){
  if(chartUnit==='мл')return resinVolume(value);
  return (value>0 && value<.001?'<0,001':statsVolumeFormat.format(value))+' '+chartUnit;
}
function setupPrintStats(){
  const panel=get('printStats'),count=layerMetrics.length,total=layerMetrics[count-1];
  panel.hidden=!total;
  hoverLayer=0;
  get('chartHover').setAttribute('hidden','');
  if(!total){chartValues=[];chartPeakLayer=0;get('maximumAreaLayer').hidden=true;return;}
  get('chartTimeOption').disabled=!layerMetrics.every(m=>Number.isFinite(m.elapsed_s));
  get('chartResinOption').disabled=!layerMetrics.every(m=>Number.isFinite(m.resin_ml));
  if((metricPicker.value==='time' && get('chartTimeOption').disabled) ||
     (metricPicker.value==='resin' && get('chartResinOption').disabled))metricPicker.value='area';
  const timed=Number.isFinite(total.elapsed_s) && Number.isFinite(total.resin_ml);
  get('statsTotal').textContent=timed?'≈ '+durationLabel(total.elapsed_s)+' · '+resinVolume(total.resin_ml)+(resinMaterial(total.resin_ml)?' · '+resinMaterial(total.resin_ml):''):'';
  const material=layerGeometry?.material;
  get('statsMaterial').title=material?'Плотность: '+(Number.isFinite(material.density_g_ml)&&material.density_g_ml>0?statsVolumeFormat.format(material.density_g_ml)+' г/мл':'не задана')+' · '+(Number.isFinite(material.bottle_cost)&&material.bottle_cost>0&&Number.isFinite(material.bottle_ml)&&material.bottle_ml>0?'Цена: '+statsVolumeFormat.format(material.bottle_cost)+' ден. ед. / '+statsVolumeFormat.format(material.bottle_ml)+' мл (валюта профилем не задана)':'Цена не задана; стоимость не рассчитана'):'';
  get('statsClockNote').textContent=timed && layerGeometry?.timedMotion===false
    ?(layerGeometry.timeCalibration?'Время засветки и пауз с поправкой на слой. Длительность наклона ванны задаёт принтер.'
      :'Время засветки и пауз. Длительность наклона ванны задаёт принтер.'):'';

  buildStatsChart();
}
function buildStatsChart(){
  const count=layerMetrics.length;
  if(!count)return;
  const metric=metricPicker.value,pitch=analysisPitch();
  const key=metric==='time'?'elapsed_s':metric==='resin'?'resin_ml':null;
  chartUnit=key==='elapsed_s'?'с':key==='resin_ml'?'мл':pitch?'мм²':'пикс.';
  const pixelArea=pitch?pitch[0]*pitch[1]:1;
  chartValues=layerMetrics.map((m,i)=>key?layerDelta(i,key):m.pixels*pixelArea);
  chartPeakLayer=1+chartValues.reduce((best,v,i)=>v>chartValues[best]?i:best,0);
  const peak=chartValues[chartPeakLayer-1];
  const peakButton=get('maximumAreaLayer');
  peakButton.hidden=false;
  const peakLabel=key==='elapsed_s'?'Макс. время':key==='resin_ml'?'Макс. расход':'Макс. площадь';
  peakButton.textContent=peakLabel+' · '+chartValueLabel(peak)+' · № '+chartPeakLayer;
  get('maximumAreaJumpLayer').hidden=!!key;
  const y=i=>68-(peak?66*chartValues[i]/peak:0);
  get('chartPeak').textContent=chartValueLabel(peak);
  statsChart.setAttribute('aria-label',(key==='elapsed_s'?'Время слоя':key==='resin_ml'?'Расход смолы':'Площадь сечения')+'. Выбор слоя');
  const points=[];
  function point(i){
    points.push(chartX(i,count).toFixed(2)+' '+y(i).toFixed(2));
  }
  // Preserve both dips and spikes when several layers occupy a screen column.
  point(0);
  const stride=Math.ceil(count/800);
  for(let first=0;first<count;first+=stride){
    let low=first,high=first;
    const limit=Math.min(count,first+stride);
    for(let i=first+1;i<limit;i++){
      if(chartValues[i]<chartValues[low])low=i;
      if(chartValues[i]>chartValues[high])high=i;
    }
    point(Math.min(low,high));
    if(high!==low)point(Math.max(low,high));
  }
  if(count===1){points.unshift('0 '+y(0));points.push('800 '+y(0));}
  else point(count-1);
  const path='M'+points.join(' L');
  get('areaPlot').setAttribute('d',path);
  get('chartFill').setAttribute('d',path+' L800 68 L0 68 Z');
  const jump=get('areaJumpMark');
  if(!key && maximumAreaJumpLayer){
    jump.removeAttribute('hidden');
    jump.setAttribute('cx',chartX(maximumAreaJumpLayer-1,count));
    jump.setAttribute('cy',y(maximumAreaJumpLayer-1));
  }else jump.setAttribute('hidden','');
  get('statsLastLayer').textContent=count>1?'Слой '+count:'';
  statsChart.setAttribute('aria-valuemax',count);
}
function updatePrintStats(){
  const layer=layerMetrics[displayedLayer-1];
  const active=!!layer && !mask.hidden;
  get('statsLayer').textContent=active?'Слой '+displayedLayer+' из '+layerMetrics.length:'';
  const timed=active && !get('chartTimeOption').disabled;
  const hasVolume=active && !get('chartResinOption').disabled;
  get('statsValues').hidden=!timed && !hasVolume;
  get('statsTimeRow').hidden=!timed;get('statsResinRow').hidden=!hasVolume;
  get('statsRemaining').textContent='';
  get('statsMaterial').hidden=true;
  get('areaCursor').style.display=active?'':'none';
  updateChartReading();
  if(!active)return;
  const x=chartX(displayedLayer-1,layerMetrics.length);
  get('areaCursor').setAttribute('x1',x);
  get('areaCursor').setAttribute('x2',x);
  statsChart.setAttribute('aria-valuenow',displayedLayer);
  statsChart.setAttribute('aria-valuetext','Слой '+displayedLayer+' · '+chartValueLabel(chartValues[displayedLayer-1]));
  if(timed){
    get('statsTime').textContent=durationLabel(layerDelta(displayedLayer-1,'elapsed_s'));
    get('statsElapsed').textContent=durationLabel(layer.elapsed_s);
    const remaining=layerMetrics[layerMetrics.length-1].elapsed_s-layer.elapsed_s;
    if(Number.isFinite(remaining))get('statsRemaining').textContent='Осталось '+durationLabel(remaining);
  }
  if(hasVolume){
    const used=layerDelta(displayedLayer-1,'resin_ml');
    get('statsVolume').textContent=resinVolume(used);
    get('statsUsed').textContent=resinVolume(layer.resin_ml);
    const material=resinMaterial(layer.resin_ml);
    get('statsMaterial').hidden=!material;
    get('statsUsedMaterial').textContent=material;
    get('statsLayerMaterial').textContent=resinMaterial(used);
  }
}
function updateChartReading(){
  const n=hoverLayer || (!mask.hidden && displayedLayer);
  get('chartReading').textContent=n && n<=chartValues.length?'№ '+n+' · '+chartValueLabel(chartValues[n-1]):'';
}
function chartLayerAt(e){
  const box=statsChart.getBoundingClientRect();
  if(!box.width || !chartValues.length)return 0;
  const fraction=Math.max(0,Math.min(1,(e.clientX-box.left)/box.width));
  return 1+Math.round(fraction*(chartValues.length-1));
}
statsChart.onpointermove=e=>{
  const n=chartLayerAt(e);
  if(!n || hoverLayer===n)return;
  hoverLayer=n;
  const line=get('chartHover'),x=chartX(n-1,chartValues.length);
  line.setAttribute('x1',x);line.setAttribute('x2',x);line.removeAttribute('hidden');
  updateChartReading();
};
statsChart.onpointerleave=statsChart.onpointercancel=()=>{
  hoverLayer=0;get('chartHover').setAttribute('hidden','');updateChartReading();
};
statsChart.onclick=e=>{
  const n=chartLayerAt(e);
  if(n)navigateAnalysisLayer(n);
};
get('maximumAreaLayer').onclick=()=>{if(chartPeakLayer)navigateAnalysisLayer(chartPeakLayer);};
metricPicker.onchange=()=>{buildStatsChart();updatePrintStats();};
statsChart.onkeydown=e=>{
  const target={ArrowLeft:desiredLayer-1,ArrowRight:desiredLayer+1,Home:1,End:layerMetrics.length}[e.key];
  if(target===undefined)return;
  statsChart.onpointerleave();
  e.preventDefault();navigateAnalysisLayer(Math.max(1,Math.min(layerMetrics.length,target)));
};

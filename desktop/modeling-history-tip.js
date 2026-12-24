function modelingHistoryTip(featureTitle){
  const controls=get('modelingTipControls'), select=get('modelingTip'), end=get('modelingTipEnd');
  let previousOptions=null, selected=null, current=-1;

  function move(tip){
    if(select.disabled || !selected || tip===current || !Number.isInteger(tip) ||
       tip<0 || tip>=selected.features.length || !selectedParts.has(selected.id))return;
    edit('set_feature_tip',{part:selected.id,tip,token:viewer.token});
  }
  select.onchange=()=>move(Number(select.value));
  end.onclick=()=>{if(selected)move(selected.features.length-1);};
  function sync(open){
    selected=open && selectedParts.size===1 ? parts.find(p=>selectedParts.has(p.id)) : null;
    const steps=selected?.features ?? [];
    const hidden=steps.length<2;
    if(controls.hidden!==hidden)controls.hidden=hidden;
    if(hidden)return;
    const names=steps.map((step,i)=>(i+1)+'. '+featureTitle(step));
    const key=JSON.stringify(names);
    if(key!==previousOptions){
      select.replaceChildren(...names.map((name,i)=>new Option(name,String(i))));
      previousOptions=key;
    }
    current=selected.featureTip ?? steps.length-1;
    select.value=String(current);
    const locked=!viewer.token || get('modelingToggle').matches(':disabled') || !get('modelingCancelFeature').hidden;
    if(select.disabled!==locked)select.disabled=locked;
    if(end.disabled!==locked)end.disabled=locked;
    const atEnd=current===steps.length-1;
    if(end.hidden!==atEnd)end.hidden=atEnd;
  }
  return {sync};
}

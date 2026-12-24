// A range overrides ordinary layers only. Earlier rows win where ranges overlap.
function addLayerRule(rule) {
  const row=get('layerRuleTemplate').content.firstElementChild.cloneNode(true);
  const field=k=>row.querySelector('[data-rule="'+k+'"]');
  for(const [k,value] of Object.entries(rule))field(k).value=value;
  const units=()=>{
    const area=field('kind').value==='area';
    for(const key of ['min','max']){
      field(key).parentElement.querySelector('span').textContent=(key==='min'?'От, ':'До, ')+(area?'% стола':'мм');
      if(area)field(key).max='100';else field(key).removeAttribute('max');
    }
  };
  units();field('kind').onchange=()=>{units();dirty();};
  row.querySelector('button').onclick=()=>{row.remove();dirty();focusPrepareField(get('addLayerRule'));};
  get('layerRuleList').append(row);
  return field('kind');
}
function readLayerRules(quiet=false){
  return Array.from(get('layerRuleList').children,row=>{
    const values={};
    for(const field of row.querySelectorAll('[data-rule]')){
      if(!field.checkValidity()){
        if(!quiet)revealPresetField('prints',field);
        throw Error('Проверьте диапазон, экспозицию и паузу.');
      }
      values[field.dataset.rule]=field.type==='number'?field.valueAsNumber:field.value;
    }
    if(values.max<=values.min){
      if(!quiet)revealPresetField('prints',row.querySelector('[data-rule=max]'));
      throw Error('Конец диапазона должен быть больше начала.');
    }
    return values;
  });
}
function loadLayerRules(rules){
  get('layerRuleList').replaceChildren();
  for(const rule of rules)addLayerRule(rule);
}
get('addLayerRule').onclick=()=>{
  const field=addLayerRule({kind:'height',min:0,max:10,exposure:Number(get('normal').value)||2.5,rest:Number(get('rest').value)||0});
  dirty();focusPrepareField(field);
};

// GTK owns the controls. The mask viewer owns file identity, selection and display modes.
(() => {
  const page = get('layersPage'), tools = get('maskTools');
  const form = nativeForm();
  const checks = page.querySelector('.layer-checks');
  const buttonIds = ['ownLayers', 'stackTools', 'exportLayer', 'removeLayerIslands', 'pickMaskPixel', 'binaryMaskToggle',
    'compareLayers', 'measureMask', 'clearMaskMeasure', 'editLayerMask', 'editCtbParameters', 'fitSection', 'zoomOut', 'zoomFit', 'zoomIn',
    'maximumAreaLayer', 'maximumAreaJumpLayer'];
  const sections = ['printStats', 'histogramPanel'];
  let compact = matchMedia('(max-width: 54em)').matches;
  const reportLists = checks.querySelectorAll('select');
  let reportVersion = 0, sentReport = '';
  let sentSeries = null;
  let previous = '', revision = 0, queued = false, cleaning = false;
  const cleanup = get('removeLayerIslands');
  cleanup.onclick = () => {
    if (cleanup.disabled || !layerToken || !displayedLayer) return;
    stopLayerPlayback();
    post({cmd:'remove_layer_islands', layerToken, index:displayedLayer - 1});
  };
  const selectedCleanup = get('removeSelectedIsland');
  selectedCleanup.onclick = () => {
    const island = selectedIsland();
    if (selectedCleanup.hidden || selectedCleanup.disabled || waitingLayer || !layerToken || !island) return;
    stopLayerPlayback();
    post({cmd:'remove_selected_layer_island', layerToken, index:island.layer - 1, signature:island.signature});
  };
  host.onMessage(m => {
    if(m.islandRemoval) {
      cleaning=m.islandRemoval==='running';
      selectedCleanup.disabled=cleaning;
    }
  });

  function visible(node) { return !node.closest('[hidden]'); }
  function checkRows() {
    form.targets.clear();
    const report = [];
    for (const el of checks.querySelectorAll('button,select,span[id]')) {
      if (!visible(el)) continue;
      if (el.matches('select')) {
        report.push(form.control(el, 'select', {value:el.value, options:Array.from(el.options, o => [o.value,o.text])}));
      } else if (el.matches('button')) {
        report.push(form.control(el, 'button'));
      } else if (el.textContent) {
        report.push({id:el.id, type:'note', label:el.textContent, hint:el.title});
      }
    }
    return report;
  }
  function statsDetails() {
    const text = id => visible(get(id)) ? get(id).textContent : '';
    const row = (id, first, last) => visible(get(id)) ? [text(first), text(last)] : null;
    return {index:mask.hidden ? 0 : displayedLayer, layer:text('statsLayer'), remaining:text('statsRemaining'),
      rows:[row('statsTimeRow','statsTime','statsElapsed'), row('statsResinRow','statsVolume','statsUsed'),
            row('statsMaterial','statsLayerMaterial','statsUsedMaterial')], materialHint:get('statsMaterial').title,
      geometry:[text('layerAreaInfo'),text('layerExtentInfo')].filter(Boolean).join(' · '),
      note:text('statsClockNote'), peak:text('chartPeak'), last:text('statsLastLayer')};
  }
  function snapshot() {
    if (!showingLayers || page.classList.contains('without-job')) return null;
    const buttons = {};
    const disabled = cleaning || !layerToken || layerCount < 2 || !displayedLayer;
    if (cleanup.disabled !== disabled) cleanup.disabled = disabled;
    for (const id of buttonIds) {
      const el = get(id);
      if (visible(el)) buttons[id] = {label:el.textContent.trim(), name:el.getAttribute('aria-label'),
        hint:el.title, enabled:!el.disabled, pressed:el.getAttribute('aria-pressed')==='true'};
    }
    const stats = get('printStats'), hist = get('histogramPanel'), metric = get('statsMetric');
    return {token:layerToken, name:get('layerName').textContent, external:externalLayers, compact,
      total:stats.hidden ? '' : get('statsTotal').textContent, findings:!!(islands.length || cups.length || boundsRanges.length || emptyLayerRanges.length),
      reportKey:JSON.stringify([layerToken, reportVersion, ...Array.from(reportLists, el=>el.selectedIndex)]),
      status:get('state').textContent, dimensions:get('dimensions').hidden ? '' : get('dimensions').textContent,
      buttons, tools:!tools.hidden, threshold:visible(get('binaryThresholdLabel')) ? maskThreshold() : null,
      stats:!stats.hidden && {open:stats.open, metric:metric.value, details:stats.open && statsDetails(),
        options:Array.from(metric.options).filter(o=>!o.disabled).map(o=>[o.value,o.text])},
      histogram:!hist.hidden && {open:hist.open, bins:hist.open ? sourceHistogram : null}};
  }
  function sync() {
    queued = false;
    const state = snapshot(), payload = JSON.stringify([state, revision]);
    const series = state?.stats?.open ? chartValues : null;
    if (payload === previous && sentSeries === series) return;
    previous = payload;
    const message = {cmd:'layer_controls', state, revision};
    if (state && state.reportKey !== sentReport) message.report = checkRows();
    sentReport = state?.reportKey || '';
    if (series && series !== sentSeries) {
      const jump = get('areaJumpMark');
      message.series = {values:series, unit:chartUnit, path:get('areaPlot').getAttribute('d'),
        label:statsChart.getAttribute('aria-label'),
        jump:jump.hasAttribute('hidden') ? null : [Number(jump.getAttribute('cx')), Number(jump.getAttribute('cy'))]};
    }
    sentSeries = series;
    post(message);
  }
  function schedule() { if (!queued) { queued = true; queueMicrotask(sync); } }
  const observer = new MutationObserver(schedule);
  for (const el of [get('state').parentElement, page.querySelector('.layer-file'), tools, get('printStats').querySelector('summary'),
                    page.querySelector('.stats-body'), get('statsMetric'), get('maximumAreaLayer'), get('maximumAreaJumpLayer')]) {
    observer.observe(el, {subtree:true, attributes:true, childList:true, characterData:true});
  }
  for (const el of [page, ...sections.map(get)]) observer.observe(el, {attributes:true});
  new MutationObserver(() => { reportVersion++; schedule(); })
    .observe(checks, {subtree:true, attributes:true, childList:true, characterData:true});
  window.setLayerControlsCompact = value => { compact = value; schedule(); };
  page.addEventListener('change', schedule);
  window.layerControlAction = ({id, action, value, token, revision:serial}) => {
    revision = serial;
    const el = get(id);
    if (showingLayers && token === layerToken && el && visible(el) && !el.disabled) {
      if (id === 'areaChart' && action === 'layer' && get('printStats').open) {
        const target = value === 'previous' ? desiredLayer-1 : value === 'next' ? desiredLayer+1 : value;
        if (Number.isInteger(target) && layerCount) navigateAnalysisLayer(Math.max(1,Math.min(layerCount,target)));
      } else if (sections.includes(id)) {
        if (id === 'printStats') statsManuallySet = true;
        el.open = value;
      } else if (action === 'choose' && (id === 'statsMetric' || checks.contains(el)) &&
                 el.matches('select') && Array.from(el.options).some(o=>o.value===value && !o.disabled)) {
        el.value = value; el.dispatchEvent(new Event('change', {bubbles:true}));
      } else if (action === 'click' && el.matches('button') && (buttonIds.includes(id) || checks.contains(el))) {
        el.click();
      } else if (id === 'binaryThreshold' && Number.isInteger(value) && value>=0 && value<=255) {
        el.value = value; el.dispatchEvent(new Event('input', {bubbles:true}));
      }
    }
    schedule();
  };
  window.syncLayerHistogram = schedule;
  document.documentElement.classList.add('native-layer-controls');
  schedule();
})();

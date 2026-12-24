// GTK presents these controls. The workspace still owns validation, selection and job settings.
function nativeForm() {
  const keys = new WeakMap();
  let sequence = 0;
  const targets = new Map();
  function key(node) {
    if (node.id) return node.id;
    if (!keys.has(node)) keys.set(node, 'sidebar-' + ++sequence);
    return keys.get(node);
  }
  function label(node) {
    const named = node.getAttribute('aria-labelledby');
    if (named) return named.split(/\s+/).map(id => get(id).textContent.trim()).join(' · ');
    const fieldLabel = node.labels?.[0];
    const text = fieldLabel?.cloneNode(true);
    text?.querySelectorAll('small,input,select,textarea').forEach(el => el.remove());
    return node.getAttribute('aria-label') || text?.textContent.trim() || node.textContent.trim() || node.title;
  }
  function control(node, type, extra = {}) {
    const id = key(node);
    targets.set(id, node);
    return {id, type, label: label(node), hint: node.title, disabled: node.matches(':disabled'), ...extra};
  }
  function rows(parent) {
    return Array.from(parent.children).flatMap(node => {
      if (node.hidden || node.matches('template,svg,summary,th,thead,.inspector-heading,#cancelBatch,#virtualPlates,[data-rail-target]')) return [];
      if (node.matches('.modeling-feature-node')) {
        const operation=node.querySelector('[id^="modelingEditFeature-"]');
        const toggle=node.querySelector('[id^="modelingToggleSketch-"]');
        const sketch=node.querySelector('[id^="modelingEditSketch-"]');
        if (!operation) return rows(node);
        const button=(el, role) => control(el,'tree-button', {
          id:el.tagName==='BUTTON' ? el.id : el.id+'-static',
          role, active:el.getAttribute('aria-pressed')==='true',
          expanded:el.getAttribute('aria-expanded')==='true',
          icon:el.dataset.featureIcon || '', muted:node.classList.contains('after-tip'),
          static:el.tagName !== 'BUTTON'});
        return [{id:key(node),type:'feature-node',children:[
          {id:key(node)+'-line',type:'feature-line',children:[
            ...(toggle ? [button(toggle,'disclosure')] : []), button(operation,'operation')]},
          ...(sketch && !sketch.hidden ? [button(sketch,'sketch')] : [])]}];
      }
      if (node.id === 'modelingFeatures' && node.open) return rows(node);
      if (node.matches('details')) {
        return [control(node, 'section', {label: node.querySelector('summary').textContent,
          active:node.open, children:node.open ? rows(node) : []})];
      }
      if (node.id === 'part') return [{id:node.id, type:'list', children:rows(node)}];
      if (node.matches('.part-row')) {
        const input = node.querySelector('input');
        return [control(input, 'part', {label: node.querySelector('strong').textContent,
          note: node.querySelector('small').textContent, active: input.checked})];
      }
      if (node.matches('#partName,#instanceCount')) {
        const part=parts.find(p=>p.id===selectedPartId);
        return [control(node,'property',{owner:selectedPartId,
          value:node.id==='partName' ? part?.name || '' : String(part ? parts.filter(p=>p.instance===part.instance).length : 1)})];
      }
      if (node.matches('input[type=radio]')) return [control(node,'tab',{active:node.checked})];
      if (node.matches('button')) {
        const pressed = node.getAttribute('aria-pressed');
        return [control(node, 'button', {active: pressed === 'true', toggle: pressed !== null,
          icon:node.matches('.part-inherit') ? 'liquid-undopoint-symbolic' : undefined,
          clear: node.querySelector('.resin-swatch')?.classList.contains('clear'),
          color: node.querySelector('.resin-swatch')?.style.backgroundColor})];
      }
      if (node.matches('select')) {
        return [control(node, 'select', {value: node.value,
          options: Array.from(node.options, opt => [opt.value, opt.text])})];
      }
      if (node.matches('textarea')) return [control(node,'multiline',{value:node.value})];
      if (node.id==='sketchProfile') return [control(node,'sketch-profile',{profile:window.sketchProfileState?.() || null})];
      if (node.id==='screenGainPreview') return [control(node,'gain-preview',{grid:readScreenGain()})];
      if (node.matches('input')) {
        const source = node.getAttribute('aria-describedby');
        return [control(node, node.id==='modelingHistorySearch' ? 'search' : node.type, {value: node.value, active: node.checked,
          placeholder: node.placeholder, error: node.validationMessage,
          note: (source && get(source)?.textContent) || node.labels?.[0]?.querySelector('small')?.textContent,
          min: node.min, max: node.max, step: node.step, length: node.maxLength})];
      }
      if (node.matches('.transform-axes,.scale-grid')) {
        const groups=node.matches('.scale-grid') ? ['length','scale'] : [''];
        return groups.flatMap(prefix=>{
          const inputs=Array.from(node.querySelectorAll('input')).filter(el=>el.id.startsWith(prefix));
          const children=inputs.map(el=>control(el,'axis',{axis:el.id.slice(-1),value:el.value,
            min:el.min,max:el.max,error:el.validationMessage}));
          const id=key(node)+prefix;
          const group={id,type:'axes',children};
          return prefix ? [{id:id+'-title',type:'heading',label:prefix==='length'?'Размер, мм':'Масштаб, %'},group] : [group];
        });
      }
      if (node.matches('h2')) return [control(node,'page-heading')];
      if (node.matches('.field-title,#cutPinHint,.mirror-tools > span')) {
        return node.textContent.trim() ? [{id:key(node),type:'heading',label:node.textContent.trim()}] : [];
      }
      if (node.matches('h3,p,#count,dt,dd,legend,#meshErrorReport h4,#meshErrorReport li')) {
        const value = node.textContent.trim();
        return value ? [{id: key(node), type: node.matches('h3,legend,h4') ? 'heading' : 'note', label: value}] : [];
      }
      if (node.matches('.list-tools,.model-primary,.contact-actions,.geometry-actions,.parts-heading,.inspector-heading,.part-setting-row,.cut-modes,.mirror-tools,.transform-actions')) {
        return [{type: 'row', id: key(node), children: rows(node)}];
      }
      return rows(node);
    });
  }
  return {key, targets, rows, control};
}

function applyNativeField(node,action,value){
  if(action==='commit'){
      node.dispatchEvent(new Event('change',{bubbles:true}));
  } else {
      if (node.type==='checkbox') node.checked=value;
      else if (node.type==='number') {
        node.setCustomValidity('');
        node.value=value.replace(',','.');
      }
      else node.value=value;
      node.dispatchEvent(new Event('input',{bubbles:true}));
      if (node.type==='number' && value.trim() && !node.value) node.setCustomValidity('Введите число.');
      if (action==='choose') node.dispatchEvent(new Event('change',{bubbles:true}));
  }
}

(() => {
  const aside=get('settingsSidebar');
  const {key,targets,rows,control}=nativeForm();
  let revision=0, previous='', scheduled=false, pendingFocus='';
  function sectionLists(items) {
    const groups = [];
    for (const item of items) {
      if (item.type !== 'section') {
        groups.push(item);
        continue;
      }
      let group = groups.at(-1);
      if (group?.type !== 'section-list') {
        group = {id:item.id+'-list',type:'section-list',children:[]};
        groups.push(group);
      }
      group.children.push({...item,type:'section-row',children:sectionLists(item.children)});
    }
    return groups;
  }
  function snapshot() {
    targets.clear();
    if (aside.hidden || get('settings').hidden) return {visible:false};
    const presets = [['pickPrinter','editPrinter'],['prints','openPrint'],['resins','openMaterial']].map(([id, edit]) => {
      const button = get(id);
      return control(button,'preset',{label:button.querySelector('strong').textContent,
        note:id === 'resins' ?
          ['Смола',get('activeResinFinish').textContent].filter(Boolean).join(' · ') : button.querySelector('.preset-caption').textContent,
        clear:button.querySelector('.resin-swatch')?.classList.contains('clear'),
        color:button.querySelector('.resin-swatch')?.style.backgroundColor,
        edit:control(get(edit),'button',{expanded:get(edit).getAttribute('aria-expanded') === 'true'})});
    });
    const tabs = get('prepareTabs').hidden ? [] : prepareTabs.map(el =>
      control(el,'tab',{navigation:true,active:el.getAttribute('aria-selected') === 'true'}));
    const inspector = aside.querySelector('.profile-inspector:not([hidden]) .inspector-heading');
    const header = inspector ? [
      control(inspector.querySelector('button'),'button'),
      control(inspector.querySelector('h2'),'page-heading'),
    ] : [];
    const body = ['layoutWarning','printerDetails','printEditor','resinEditor','preparePanels']
      .flatMap(id => {
        const el=get(id);
        if (el.hidden) return [];
        if(id!=='layoutWarning')return rows(el);
        const focus=get('focusCollision');
        return [{id,type:'warning',label:el.textContent},...(!focus.hidden ? [control(focus,'button')] : [])];
      });
    const footer = ['printActions','resinActions'].flatMap(id => get(id).hidden ? [] : rows(get(id)));
    return {visible:true, enabled:!get('settings').disabled && !aside.inert,
      page:[aside.dataset.profile, tabs.find(t=>t.active)?.id].join('/'),
      presets,header,tabs,body:sectionLists(body),footer};
  }
  function sync() {
    scheduled = false;
    const state = snapshot();
    const serialized = JSON.stringify([revision,state]);
    if (previous !== serialized || pendingFocus) {
      previous = serialized;
      post({cmd:'prepare_sidebar',state,revision,focus:pendingFocus});
      pendingFocus = '';
    }
  }
  function schedule() {
    if (!scheduled) {scheduled=true; queueMicrotask(sync);}
  }
  function focus(node) {
    for (let parent = node.parentElement; parent && parent !== aside; parent = parent.parentElement) {
      if (parent.matches('details')) parent.open = true;
    }
    pendingFocus=key(node);
    schedule();
  }
  window.focusPrepareField=focus;
  aside.addEventListener('invalid', e => {e.preventDefault(); focus(e.target);}, true);
  new MutationObserver(schedule).observe(aside, {subtree:true,childList:true,characterData:true,attributes:true});
  new MutationObserver(schedule).observe(get('settings'),{attributes:true});
  host.onMessage(message => {if (!message.chunk) schedule();});
  // Keep native typing, validation and dependent controls ordered across the WebKit boundary.
  window.prepareSidebarAction = ({id,action,value,extend,revision:serial}) => {
    revision = serial;
    if (action === 'property') {
      const input=get(id);
      if (value.owner === selectedPartId && selectedPartId && !layoutPending && !active && !transfer && !fieldEdits) {
        input.value=value.text;
        if (id==='partName' && !input.value.trim()) status('Введите название модели.');
        else if (!input.checkValidity()) status('Число экземпляров должно быть целым от 1 до 1000.');
        else get(id==='partName' ? 'renamePart' : 'setInstances').click();
      }
      schedule();return;
    }
    const node = targets.get(id);
    if (!node || !node.isConnected || aside.hidden || get('settings').hidden ||
        aside.inert || get('settings').disabled || node.matches(':disabled')) {schedule();return;}
    if (action === 'part' || action === 'rename') {
      pickPart(node.value, !!extend && action==='part');
      if (action==='rename' && !get('renamePart').disabled) {
        get('modelProperties').open=true; focus(get('partName'));
      }
    } else if (action==='section') {
      node.open=value;
    } else if (action==='navigate') {
      node.click();
      focus(node);
    } else if (action==='click') {
      node.click();
      if (['moveContact','islandContact','drainMode'].includes(id) ||
          (['faceContacts','edgeContacts','buildBranch','buildBrace','pickSurfaceText'].includes(id) && node.getAttribute('aria-pressed')==='true')) pendingFocus='view';
    } else if (action==='enter') {
      node.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
    } else if (action==='shortcut') {
      plateShortcut({...value,target:node,preventDefault(){}});
    } else if (action==='close') {
      aside.querySelector('.profile-inspector:not([hidden]) .inspector-heading button')?.click();
    } else applyNativeField(node,action,value);
    schedule();
  };
  document.documentElement.classList.add('native-sidebar');
  schedule();
})();

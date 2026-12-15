/* Filtering changes visibility only; hidden checkboxes keep their saved draft. */
export function initPluginFilter({page = document} = {}) {
  const form = page.querySelector('[data-plugin-selection]');
  const category = page.querySelector('[data-plugin-category-filter]');
  const search = page.querySelector('[data-plugin-search]');
  if (!form || !category) return null;
  function filter() {
    const query = (search?.value || '').trim().toLocaleLowerCase();
    let visible = 0;
    for (const group of form.querySelectorAll('[data-plugin-category]')) {
      let matches = 0;
      for (const row of group.querySelectorAll('[data-plugin-name]')) {
        row.hidden = !row.dataset.pluginName.toLocaleLowerCase().includes(query);
        if (!row.hidden) matches += 1;
      }
      const count = group.querySelector?.('h4 span');
      if (count) count.textContent = String(matches);
      group.hidden = (category.value !== 'all' && group.dataset.pluginCategory !== category.value) || (Boolean(query) && matches === 0);
      if (!group.hidden) visible += matches;
    }
    form.querySelector('[data-plugin-category-empty]').hidden = visible > 0 || !query && category.value === 'all';
  }
  category.addEventListener('change', filter);
  search?.addEventListener('input', filter);
  return filter;
}

// The host still validates versions, capabilities and live transitions on save.
export function pluginDraft(rows, selected) {
  const names = new Map(rows.map(row => [row.id, row.name]));
  const changed = [], restart = [], missing = [];
  let runtimeChange = false;
  for (const row of rows) {
    const enabled = selected.has(row.id);
    if (enabled !== row.saved) changed.push(row.id);
    if (enabled !== row.running) {
      runtimeChange = true;
      if (row.lifecycle === 'restart') restart.push(row.name);
    }
    if (!enabled) continue;
    for (const id of row.requires) {
      if (!selected.has(id)) missing.push(names.has(id) ? `Enable ${names.get(id)} to use ${row.name}.` : `Install and enable ${id} to use ${row.name}.`);
    }
  }
  return {changed, restart, missing, runtimeChange};
}

export function initPluginSelection(form, save) {
  if (form.hasAttribute('data-read-only')) return () => false;
  const submit = form.querySelector('button[type="submit"]');
  const live = form.querySelector('[data-plugin-live-review]');
  const error = form.querySelector('.field-error');
  const notice = form.querySelector('.plugin-restart-notice');
  const savedStatus = notice.hidden ? '' : notice.textContent;
  const rows = [], required = [];
  for (const element of form.querySelectorAll('[data-installed-id]')) {
    const input = element.querySelector('input[name="plugin"]');
    const id = element.dataset.installedId;
    if (!input) {
      if (element.dataset.running === 'true') required.push(id);
      continue;
    }
    const state = element.querySelector('[data-plugin-state]');
    rows.push({id, input, state, saved: input.checked, status: state.textContent, style: state.dataset.pluginState,
      running: element.dataset.running === 'true', name: element.querySelector('strong').textContent.trim(),
      requires: element.dataset.requires.split(' ').filter(Boolean), lifecycle: element.dataset.lifecycle});
  }
  const selection = () => new FormData(form).getAll('plugin');
  function update() {
    const draft = pluginDraft(rows, new Set([...selection(), ...required]));
    for (const row of rows) {
      const dirty = row.input.checked !== row.saved;
      row.state.textContent = dirty ? (row.input.checked ? 'Enable · unsaved' : 'Disable · unsaved') : row.status;
      row.state.dataset.pluginState = dirty ? 'pending' : row.style;
    }
    const count = draft.changed.length;
    const message = count ? `${count} unsaved ${count === 1 ? 'change' : 'changes'}. ` : '';
    notice.textContent = draft.missing.length ? draft.missing.join(' ') :
      !count ? savedStatus : message + (draft.restart.length ? `Restart required for ${draft.restart.join(', ')}.` :
        draft.runtimeChange ? 'Review to apply now, or save for restart.' : 'Save to keep the current running selection.');
    notice.hidden = !notice.textContent;
    submit.disabled = !count || Boolean(draft.missing.length);
    live.dataset.blocked = String(!draft.runtimeChange || Boolean(draft.restart.length || draft.missing.length));
    live.disabled = live.dataset.blocked === 'true' || live.dataset.ready !== 'true';
    submit.classList.toggle('primary', live.dataset.blocked === 'true' && Boolean(count));
    submit.classList.toggle('secondary', !submit.classList.contains('primary'));
    live.hidden = Boolean(draft.restart.length || draft.missing.length);
  }
  update();
  form.addEventListener('change', () => {error.hidden = true; update();});
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (submit.disabled || form.dataset.busy) return;
    const plugins = selection();
    form.dataset.busy = 'true';
    form.setAttribute('aria-busy', 'true');
    const controls = [...form.querySelectorAll('input:enabled, button:enabled')];
    for (const control of controls) control.disabled = true;
    submit.textContent = 'Saving…';
    error.hidden = true;
    try {
      await save(plugins);
    } catch (failure) {
      for (const control of controls) control.disabled = false;
      submit.textContent = 'Save selection for restart';
      delete form.dataset.busy;
      form.removeAttribute('aria-busy');
      update();
      error.textContent = failure.message;
      error.hidden = false;
    }
  });
  return () => rows.some(row => row.input.checked !== row.saved);
}

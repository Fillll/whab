/* Persistent tags are independent of the category writer and its attribution. */
const visibilityKey = 'whab.transaction-tags.visible';
const initialized = new WeakSet();

function node(kind, className, value = '') {
  const element = document.createElement(kind);
  element.className = className;
  element.textContent = value;
  return element;
}

function pill(tag) {
  const label = node('span', 'tag-pill', tag.name);
  label.style.setProperty('--tag-color', tag.color);
  return label;
}

function searchOptions(dialog) {
  const search = dialog.querySelector('input[type="search"]');
  const list = dialog.querySelector('[data-tag-options]');
  const empty = node('p', 'tag-hint', 'No matching tags');
  list.after(empty);
  function filter() {
    const needle = search.value.trim().toLocaleLowerCase();
    let visible = 0;
    for (const option of list.children) {
      option.hidden = !option.dataset.name.toLocaleLowerCase().includes(needle);
      if (!option.hidden) visible++;
    }
    empty.hidden = visible !== 0;
  }
  search.addEventListener('input', filter);
  return () => {search.value = ''; filter();};
}

export function tagQuery(url, choices, untagged) {
  const params = url.searchParams;
  for (const key of ['tag', 'exclude_tag', 'untagged', 'tx_page']) params.delete(key);
  for (const [id, mode] of choices) if (mode) params.append(mode, id);
  if (untagged) params.set('untagged', '1');
  return url;
}

export function initTagFilters(root, context, navigate, fits) {
  for (const button of root.querySelectorAll('[data-tag-filter]')) {
    if (initialized.has(button)) continue;
    initialized.add(button);
    const dialog = button.nextElementSibling;
    const list = dialog.querySelector('[data-tag-options]');
    const untagged = dialog.querySelector('[data-untagged]');
    const error = dialog.querySelector('[data-tag-limit]');
    const reset = searchOptions(dialog);
    const choices = new Map();
    function choose(option, mode) {
      choices.set(option.dataset.id, mode);
      for (const action of option.querySelectorAll('button')) {
        action.setAttribute('aria-pressed', String(mode === action.dataset.mode));
      }
    }
    button.addEventListener('click', () => {
      if (error) error.hidden = true;
      choices.clear();
      list.replaceChildren();
      const params = new URL(location.href).searchParams;
      for (const tag of context.transactionTags || []) {
        const option = node('div', 'tag-choice');
        option.dataset.id = tag.id;
        option.dataset.name = tag.name;
        option.append(pill(tag));
        const controls = node('div', 'tag-modes');
        let selected = '';
        for (const [key, label] of [['tag', 'Include'], ['exclude_tag', 'Exclude']]) {
          const action = node('button', '', label);
          action.type = 'button';
          action.dataset.mode = key;
          action.setAttribute('aria-label', label + ' ' + tag.name);
          action.addEventListener('click', () => choose(option, choices.get(tag.id) === key ? '' : key));
          controls.append(action);
          if (params.getAll(key).some(value => value === tag.id || value.toLowerCase() === tag.name.toLowerCase())) selected = key;
        }
        option.append(controls);
        list.append(option);
        choose(option, selected);
      }
      untagged.checked = params.has('untagged');
      reset();
      dialog.showModal();
    });
    for (const action of dialog.querySelectorAll('[data-tag-set]')) {
      action.addEventListener('click', () => {
        for (const option of list.children) if (!option.hidden) choose(option, action.dataset.tagSet);
      });
    }
    dialog.querySelector('[data-tag-reset]').addEventListener('click', () => {
      reset();
      untagged.checked = false;
      for (const option of list.children) choose(option, '');
    });
    dialog.querySelector('[data-tag-close]').addEventListener('click', () => dialog.close());
    dialog.querySelector('[data-tag-apply]').addEventListener('click', async () => {
      const url = tagQuery(new URL(location.href), choices, untagged.checked);
      if (error && !fits(url)) {error.hidden = false; return;}
      dialog.close();
      if (!(await navigate(url))) location.assign(url);
    });
  }
}

// Measure intrinsic pill widths only after a column change. A long first name
// can truncate, but the count always has its own space.
export function visibleTags(width, widths) {
  let used = 0;
  for (let i = 0; i < widths.length; i++) {
    used += widths[i] + (i ? 4 : 0);
    if (used > width) {
      let count = i;
      used -= widths[i] + 4;
      while (count > 1 && used + 4 + 18 + String(widths.length - count).length * 7 > width) {
        used -= widths[--count] + 4;
      }
      return Math.max(1, count);
    }
  }
  return widths.length;
}

export function initTagEditor({root, columns, api, context, workspace, notify, flush, refresh}) {
  const dialog = root.querySelector('[data-tag-editor]');
  const list = dialog.querySelector('[data-tag-options]');
  const status = dialog.querySelector('[data-tag-status]');
  const form = dialog.querySelector('[data-tag-create]');
  const show = root.querySelector('[data-tag-column]');
  const reset = searchOptions(dialog);
  const controller = new AbortController();
  const resize = new ResizeObserver(entries => {
    // Measure natural sizes together, before flex shrinking and ellipsis.
    const cells = entries.filter(entry => entry.contentRect.width).map(({target, contentRect}) => {
      const items = [...target.querySelectorAll('.tag-pill')];
      target.setAttribute('data-measuring', '');
      for (const item of items) item.hidden = false;
      return {target, items, width: contentRect.width};
    });
    for (const cell of cells) {
      cell.count = visibleTags(cell.width, cell.items.map(item => item.getBoundingClientRect().width));
    }
    for (const {target, items, count} of cells) {
      target.removeAttribute('data-measuring');
      items.forEach((item, i) => {item.hidden = i >= count;});
      const more = target.querySelector('.tag-more');
      more.hidden = count === items.length;
      more.textContent = '+' + (items.length - count);
    }
  });
  function observe(row) {
    const cell = row.querySelector('.transaction-tags-cell');
    if (!cell) return;
    cell.hidden = !show.checked;
    const button = cell.querySelector('[data-edit-tags]');
    if (button?.querySelector('.tag-pill')) resize.observe(button);
  }
  function visibility() {
    for (const cell of root.querySelectorAll('.transaction-tags-cell')) cell.hidden = !show.checked;
    columns.restoreLayout();
  }
  show.checked = true;
  try {show.checked = localStorage.getItem(visibilityKey) !== 'false';} catch {}
  if (!show.checked) visibility();
  show.addEventListener('change', () => {
    visibility();
    try {localStorage.setItem(visibilityKey, String(show.checked));} catch {}
  });

  let ids, membership, changed = false, busy = false;
  const tags = [...(context.transactionTags || [])];
  function render(tag) {
    const option = node('div', 'tag-choice');
    option.dataset.name = tag.name;
    option.append(pill(tag));
    const count = membership.filter(keys => keys.has(tag.id)).length;
    const controls = node('div', 'tag-modes');
    function action(verb, label) {
      const button = node('button', '', label);
      button.type = 'button';
      button.disabled = tag.builtIn && !context.subscriptionTags;
      button.setAttribute('aria-label', label + ' ' + tag.name);
      button.addEventListener('click', () => write(() => update(tag, verb)));
      controls.append(button);
    }
    if (count && count !== ids.length) controls.append(node('span', 'tag-hint', count + '/' + ids.length));
    if (count !== ids.length) action('assign', count ? 'Add to all' : 'Add');
    if (count) action('remove', 'Remove');
    option.append(controls);
    return option;
  }
  async function write(operation) {
    if (busy) return;
    busy = true;
    dialog.setAttribute('aria-busy', 'true');
    status.textContent = 'Saving…';
    try {
      await operation();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      busy = false;
      dialog.removeAttribute('aria-busy');
    }
  }
  async function update(tag, action) {
    await api('/transaction-tags', {workspace, action, tags: [tag.id], transactionIds: ids});
    changed = true;
    for (const keys of membership) action === 'assign' ? keys.add(tag.id) : keys.delete(tag.id);
    const index = tags.indexOf(tag);
    const replacement = render(tag);
    list.children[index].replaceWith(replacement);
    replacement.querySelector('button').focus();
    status.textContent = action === 'assign' ? 'Tag added' : 'Tag removed';
  }
  form.addEventListener('submit', event => {
    event.preventDefault();
    write(async () => {
      const values = new FormData(form);
      const {tag} = await api('/transaction-tags', {workspace, action: 'create', name: values.get('name'), color: values.get('color')});
      changed = true;
      tags.push(tag);
      list.append(render(tag));
      reset();
      form.reset();
      await update(tag, 'assign');
    });
  });
  dialog.addEventListener('cancel', event => {if (busy) event.preventDefault();});
  for (const close of dialog.querySelectorAll('[data-tag-close]')) close.addEventListener('click', () => {if (!busy) dialog.close();});
  dialog.addEventListener('close', () => {if (changed) refresh();});
  root.addEventListener('click', async event => {
    const target = event.target.closest('[data-edit-tags], [data-tag-bulk]');
    if (!target) return;
    const rows = target.hasAttribute('data-tag-bulk')
      ? [...root.querySelectorAll('[data-select-transaction]:checked')].map(box => box.closest('tr'))
      : [target.closest('tr')];
    if (!rows.length || !await flush()) return notify('Save or cancel the current transaction edit first.');
    ids = rows.map(row => row.dataset.transactionId);
    membership = rows.map(row => new Set([...row.querySelectorAll('[data-tag-id]')].map(item => item.dataset.tagId)));
    changed = false;
    status.textContent = '';
    dialog.querySelector('[data-tag-scope]').textContent = ids.length + (ids.length === 1 ? ' transaction' : ' transactions') + ' · Changes save immediately';
    dialog.querySelector('[data-subscription-help]').textContent = context.subscriptionTags
      ? 'Subscription uses your manual decision. Manage billing frequency in Insights.'
      : 'Enable Subscriptions to label payments. AI is optional.';
    list.replaceChildren(...tags.map(render));
    reset();
    dialog.showModal();
  }, {signal: controller.signal});
  return {observe, dispose() {resize.disconnect(); controller.abort();}};
}

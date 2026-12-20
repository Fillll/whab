/* Choices live for one dialog only. Search never changes the saved selection. */
export function categoryOptions(root) {
  const source = root.querySelector('[data-transaction-categories]').content;
  return [{items: [{id: '', name: 'Uncategorized'}]}, ...[...source.querySelectorAll('optgroup')].map(group => ({
    id: group.dataset.filterGroup, name: group.label,
    items: [...group.children].map(item => ({id: item.value, name: item.dataset.filterName})),
  })).filter(group => group.items.length)];
}

export function payeeOptions(names, params) {
  // Keep selected values removable after narrowing the date or account scope.
  const values = new Set([...names, ...params.getAll('tx_payee'), ...params.getAll('tx_except_payee')]);
  return [{items: [...values].map(id => ({id, name: id || 'No payee'}))}];
}

export function selection(groups, category, params) {
  const items = groups.flatMap(group => group.items);
  const selected = new Set();
  const none = category ? 'tx_no_categories' : 'tx_no_payees';
  const values = new Set(params.getAll(category ? 'tx_category' : 'tx_payee'));
  const groupIds = new Set(category ? params.getAll('tx_group') : []);
  const uncategorized = category && params.has('tx_uncategorized');
  const excluded = new Set(category ? [] : params.getAll('tx_except_payee'));
  let unrestricted = !values.size && !groupIds.size && !uncategorized && !params.has(none) && !excluded.size;
  // Select all minus a few names stays compact even for very large registers.
  // Explicit matches keep their exact inclusion list as the date range changes.
  let except = !category && (unrestricted || excluded.size > 0);
  for (const group of groups) {
    for (const {id} of group.items) {
      if (except ? !excluded.has(id) : unrestricted || values.has(id) || groupIds.has(group.id) || (!id && uncategorized)) {
        selected.add(id);
      }
    }
  }
  return {
    selected, total: items.length,
    change(matches, mode) {
      if (mode === 'only') selected.clear();
      for (const item of matches) mode === 'remove' ? selected.delete(item.id) : selected.add(item.id);
      unrestricted = mode === 'all';
      if (!category && (unrestricted || mode === 'only' || !selected.size)) except = unrestricted;
    },
    write(query) {
      if (unrestricted) return;
      if (!selected.size && !except) query.set(none, '1');
      if (!category) {
        for (const {id} of items) {
          if (selected.has(id) !== except) query.append(except ? 'tx_except_payee' : 'tx_payee', id);
        }
        return;
      }
      for (const group of groups) {
        if (group.id && group.items.every(item => selected.has(item.id))) query.append('tx_group', group.id);
        else for (const {id} of group.items) {
          if (!selected.has(id)) continue;
          if (id) query.append('tx_category', id);
          else query.set('tx_uncategorized', '1');
        }
      }
    },
  };
}

export function choiceList(dialog, groups, category, params) {
  const list = dialog.querySelector('[data-choice-list]');
  const search = dialog.querySelector('[data-choice-search]');
  const count = dialog.querySelector('[data-choice-count]');
  const all = dialog.querySelector('[data-choices-all]');
  const none = dialog.querySelector('[data-choices-none]');
  const only = dialog.querySelector('[data-choices-only]');
  const more = dialog.querySelector('[data-more-options]');
  const {selected, total, change, write} = selection(groups, category, params);
  function sync() {
    for (const box of list.querySelectorAll('[data-option]')) box.checked = selected.has(box.value);
    for (const box of list.querySelectorAll('[data-group]')) {
      const children = groups[box.value].items;
      const n = children.filter(item => selected.has(item.id)).length;
      box.checked = n === children.length;
      box.indeterminate = n > 0 && !box.checked;
    }
    count.textContent = selected.size + ' of ' + total + ' selected';
  }
  function update(targets, mode) {
    change(targets, mode);
    sync();
  }
  function option(text, value, parent, isGroup = false) {
    const label = document.createElement('label');
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.value = value;
    label.className = 'tag-check' + (isGroup ? ' filter-group' : parent ? ' filter-child' : '');
    if (parent) input.setAttribute('aria-label', parent + ' / ' + text);
    if (isGroup) input.setAttribute('aria-label', 'Whole group ' + text);
    input.setAttribute(isGroup ? 'data-group' : 'data-option', '');
    input.onchange = () => update(isGroup ? groups[value].items : [{id: value}], input.checked ? 'add' : 'remove');
    label.append(input, text);
    list.append(label);
  }
  function render() {
    const query = search.value.trim().toLowerCase();
    const matches = [];
    list.replaceChildren();
    groups.forEach((group, index) => {
      const found = group.items.filter(item => !query || [group.name, item.name].some(
        name => name?.toLowerCase().includes(query)));
      if (!found.length) return;
      if (group.name) option(group.name, index, null, true);
      for (const item of found) {
        if (category || matches.length < 120) option(item.name, item.id, group.name);
        matches.push(item);
      }
    });
    list.scrollTop = 0;
    dialog.querySelector('[data-choice-empty]').hidden = Boolean(matches.length);
    all.textContent = query ? 'Add matches' : 'Select all';
    none.textContent = query ? 'Remove matches' : 'Select none';
    only.hidden = !query;
    for (const button of [all, none, only]) button.disabled = !matches.length;
    all.onclick = () => update(matches, query ? 'add' : 'all');
    none.onclick = () => update(matches, 'remove');
    only.onclick = () => update(matches, 'only');
    more.disabled = false;
    more.hidden = category || matches.length <= list.childElementCount;
    more.onclick = () => {
      const start = list.childElementCount;
      for (const item of matches.slice(start, start + 120)) option(item.name, item.id);
      more.hidden = matches.length <= list.childElementCount;
      sync();
      list.children[start].firstElementChild.focus();
    };
    sync();
  }
  search.oninput = render;
  render();
  return write;
}

/* Column menus share the toolbar's state and navigation/save guards. */
import {getContext, pageUrl, registerQueryFits} from './client.js';
import {parseRegisterAmount} from './transaction-grid.js';
import {categoryOptions, choiceList, payeeOptions} from './transaction-choices.js';

const fields = {
  category: ['tx_group', 'tx_category', 'tx_uncategorized', 'tx_no_categories'],
  merchant: ['tx_payee', 'tx_except_payee', 'tx_no_payees'],
  amount: ['tx_min', 'tx_max'], note: ['tx_memo'], reviewed: ['review'], receipt: ['tx_receipt'],
};
const titles = {category: 'category', merchant: 'payee', amount: 'amount', note: 'memo',
  reviewed: 'review status', receipt: 'receipt', currency: 'currency'};
const shortcuts = {account: '#account-filter-toggle', date: '#transaction-period-toggle', tags: '[data-tag-filter]'};

export function initColumnFilters(root, {current, apply}) {
  const dialog = root.querySelector('[data-register-filters]');
  const form = dialog.querySelector('form');
  const error = dialog.querySelector('[data-filter-error]');
  const search = dialog.querySelector('[data-choice-search]');
  const submit = dialog.querySelector('[data-filter-apply]');
  const clear = dialog.querySelector('[data-filter-clear]');
  let trigger, field, writeChoices, request;
  const listeners = new AbortController();
  const listen = (element, event, handler) => element?.addEventListener(event, handler, {signal: listeners.signal});
  function fail(message) {
    error.textContent = message;
    error.hidden = false;
  }
  function resetChoices() {
    request?.abort();
    writeChoices = null;
    search.oninput = null;
    for (const action of dialog.querySelectorAll('.tag-tools button, [data-more-options]')) {
      action.onclick = null;
      action.disabled = true;
    }
    dialog.querySelector('[data-choice-list]').replaceChildren();
    dialog.querySelector('[data-choices-only]').hidden = true;
    dialog.querySelector('[data-more-options]').hidden = true;
    dialog.querySelector('[data-choice-empty]').hidden = true;
    dialog.querySelector('[data-choice-count]').textContent = '';
  }
  async function open(button) {
    field = button.dataset.columnFilter;
    trigger = button;
    if (shortcuts[field]) {
      const shortcut = root.querySelector(shortcuts[field]);
      if (field === 'tags') button.focus();
      else shortcut.focus();
      shortcut.click();
      if (field === 'date') root.querySelector('[data-period-choice]')?.focus();
      return;
    }
    const url = current(), params = url.searchParams;
    const choices = ['merchant', 'category'].includes(field);
    const panel = choices ? 'choices' : field;
    form.reset();
    resetChoices();
    for (const el of dialog.querySelectorAll('[data-filter-panel]')) el.hidden = el.dataset.filterPanel !== panel;
    error.textContent = '';
    error.hidden = true;
    submit.disabled = field === 'merchant';
    clear.hidden = field === 'currency';
    dialog.querySelector('h2').textContent = 'Filter by ' + titles[field];
    search.placeholder = field === 'category' ? 'Search groups and categories' : 'Search payees';
    search.setAttribute('aria-label', search.placeholder);
    form.elements.scope.value = getContext().currency;
    for (const key of fields[field] || []) {
      const control = form.elements.namedItem(key);
      if (control) control.value = params.get(key) ?? (['review', 'tx_receipt'].includes(key) ? 'all' : '');
    }
    dialog.showModal();
    const visible = dialog.querySelector('[data-filter-panel]:not([hidden])');
    const inputs = visible.querySelectorAll('input:not([type=radio]),input:checked,select,.amount-privacy-reveal');
    [...inputs].find(input => input.getClientRects().length)?.focus();
    if (!choices) return;
    if (field === 'category') {
      writeChoices = choiceList(dialog, categoryOptions(root), true, params);
      return;
    }
    const count = dialog.querySelector('[data-choice-count]');
    count.textContent = 'Loading payees…';
    request = new AbortController();
    const {signal} = request;
    try {
      const response = await fetch(url, {headers: {'X-WHAB-Transactions-Fragment': 'payees'}, signal, cache: 'no-store'});
      if (!response.ok) throw new Error();
      const {payees} = await response.json();
      if (signal.aborted || !dialog.open) return;
      writeChoices = choiceList(dialog, payeeOptions(payees, params), false, params);
      submit.disabled = false;
    } catch {
      if (!signal.aborted) {
        count.textContent = '';
        fail('Could not load payees. Close this filter and try again.');
      }
    }
  }
  function finish(reset) {
    let url = current();
    const params = url.searchParams;
    params.delete('tx_page');
    for (const key of fields[field] || []) params.delete(key);
    if (field === 'currency') {
      if (form.elements.scope.value !== getContext().currency) url = pageUrl({currency: form.elements.scope.value});
    } else if (!reset) {
      if (['category', 'merchant'].includes(field)) {
        if (!writeChoices) return;
        writeChoices(params);
      } else for (const key of fields[field]) {
        const value = form.elements.namedItem(key).value.trim();
        if (value && (!['review', 'tx_receipt'].includes(key) || value !== 'all')) params.set(key, value);
      }
      if (field === 'amount') {
        const digits = Number(form.elements.tx_min.dataset.minorUnits);
        const signed = key => params.has(key) ? -parseRegisterAmount(params.get(key), digits, true) : null;
        try {
          const lower = signed('tx_min'), upper = signed('tx_max');
          if (lower !== null && upper !== null && lower > upper) return fail('Minimum must not exceed maximum.');
        } catch (failure) {return fail(failure.message);}
      }
    }
    if (!registerQueryFits(url)) return fail('Too many filter values. Choose fewer items or whole groups.');
    dialog.close();
    apply(url, '[data-column-filter="' + field + '"]');
  }
  for (const button of root.querySelectorAll('[data-column-filter]')) listen(button, 'click', () => open(button));
  listen(dialog.querySelector('[data-filter-close]'), 'click', () => dialog.close());
  listen(dialog, 'close', () => {
    if (!dialog.open) {resetChoices(); trigger?.focus();}
  });
  listen(clear, 'click', () => finish(true));
  listen(form, 'input', () => { if (!submit.disabled) error.hidden = true; });
  listen(form, 'submit', event => {event.preventDefault(); if (!submit.disabled) finish(false);});
  listen(root.querySelector('[data-clear-register-filters]'), 'click', () => {
    const url = pageUrl({accounts: [], period: 'all', month: 'current-month', review: 'all', q: ''});
    for (const key of [...Object.values(fields).flat(), 'tag', 'exclude_tag', 'untagged']) url.searchParams.delete(key);
    apply(url, 'heading');
  });
  return {fits: registerQueryFits, dispose() {request?.abort(); listeners.abort();}};
}

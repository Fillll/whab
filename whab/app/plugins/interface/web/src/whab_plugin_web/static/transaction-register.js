/* Small register controls. Financial validation and persistence stay on the server. */
import {api, apiUrl, getContext, notify, pagePath, pageUrl, parsePageRoute, updateContext} from './client.js';
import {initAccountPicker} from './account-picker.js';
import {initPeriodPicker} from './period-picker.js';
import {initTransactionGrid, parseRegisterAmount} from './transaction-grid.js';
import {initTransactionMemos} from './transaction-memos.js';
import {initTransactionStream} from './transaction-stream.js';
import {initTagEditor} from './transaction-tags.js';
import {initColumnFilters} from './transaction-filters.js';
import {initTransactionColumns} from './transaction-columns.js';
import {bindLogos} from './logo-images.js';
import {initTransferMatches} from './transfer-matches.js';
import {createCategoryBatch} from './transaction-category-batch.js';

// Reuse the account picker's local branding, including fallbacks, after an edit.
export function updateTransactionAccountMark(root, row, accountId) {
  const current = row.querySelector('[data-transaction-account-mark]');
  if (!current) return;
  const option = [...root.querySelectorAll('[data-account-option]')].find(value => value.dataset.value === accountId);
  const source = option?.querySelector('.sidebar-bank-mark');
  if (!source) {current.hidden = true; return;}
  const mark = source.cloneNode(true);
  mark.classList.remove('account-picker-mark');
  mark.classList.add('transaction-account-mark');
  mark.setAttribute('data-transaction-account-mark', '');
  current.replaceWith(mark);
  row.querySelector('.account-cell').title = option.querySelector('[data-account-picker-label]').textContent;
  bindLogos(row);
}

const FILE_PENDING = Symbol('committed transaction edit');

export function createTransactionWriter(save, {saved = () => {}, state = () => {}, settled = () => {}} = {}) {
  let pending = {};
  let submitted = null;
  let running = null;
  let failure = null;
  function flush() {
    if (running) return running;
    if (!Object.keys(pending).length) return Promise.resolve(!failure);
    running = (async () => {
      state('saving');
      let filePending = false;
      while (Object.keys(pending).length) {
        const patch = pending;
        pending = {};
        let result;
        try {
          submitted = patch;
          result = await save(patch);
        } catch (error) {
          pending = {...patch, ...pending};
          failure = error;
          state('error', error);
          return false;
        } finally {
          submitted = null;
        }
        failure = null;
        if (result === FILE_PENDING) {
          // A second flush may already have diffed against the old baseline.
          // Retire only the values confirmed in this PATCH, keeping later edits.
          for (const [key, value] of Object.entries(patch)) {
            if (pending[key] === value) delete pending[key];
          }
          filePending = true;
        }
        saved(patch, {filePending: result === FILE_PENDING, queued: pending});
      }
      state(filePending ? 'file-pending' : 'saved');
      return true;
    })().finally(() => { running = null; settled(); });
    return running;
  }
  return {
    // A → B → A while B is in flight is a new edit, even before B is acknowledged.
    differs(key, value, baseline) {
      const latest = Object.hasOwn(pending, key) ? pending[key] : submitted?.[key] ?? baseline;
      return value !== latest;
    },
    push(patch) { pending = {...pending, ...patch}; return flush(); },
    flush,
    discard() {if (running) return false; pending = {}; failure = null; return true;},
    get saving() {return Boolean(running);},
    get dirty() { return Boolean(running || Object.keys(pending).length); },
  };
}

/* A failed batch keeps its identity until each affected writer confirms its result. */
export function createReviewBatcher({workspace, saveBatch, saveOne}) {
  const collecting = new Map();
  const records = new Map();

  function collect(transactionId, reviewed) {
    let ticket = collecting.get(reviewed);
    if (!ticket || ticket.ids.length === 100) {
      let ready;
      ticket = {ids: [], reviewed, requestId: crypto.randomUUID(),
        ready: new Promise(resolve => {ready = resolve;}), running: null, confirmed: false};
      collecting.set(reviewed, ticket);
      const queued = ticket;
      queueMicrotask(() => {
        if (collecting.get(reviewed) === queued) collecting.delete(reviewed);
        queued.body = Object.freeze({workspace, transactionIds: Object.freeze([...queued.ids]),
          reviewed, requestId: queued.requestId});
        ready();
      });
    }
    ticket.ids.push(transactionId);
    records.set(transactionId, ticket);
    return ticket;
  }

  async function confirm(ticket) {
    await ticket.ready;
    if (ticket.confirmed) return;
    if (!ticket.running) {
      ticket.running = Promise.resolve().then(() => saveBatch(ticket.body)).then(result => {
        if (result?.ok !== true) throw new Error('Review changes could not be confirmed. Retry to finish.');
        ticket.confirmed = true;
      }).finally(() => {ticket.running = null;});
    }
    return ticket.running;
  }

  const save = async (transactionId, patch, batch = false) => {
    let ticket = records.get(transactionId);
    if (!ticket && batch && Object.keys(patch).length === 1 && typeof patch.reviewed === 'boolean') {
      ticket = collect(transactionId, patch.reviewed);
    }
    if (!ticket) return saveOne(transactionId, patch);
    await confirm(ticket);
    const remaining = {...patch};
    if (remaining.reviewed === ticket.reviewed) delete remaining.reviewed;
    const result = Object.keys(remaining).length ? await saveOne(transactionId, remaining) : undefined;
    if (records.get(transactionId) === ticket) records.delete(transactionId);
    return result;
  };
  Object.defineProperty(save, 'unconfirmed', {get: () => [...records.values()].some(ticket => !ticket.confirmed)});
  return save;
}

export function hydrateTransactionCategories(select, template) {
  if (!select?.hasAttribute('data-category-options-lazy') || !template?.content) return;
  const value = select.value;
  const placeholder = select.options[0].cloneNode(true);
  const current = [...select.options].find(option => option.value === value);
  const options = template.content.cloneNode(true);
  const paired = select.closest('.transaction-row')?.dataset.transferPairValid === 'true';
  for (const option of options.querySelectorAll('option')) {
    const transfer = option.dataset.categoryKind === 'transfer';
    if (paired ? !transfer : transfer) option.remove();
  }
  // Keep an old invalid/unknown saved classification visible for inspection,
  // without offering it as a new classification for another transaction.
  if (value && current && ![...options.querySelectorAll('option')].some(option => option.value === value)) {
    const saved = current.cloneNode(true);
    saved.disabled = true;
    options.append(saved);
  }
  for (const group of options.querySelectorAll('optgroup')) if (!group.children.length) group.remove();
  select.replaceChildren(placeholder, options);
  select.value = value;
  select.removeAttribute('data-category-options-lazy');
}

function categoryAllowsReview(row, categoryId, kind, transfer = row.dataset.transfer === 'true') {
  if (row.dataset.transferPairValid === 'true' && (!categoryId || kind === 'transfer')) return true;
  return Boolean(categoryId && kind !== 'transfer' && (!transfer || kind === 'opening_balance'));
}

export function transactionControlUrl(base, link) {
  const url = new URL(base);
  if (link.hasAttribute('data-transaction-sort')) {
    const field = link.dataset.transactionSort;
    const ordering = url.searchParams.getAll('sort');
    const active = ordering.find(value => value.startsWith(`${field}:`));
    const next = !active ? `${field}:asc` : active.endsWith(':asc') ? `${field}:desc` : null;
    const updated = active ? ordering.map(value => value === active ? next : value) : [...ordering, next];
    url.searchParams.delete('sort');
    for (const value of updated) if (value) url.searchParams.append('sort', value);
  } else {
    const target = new URL(link.href);
    const current = parsePageRoute(url), destination = parsePageRoute(target);
    url.pathname = pagePath(`/budgets/${current.budget}`, current.page, destination.month, current.currency, current.accountSlug);
    for (const key of ['period', 'all_dates', 'start_date', 'end_date']) {
      url.searchParams.delete(key);
      for (const value of target.searchParams.getAll(key)) url.searchParams.append(key, value);
    }
  }
  url.searchParams.delete('tx_page');
  return url;
}

export function initTransactionRegister({navigate = async () => false, pendingDestination = () => null, cancelNavigation = () => {}, onMutation = () => {}} = {}) {
  const root = document.querySelector('[data-transaction-register]');
  if (!root) return {flush: async () => true, dispose() {}};
  const rows = [...root.querySelectorAll('.transaction-row')];
  let stream = null;
  const workspace = root.dataset.workspace;
  const grid = initTransactionGrid(root.querySelector('.transactions-table'));
  const columns = initTransactionColumns(root.querySelector('.transactions-table'));
  const transfers = initTransferMatches({root, api, context: () => ({...getContext(), workspace}),
    before: async () => {
      const ready = await flush();
      if (!ready) notify('Save or cancel the current transaction edit before opening Transfers.');
      else if (!disposed && (searchTimer || filterNavigationPending || pendingDestination() || search.value !== displayedSearch)) editStarted();
      return ready;
    },
    selectedRows: () => rows.filter(row => row.querySelector('[data-select-transaction]').checked).map(row => {
      const category = row.querySelector('[data-transaction-field="categoryId"]');
      return {id: row.dataset.transactionId, accountId: row.dataset.account, date: row.dataset.transactionDate,
        currency: row.dataset.privateCurrency, amount: Number(row.dataset.amount), pending: row.dataset.pending === 'true',
        matched: Boolean(row.querySelector('[data-transfer-unmatch]')),
        categoryId: row.dataset.suggestionId ? null : category.value,
        categoryKind: category.selectedOptions?.[0]?.dataset.categoryKind};
    }),
    saved: async () => {onMutation(); notify('Transfer change saved. Both transactions still need review.'); await go(new URL(location.href), '[data-transfer-find]', true);},
  });
  const createForm = root.querySelector('[data-transaction-create]');
  const draft = root.querySelector('[data-new-transaction]');
  let creating = false, createRequestId = null;
  const search = root.querySelector('#transaction-search');
  const searchPicker = root.querySelector('[data-transaction-search-picker]');
  const clearSearch = searchPicker?.querySelector('[data-transaction-search-clear]');
  const account = root.querySelector('#account-filter');
  const reviewFilter = root.querySelector('#review-filter');
  const count = root.querySelector('#transaction-count');
  const selectAll = root.querySelector('[data-select-all]');
  const selectionBar = root.querySelector('[data-transaction-selection-bar]');
  const feedback = root.querySelector('[data-transaction-feedback]');
  const failures = new Map();
  const fileWarning = root.querySelector('[data-transaction-file-pending]');
  const discard = root.querySelector('[data-transaction-discard]');
  const live = root.querySelector('[data-transaction-save-status]');
  const paged = root.dataset.transactionPaged === 'true';
  const displayedSearch = search.value;
  const displayedReview = reviewFilter.dataset.reviewState || 'all';
  const accountPopup = root.querySelector('[data-account-picker-popup]');
  const periodPopup = root.querySelector('[data-period-popup]');
  let searchTimer = null;
  let refreshTimer = null;
  let refreshNeeded = false;
  let refreshRetries = 0;
  if (paged) updateContext({transactionSearch: search.value, transactionPage: Number(root.dataset.transactionPage), transactionRequestedPage: root.dataset.transactionRequestedPage});
  const editors = new Map();
  const timers = new Map();
  const memos = initTransactionMemos(root, grid, (row, changed) => {
    if (disposed) return;
    if (changed && timers.has(row)) void row.saveMemo();
    if (refreshNeeded) refreshAfterMutation();
    stream?.check();
  });
  const listeners = [];
  let disposed = false;
  let pendingFilters = {};
  let pendingRegisterUrl = null;
  let filterNavigationPending = false, filterNavigationRevision = 0;
  let bulkBusy = false;
  let bulkPromise = null;
  let categoriesLocked = false, retainedEdits = false, streamPaused = false;
  let selectionAnchor = null;
  const categoryLocks = new Map();
  const nativeBulk = getContext().bulkReview === true;
  const saveOne = async (transactionId, patch) => {
    try {
      await api(`/transactions/${encodeURIComponent(transactionId)}`, {workspace, ...patch}, 'PATCH');
    } catch (failure) {
      if (failure?.code === 'transaction_committed_save_pending') return FILE_PENDING;
      throw failure;
    }
  };
  const saveReview = nativeBulk ? createReviewBatcher({workspace, saveOne,
    saveBatch: body => api('/transactions/review', body, 'PUT')}) : null;
  let receiptBusy = false;
  let receiptPromise = null;
  let receiptRow = null;
  let receiptObjectUrl = null;
  let receiptRequest = 0;
  const receiptIds = new Set();
  const categoryBatch = createCategoryBatch({workspace, api, before: () => flushRows(), error,
    restore: targets => targets.forEach(row => row.restoreCategory()),
    state(locked) {
      categoriesLocked = locked;
      for (const row of rows) {
        const control = row.querySelector('[data-transaction-field="categoryId"]');
        if (locked) {if (!categoryLocks.has(control)) categoryLocks.set(control, control.disabled); control.disabled = true;}
        else if (categoryLocks.has(control)) {control.disabled = categoryLocks.get(control); categoryLocks.delete(control);}
        row.querySelector('[data-select-transaction]').disabled = locked;
      }
      selectionBar.querySelector('[data-clear-selection]').disabled = locked;
      selection();
      syncDiscard();
      if (!locked) stream?.check();
    },
    saved(targets, changes, choice) {
      for (let i = 0; i < targets.length; i += 1) {
        targets[i].applyCategory(changes[i].after, choice);
        targets[i].classList.remove('has-error'); targets[i].classList.add('is-saved');
      }
      feedback.hidden = true;
      live.textContent = `Category saved for ${targets.length} selected transactions in one atomic change. Rows stay until refresh.`;
      retainedEdits = true; onMutation(); stream?.mutation(needsRescan({categoryId:true})); refreshAfterMutation();
    },
  });
  function needsRescan(patch) {
    const params = new URL(location.href).searchParams;
    const sorted = params.getAll('sort').map(value => value.split(':')[0]);
    const fields = {categoryId:'category', accountId:'account'};
    return 'date' in patch || 'accountId' in patch ||
      Boolean(displayedSearch && ('merchant' in patch || 'note' in patch)) ||
      'merchant' in patch && (params.has('tx_payee') || params.has('tx_except_payee')) || 'note' in patch && params.has('tx_memo') ||
      'amount' in patch && (params.has('tx_min') || params.has('tx_max')) ||
      'categoryId' in patch && ['tx_category', 'tx_group', 'tx_uncategorized'].some(key => params.has(key)) ||
      displayedReview !== 'all' && 'reviewed' in patch ||
      Object.keys(patch).some(key => sorted.includes(fields[key] || key));
  }
  function listen(target, event, callback) {
    target.addEventListener(event, callback);
    listeners.push(() => target.removeEventListener(event, callback));
  }
  function canDiscard() {
    return !disposed && !creating && !receiptBusy && !bulkBusy && !categoryBatch.dirty && !transfers.dirty &&
      !saveReview?.unconfirmed && [...editors.values()].every(writer => !writer.saving);
  }
  function syncDiscard() {discard.disabled = !canDiscard();}
  function error(message, owner) {
    if (feedback.hidden) failures.clear();
    failures.delete(owner);
    failures.set(owner, message);
    feedback.querySelector('[data-transaction-feedback-text]').textContent = message;
    feedback.hidden = false;
    syncDiscard();
  }
  function clearError(owner) {
    if (!failures.delete(owner)) return;
    if (!failures.size) feedback.hidden = true;
    else feedback.querySelector('[data-transaction-feedback-text]').textContent = [...failures.values()].at(-1);
  }
  function selection() {
    const visible = rows.filter(row => !row.hidden);
    const selected = rows.filter(row => row.querySelector('[data-select-transaction]').checked);
    selectAll.disabled = categoriesLocked || !visible.length;
    selectAll.checked = Boolean(visible.length) && visible.every(row => row.querySelector('[data-select-transaction]').checked);
    selectAll.indeterminate = !selectAll.checked && selected.some(row => !row.hidden);
    selectionBar.hidden = !selected.length;
    selectionBar.querySelector('[data-transaction-selection-count]').textContent = `${selected.length} selected`;
    const match = root.querySelector('[data-transfer-selected]');
    if (match) {
      match.hidden = !selected.length || selected.length > 2;
      match.disabled = bulkBusy || categoriesLocked;
      match.textContent = selected.length === 1 ? 'Find transfer match' : 'Match transfer';
    }
    for (const row of rows) row.classList.toggle('is-selected', row.querySelector('[data-select-transaction]').checked);
    for (const button of selectionBar.querySelectorAll('[data-bulk-reviewed]')) {
      button.disabled = bulkBusy || categoriesLocked || !selected.length ||
        button.dataset.bulkReviewed === 'true' && selected.some(row => row.dataset.reviewClassified === 'false' && !row.dataset.suggestionId);
    }
    return selected;
  }
  function filter() {
    selectionAnchor = null;
    let visible = 0;
    for (const row of rows) {
      row.hidden = !row.dataset.payee.includes(search.value.toLowerCase()) ||
        (reviewFilter.dataset.reviewState === 'needs-review' && row.dataset.reviewed === 'true') ||
        (reviewFilter.dataset.reviewState === 'reviewed' && row.dataset.reviewed !== 'true');
      if (row.hidden) row.querySelector('[data-select-transaction]').checked = false;
      else visible += 1;
    }
    count.textContent = `${visible} ${visible === 1 ? 'transaction' : 'transactions'}`;
    selection();
  }
  async function go(url, focus = 'heading', refresh = false, summary = false) {
    if (typeof url === 'string' || url instanceof URL) pendingRegisterUrl = url;
    stream?.cancel();
    const revision = ++filterNavigationRevision;
    filterNavigationPending = true;
    try {
      if (!(await flush())) { if (revision === filterNavigationRevision) notify('Save the transaction edit before continuing.'); return; }
      if (revision !== filterNavigationRevision) return;
      const handled = await navigate(url, {focus, ...(refresh ? {refresh: true, history: 'replace'} : {}), ...(summary ? {summary: true} : {})});
      if (!handled && !summary) location.assign(url);
      if (refresh && handled && revision === filterNavigationRevision) refreshNeeded = false;
    } finally {
      if (revision === filterNavigationRevision) {
        filterNavigationPending = false;
        pendingRegisterUrl = null;
        if (refresh && refreshNeeded && refreshRetries < 1) {
          refreshRetries += 1;
          refreshAfterMutation(true);
        }
      }
    }
  }
  function applyFilters(changes, focus) {
    pendingFilters = {...pendingFilters, ...(paged ? {q: search.value} : {}), ...changes, review: reviewFilter.dataset.reviewState || 'all'};
    const url = pageUrl(pendingFilters);
    if (filters && !filters.fits(url)) {
      editStarted();
      notify('Too many transaction filters. Choose fewer items or whole groups.');
      return;
    }
    void go(url, focus);
  }
  function refreshAfterMutation(retry = false) {
    refreshNeeded = true;
    // A canceled request gets one idle retry; later interaction or mutation can retry again.
    if (!retry) refreshRetries = 0;
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(() => {
      if (!disposed && !filterNavigationPending && !pendingDestination() && !timers.size && !searchTimer &&
          search.value === displayedSearch && !searchPicker?.open && accountPopup?.hidden !== false && periodPopup?.hidden !== false &&
          document.activeElement?.matches?.('[data-transaction-field="note"]') !== true &&
          !document.activeElement?.closest?.('td.grid-current, [data-audit-open]') && (!draft || draft.hidden) &&
          !memos?.open && !transfers.open && !receiptDialog.open && !receiptBusy && !bulkBusy &&
          ![...editors.values()].some(writer => writer.dirty)) {
        void go(new URL(location.href), false, true, true);
      }
    }, 0);
  }
  function editStarted() {
    stream?.cancel();
    const interruptedFilters = filterNavigationPending || pendingDestination() || Object.keys(pendingFilters).length;
    clearTimeout(refreshTimer);
    clearTimeout(searchTimer);
    searchTimer = null;
    if (paged) {
      search.value = displayedSearch;
      if (clearSearch) clearSearch.disabled = !displayedSearch;
      if (reviewFilter.dataset.reviewState !== displayedReview) setReviewState(displayedReview);
      pendingFilters = {};
      if (interruptedFilters) accountPicker.restore?.();
    }
    filterNavigationRevision += 1;
    filterNavigationPending = false;
    pendingRegisterUrl = null;
    cancelNavigation();
  }
  function setReviewState(next) {
    reviewFilter.dataset.reviewState = next;
    const labels = {all: 'All', 'needs-review': 'Needs review', reviewed: 'Reviewed'};
    const nextLabels = {all: 'Needs review', 'needs-review': 'Reviewed', reviewed: 'All'};
    reviewFilter.querySelector('[data-review-label]').textContent = labels[next];
    reviewFilter.setAttribute('aria-label', `Review status: ${labels[next]}. Click for ${nextLabels[next]}.`);
    updateContext({reviewFilter: next});
  }
  listen(document, 'click', () => { if (refreshNeeded) refreshAfterMutation(); stream?.check(); });
  const accountPicker = initAccountPicker(root, accounts => {
    applyFilters({accounts}, '#account-filter-toggle');
  });
  const periodPicker = initPeriodPicker(root, changes => applyFilters(changes, '#transaction-period-toggle'));
  const filters = root.querySelector('[data-register-filters]') && initColumnFilters(root, {
    current() {
      const url = new URL(pendingRegisterUrl || pendingDestination() || location.href, location.href);
      if (search.value) url.searchParams.set('q', search.value);
      else url.searchParams.delete('q');
      return url;
    },
    apply(url, focus) {
      clearTimeout(searchTimer);
      searchTimer = null;
      void go(url, focus);
    },
  });
  for (const link of root.querySelectorAll('[data-transaction-sort], [data-transaction-month]')) listen(link, 'click', event => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    clearTimeout(searchTimer);
    searchTimer = null;
    const url = transactionControlUrl(pendingRegisterUrl || pendingDestination() || location.href, link);
    if (search.value) url.searchParams.set('q', search.value);
    else url.searchParams.delete('q');
    void go(url, link.hasAttribute('data-transaction-sort') ? `[data-transaction-sort="${link.dataset.transactionSort}"]` : 'heading');
  });
  const categoryOptions = root.querySelector('template[data-transaction-categories]');
  const accountOptions = root.querySelector('template[data-transaction-accounts]');
  const hydrateCategory = event => {
    if (event.target.matches('select[data-account-options-lazy]') && accountOptions?.content) {
      const value = event.target.value; event.target.replaceChildren(accountOptions.content.cloneNode(true));
      event.target.value = value; event.target.removeAttribute('data-account-options-lazy');
      for (const option of event.target.options) option.disabled = option.hasAttribute('data-account-closed') && option.value !== value;
    }
    if (event.target.matches('select[data-category-options-lazy]')) {
      hydrateTransactionCategories(event.target, categoryOptions);
    }
  };
  // Populate before the native picker opens, including touch and keyboard focus.
  listen(root, 'pointerdown', hydrateCategory);
  listen(root, 'focusin', hydrateCategory);
  if (paged) {
    const searchForm = root.querySelector('[data-transaction-search-form]');
    const searchNow = () => {
      clearTimeout(searchTimer);
      searchTimer = null;
      applyFilters({q: search.value}, '#transaction-search');
    };
    listen(search, 'input', event => {
      if (clearSearch) clearSearch.disabled = !search.value;
      clearTimeout(searchTimer);
      filterNavigationRevision += 1;
      filterNavigationPending = false;
      cancelNavigation();
      if (!event.isComposing) searchTimer = setTimeout(searchNow, 300);
    });
    listen(search, 'compositionend', searchNow);
    listen(searchForm, 'submit', event => { event.preventDefault(); searchNow(); });
    if (searchPicker) {
      const trigger = searchPicker.querySelector('summary');
      clearSearch.hidden = false;
      clearSearch.disabled = !search.value;
      listen(clearSearch, 'click', () => {
        search.value = '';
        search.focus({preventScroll: true});
        clearSearch.disabled = true;
        searchNow();
      });
      listen(searchPicker, 'toggle', () => {
        if (searchPicker.open) search.focus({preventScroll: true});
        else {
          if (refreshNeeded) refreshAfterMutation();
          stream?.check();
        }
      });
      listen(searchPicker, 'keydown', event => {
        if (event.key !== 'Escape' || event.isComposing || !searchPicker.open) return;
        event.preventDefault();
        searchPicker.open = false;
        trigger.focus({preventScroll: true});
      });
      listen(searchPicker, 'focusout', event => { if (!searchPicker.contains(event.relatedTarget)) searchPicker.open = false; });
      listen(document, 'pointerdown', event => { if (!searchPicker.contains(event.target)) searchPicker.open = false; });
    }
    for (const link of root.querySelectorAll('[data-transaction-page]')) listen(link, 'click', event => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      clearTimeout(searchTimer);
      searchTimer = null;
      if (search.value !== displayedSearch) applyFilters({q: search.value}, '#transaction-search');
      else void go(link.href, false);
    });
  } else listen(search, 'input', filter);
  listen(account, 'change', () => {
    applyFilters({accounts: [...account.selectedOptions].map(option => option.value).filter(value => value !== 'all')}, '#account-filter');
  });
  listen(reviewFilter, 'click', () => {
    const next = {all: 'needs-review', 'needs-review': 'reviewed', reviewed: 'all'}[reviewFilter.dataset.reviewState || 'all'];
    setReviewState(next);
    pendingFilters.review = next;
    if (paged) {
      clearTimeout(searchTimer);
      searchTimer = null;
      const pending = pendingDestination();
      if (pending) {
        const url = new URL(pending);
        url.searchParams.delete('tx_page');
        if (next === 'all') url.searchParams.delete('review');
        else url.searchParams.set('review', next);
        void go(url, '#review-filter');
      } else applyFilters({review: next}, '#review-filter');
      return;
    }
    filter();
    const pending = pendingDestination();
    if (pending) {
      const url = new URL(pending);
      if (next === 'all') url.searchParams.delete('review');
      else url.searchParams.set('review', next);
      void go(url, '#review-filter');
    } else if (filterNavigationPending) applyFilters({review: next}, '#review-filter');
    else {
      const url = pageUrl({review: next});
      window.history.replaceState(window.history.state, '', url.href);
    }
  });
  listen(selectAll, 'change', () => {
    selectionAnchor = null;
    for (const row of rows) if (!row.hidden) row.querySelector('[data-select-transaction]').checked = selectAll.checked;
    selection();
  });
  listen(selectionBar.querySelector('[data-clear-selection]'), 'click', () => {
    selectionAnchor = null;
    for (const row of rows) row.querySelector('[data-select-transaction]').checked = false;
    selection();
  });
  const tagEditor = root.querySelector('[data-tag-editor]') && initTagEditor({
    root, columns, api, context: getContext(), workspace, notify, flush,
    refresh: () => {onMutation(); void go(new URL(location.href), false, true);},
  });
  function bindRow(row) {
    tagEditor?.observe(row);
    const memo = row.querySelector('[data-transaction-field="note"]');
    memos?.sync(row);
    const category = row.querySelector('[data-transaction-field="categoryId"]');
    const reviewed = row.querySelector('[data-transaction-reviewed]');
    const detailFields = [...row.querySelectorAll('[data-transaction-detail]')];
    const detailValue = control => control.dataset.transactionDetail === 'amount' ? parseRegisterAmount(control.value, Number(control.dataset.minorUnits), true) : control.value;
    const committed = { ...Object.fromEntries(detailFields.map(control => [control.dataset.transactionDetail, detailValue(control)])), note: memo.value, categoryId: category.value || null, categoryKind: category.selectedOptions?.[0]?.dataset.categoryKind || 'expense', reviewed: row.dataset.reviewed === 'true'};
    const prepareReview = patch => row.dataset.suggestionId && patch.reviewed === true ?
      {...patch, categoryId: category.value || null, suggestionId: row.dataset.suggestionId} : patch;
    const writer = createTransactionWriter(patch => {
      const prepared = prepareReview(patch);
      return saveReview ? saveReview(row.dataset.transactionId, prepared, bulkBusy) : saveOne(row.dataset.transactionId, prepared);
    }, {
      settled: syncDiscard,
      saved(patch, {filePending, queued}) {
        // An older save may finish while the row has a newer validation error.
        clearError(writer);
        const choice = filePending && 'categoryId' in queued
          ? Array.from(category.options || []).find(option => option.value === patch.categoryId)
          : category.selectedOptions?.[0];
        const kind = choice?.dataset.categoryKind || 'expense';
        const transfer = row.dataset.transferPairValid === 'true' || (patch.categoryId !== null && kind === 'transfer' || patch.categoryId === null && row.dataset.inferredTransfer === 'true');
        if ('categoryId' in patch && !('reviewed' in patch) && (!categoryAllowsReview(row, committed.categoryId, committed.categoryKind) || !categoryAllowsReview(row, patch.categoryId, kind, transfer))) patch.reviewed = false;
        Object.assign(committed, patch);
        if ('categoryId' in patch || patch.reviewed === true && row.dataset.suggestionId) row.querySelector('[data-category-agent]')?.remove();
        if ('reviewed' in patch) row.dataset.reviewed = String(patch.reviewed);
        if (patch.reviewed === true && row.dataset.suggestionId) {
          delete row.dataset.suggestionId;
          row.querySelector('.ml-suggestion')?.remove();
        }
        if ('merchant' in patch) {
          row.dataset.merchant = patch.merchant;
          row.querySelector('[data-audit-open]')?.setAttribute('aria-label', 'Transaction history for ' + patch.merchant);
          memos?.sync(row);
        }
        if ('accountId' in patch) row.dataset.account = patch.accountId;
        if ('date' in patch) row.dataset.transactionDate = patch.date;
        if ('amount' in patch) row.dataset.amount = String(patch.amount);
        if ('categoryId' in patch) row.applyCategory({categoryId:patch.categoryId, isTransfer:transfer, amount:Number(row.dataset.amount)}, choice);
        const amountField = detailFields.find(control => control.dataset.transactionDetail === 'amount');
        if (amountField) amountField.closest('td').classList.toggle('inflow', Number(amountField.value) > 0);
        syncReview();
        if (filePending) {
          if ('categoryId' in queued) category.value = queued.categoryId || '';
          if ('reviewed' in queued) reviewed.setAttribute('aria-pressed', String(queued.reviewed));
          // The popover may have newer input still waiting for its debounce or Done.
          if ('note' in queued && queued.note !== memo.value) delete queued.note;
          if (memo.value === committed.note) {
            clearTimeout(timers.get(row));
            timers.delete(row);
          }
          // Keep the notice separate from retryable errors on other rows.
          clearTimeout(refreshTimer);
          refreshNeeded = false;
          live.textContent = '';
          fileWarning.hidden = false;
        }
        row.dataset.payee = `${row.dataset.merchant} ${memo.value}`.toLowerCase();
        onMutation();
        retainedEdits = true;
        stream?.mutation(needsRescan(patch));
        if (!paged) selection();
        else if (!filePending && !bulkBusy && (refreshNeeded || search.value && 'note' in patch && document.activeElement !== memo || 'reviewed' in patch || detailFields.some(control => control.dataset.transactionDetail in patch))) {
          refreshAfterMutation();
        }
      },
      state(value, failure) {
        row.classList.toggle('is-saving', value === 'saving');
        row.classList.toggle('is-saved', value === 'saved');
        row.classList.toggle('has-error', value === 'error' || failures.has(row));
        if (value === 'saving') row.setAttribute('aria-busy', 'true');
        else row.removeAttribute('aria-busy');
        if (value === 'error') error(failure.message || 'The transaction could not be saved.', writer);
        else if (value === 'saved') {live.textContent = 'Transaction saved.'; stream?.check();}
      },
    });
    editors.set(row, writer);
    row.restoreCategory = () => {
      category.value = committed.categoryId || '';
      category.classList.toggle('uncategorized', !category.value && row.dataset.transferPairValid !== 'true');
    };
    row.resetLocalDraft = () => {
      memo.value = committed.note;
      memos?.sync(row);
      row.restoreCategory();
      for (const control of detailFields) {
        const field = control.dataset.transactionDetail;
        control.value = field === 'amount' ? (-committed[field] / 10 ** Number(control.dataset.minorUnits)).toFixed(Number(control.dataset.minorUnits)) : committed[field];
        control.setCustomValidity('');
        if (field === 'amount') control.dispatchEvent(new Event('money-refresh', {bubbles: true}));
        if (field === 'accountId') updateTransactionAccountMark(root, row, control.value);
      }
      reviewed.setAttribute('aria-pressed', String(committed.reviewed));
      reviewed.title = committed.reviewed ? 'Reviewed' : 'Not reviewed';
      row.dataset.payee = `${row.dataset.merchant} ${memo.value}`.toLowerCase();
    };
    function syncReview() {
      const classified = categoryAllowsReview(row, committed.categoryId, committed.categoryKind);
      row.dataset.reviewClassified = String(classified && row.dataset.pending !== 'true');
      reviewed.setAttribute('aria-pressed', String(committed.reviewed));
      reviewed.disabled = row.dataset.pending === 'true' || !committed.reviewed && !classified && !row.dataset.suggestionId;
      reviewed.title = !classified ? (committed.categoryKind === 'transfer' || row.dataset.transfer === 'true' ? 'Match exactly two valid reciprocal transfer legs before marking reviewed' : 'Choose an Expense, Income, Transfer or Opening Balance category before marking reviewed') : committed.reviewed ? 'Reviewed' : 'Not reviewed';
      row.dataset.reviewed = String(committed.reviewed);
    }
    row.applyCategory = (after, choice) => {
      const value = after.categoryId || '';
      if (value && ![...(category.options || [])].some(option => option.value === value) && choice) category.append(choice.cloneNode(true));
      category.value = value; committed.categoryId = after.categoryId;
      committed.categoryKind = choice?.dataset.categoryKind || category.selectedOptions?.[0]?.dataset.categoryKind || 'expense';
      if (typeof after.reviewed === 'boolean') committed.reviewed = after.reviewed;
      if (typeof after.transferPairValid === 'boolean') row.dataset.transferPairValid = String(after.transferPairValid);
      row.dataset.transfer = String(after.isTransfer);
      const indicator = row.querySelector('.transaction-status[aria-label="Transfer"]');
      if (!after.isTransfer) indicator?.remove();
      else if (!indicator) {
        const mark = document.createElement('span'); mark.className = 'transaction-status';
        mark.title = 'Transfer'; mark.setAttribute('aria-label', 'Transfer'); mark.textContent = '→';
        row.querySelector('.transaction-payee')?.append(mark);
      }
      category.classList.toggle('uncategorized', !value && row.dataset.transferPairValid !== 'true');
      row.querySelector('[data-category-agent]')?.remove();
      delete row.dataset.suggestionId; delete row.dataset.suggestionPlugin;
      row.querySelector('.ml-suggestion')?.remove();
      if (category.options?.[0]) category.options[0].textContent = row.dataset.transferPairValid === 'true' ? 'Transfer (matched)' : after.isTransfer ? 'Transfer hint · choose category' : 'Uncategorized';
      syncReview(); selection();
    };
    const saveMemo = () => {
      clearTimeout(timers.get(row));
      timers.delete(row);
      const patch = {};
      try {
        for (const control of detailFields) {
          control.setCustomValidity('');
          if (!control.checkValidity()) throw new Error(control.validationMessage);
          const value = detailValue(control);
          const field = control.dataset.transactionDetail;
          if (writer.differs(field, value, committed[field])) patch[field] = value;
        }
      } catch (failure) {error(failure.message, row); row.classList.add('has-error'); return Promise.resolve(false);}
      if (failures.has(row)) {
        clearError(row);
        if (!failures.has(writer)) row.classList.remove('has-error');
      }
      if (writer.differs('note', memo.value, committed.note)) patch.note = memo.value;
      return Object.keys(patch).length ? writer.push(patch) : writer.flush();
    };
    row.saveMemo = saveMemo;
    row.hasDraft = () => {
      try {return memo.value !== committed.note || detailFields.some(control => detailValue(control) !== committed[control.dataset.transactionDetail]);}
      catch {return true;}
    };
    for (const control of detailFields) {
      listen(control, 'input', () => {editStarted(); row.classList.remove('is-saved');});
      listen(control, 'change', () => {
        if (control.dataset.transactionDetail === 'accountId') updateTransactionAccountMark(root, row, control.value);
        editStarted(); void saveMemo();
      });
    }
    const checkbox = row.querySelector('[data-select-transaction]');
    listen(checkbox, 'click', event => {
      if (event.defaultPrevented || categoriesLocked || checkbox.disabled || row.hidden) return;
      const selectable = rows.filter(candidate => !candidate.hidden && !candidate.querySelector('[data-select-transaction]').disabled);
      const anchorIndex = selectable.indexOf(selectionAnchor);
      if (event.shiftKey && anchorIndex !== -1) {
        const targetIndex = selectable.indexOf(row);
        // Native checkbox activation has already toggled the endpoint. Apply that
        // same state to the inclusive range in the displayed (possibly sorted) order.
        for (const candidate of selectable.slice(Math.min(anchorIndex, targetIndex), Math.max(anchorIndex, targetIndex) + 1)) {
          candidate.querySelector('[data-select-transaction]').checked = checkbox.checked;
        }
      } else selectionAnchor = row;
    });
    listen(checkbox, 'change', selection);
    listen(category, 'change', () => {
      editStarted();
      const selected = selection();
      if (selected.length > 1 && selected.includes(row)) {
        void categoryBatch.apply(selected, category.value || null, category.selectedOptions?.[0]);
        return;
      }
      category.classList.toggle('uncategorized', !category.value && row.dataset.transferPairValid !== 'true');
      if (!row.dataset.suggestionId) void writer.push({categoryId: category.value || null});
    });
    if (row.dataset.suggestionId) listen(row.querySelector('[data-dismiss-suggestion]'), 'click', async () => {
      try {
        await api('/categorization', {workspace, payload: {action: 'dismiss', pluginId: row.dataset.suggestionPlugin,
          transactionId: row.dataset.transactionId, suggestionId: row.dataset.suggestionId}});
        delete row.dataset.suggestionId;
        category.value = ''; row.querySelector('.ml-suggestion')?.remove();
        onMutation();
      } catch (failure) { error(failure.message); }
    });
    listen(memo, 'input', () => {
      editStarted();
      clearTimeout(timers.get(row));
      row.classList.remove('is-saved');
      row.dataset.payee = `${row.dataset.merchant} ${memo.value}`.toLowerCase();
      timers.set(row, setTimeout(saveMemo, 450));
    });
    listen(memo, 'change', saveMemo);
    if (paged) listen(memo, 'blur', () => {
      if (refreshNeeded || search.value && memo.value === committed.note) refreshAfterMutation();
    });
    listen(memo, 'keydown', event => {
      if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); void saveMemo(); memo.blur(); }
      if (event.key === 'Escape' && !writer.dirty) {
        clearTimeout(timers.get(row)); timers.delete(row); memo.value = committed.note; memo.blur();
      }
    });
    listen(reviewed, 'click', () => {
      editStarted();
      const value = reviewed.getAttribute('aria-pressed') !== 'true';
      reviewed.setAttribute('aria-pressed', String(value));
      reviewed.title = value ? 'Reviewed' : 'Not reviewed';
      void writer.push({reviewed: value});
    });
  }
  for (const row of rows) bindRow(row);
  for (const button of selectionBar.querySelectorAll('[data-bulk-reviewed]')) listen(button, 'click', () => {
    if (bulkBusy || categoriesLocked) return;
    const selected = selection();
    if (selected.length > 100) {error('Select at most 100 transactions for one atomic review change. Nothing was submitted.'); return;}
    const value = button.dataset.bulkReviewed === 'true';
    if (value && selected.some(row => row.dataset.pending === 'true' || row.dataset.reviewClassified === 'false' && !row.dataset.suggestionId)) {error('Classify every selected transaction as Expense, Income, Transfer or Opening Balance before reviewing. Nothing was submitted.'); return;}
    editStarted();
    bulkBusy = true;
    const work = [...selected];
    bulkPromise = (async () => {
      let failed = 0;
      await Promise.all(Array.from({length: Math.min(nativeBulk && !selected.some(row => row.dataset.suggestionId) ? 100 : 4, work.length)}, async () => {
        while (work.length) {
          const row = work.shift();
          const control = row.querySelector('[data-transaction-reviewed]');
          control.setAttribute('aria-pressed', String(value));
          control.title = value ? 'Reviewed' : 'Not reviewed';
          if (!(await editors.get(row).push({reviewed: value}))) failed += 1;
        }
      }));
      if (failed) error(`${failed} transaction ${failed === 1 ? 'change could' : 'changes could'} not be saved. Retry to finish.`);
    })().finally(() => {
      bulkBusy = false;
      bulkPromise = null;
      selection();
      syncDiscard();
      if (paged) refreshAfterMutation();
    });
    return bulkPromise;
  });
  listen(root.querySelector('[data-transaction-retry]'), 'click', flush);
  listen(discard, 'click', () => {
    if (!canDiscard()) {notify('Wait for active saves or resolve the unconfirmed bulk/transfer request with its original retry before discarding local edits.'); return;}
    editStarted();
    for (const writer of editors.values()) writer.discard();
    dispose();
    for (const row of rows) row.resetLocalDraft();
    if (createForm) {createForm.reset(); draft.hidden = true;}
    // Explicitly abandon only browser drafts. A read-only reload shows any
    // already committed changes; this never sends an undo or unmatch command.
    location.reload();
  });

  const receiptDialog = root.querySelector('[data-transaction-receipt-dialog]');
  const receiptImage = receiptDialog.querySelector('[data-receipt-preview]');
  const receiptPdf = receiptDialog.querySelector('[data-receipt-pdf]');
  const receiptError = receiptDialog.querySelector('[data-receipt-error]');
  const receiptStatus = receiptDialog.querySelector('[data-receipt-status]');
  const receiptFile = receiptDialog.querySelector('[data-receipt-file]');
  const removeReceipt = receiptDialog.querySelector('[data-receipt-remove]');
  function receiptUrl(row) { return apiUrl(`/transactions/${encodeURIComponent(row.dataset.transactionId)}/receipt?workspace=${workspace}`); }
  function receiptState(busy) {
    receiptBusy = busy;
    syncDiscard();
    for (const control of receiptDialog.querySelectorAll('button,input')) control.disabled = busy;
  }
  function clearImage() {
    if (receiptObjectUrl) URL.revokeObjectURL(receiptObjectUrl);
    receiptObjectUrl = null;
    receiptImage.removeAttribute('src');
    receiptImage.hidden = true;
    receiptPdf.removeAttribute('href');
    receiptPdf.hidden = true;
  }
  function markReceipt(row, exists) {
    if (exists) receiptIds.add(row.dataset.transactionId); else receiptIds.delete(row.dataset.transactionId);
    const button = row.querySelector('[data-transaction-receipt]');
    button.classList.toggle('has-receipt', exists);
    button.title = exists ? 'View receipt' : 'Add receipt';
    button.setAttribute('aria-label', `${exists ? 'View' : 'Add'} receipt for ${row.dataset.merchant}`);
  }
  async function loadReceipt(row) {
    const revision = ++receiptRequest;
    clearImage();
    receiptError.hidden = true;
    receiptDialog.querySelector('[data-receipt-empty]').hidden = receiptIds.has(row.dataset.transactionId);
    removeReceipt.hidden = !receiptIds.has(row.dataset.transactionId);
    if (!receiptIds.has(row.dataset.transactionId)) return;
    receiptStatus.textContent = 'Loading receipt…';
    try {
      const response = await fetch(receiptUrl(row), {cache: 'no-store'});
      if (!response.ok) throw new Error('The receipt could not be loaded.');
      const blob = await response.blob();
      if (revision !== receiptRequest || disposed) return;
      if (blob.type === 'application/pdf') {
        receiptPdf.href = receiptUrl(row);
        receiptPdf.hidden = false;
        return;
      }
      receiptObjectUrl = URL.createObjectURL(blob);
      receiptImage.src = receiptObjectUrl;
      receiptImage.hidden = false;
    } catch (failure) {
      if (revision !== receiptRequest || disposed) return;
      receiptError.textContent = failure.message; receiptError.hidden = false;
    } finally { if (revision === receiptRequest) receiptStatus.textContent = ''; }
  }
  function bindReceiptRow(row) {listen(row.querySelector('[data-transaction-receipt]'), 'click', () => {
    editStarted();
    receiptRow = row;
    receiptFile.value = '';
    receiptDialog.querySelector('[data-receipt-payee]').textContent = row.dataset.merchant;
    receiptDialog.showModal();
    void loadReceipt(row);
  });}
  for (const row of rows) bindReceiptRow(row);
  listen(receiptDialog.querySelector('[data-receipt-close]'), 'click', () => { if (!receiptBusy) receiptDialog.close(); });
  listen(receiptFile, 'change', editStarted);
  listen(receiptDialog, 'cancel', event => { if (receiptBusy) event.preventDefault(); });
  listen(receiptDialog, 'click', event => { if (event.target === receiptDialog && !receiptBusy) receiptDialog.close(); });
  listen(receiptDialog, 'close', () => {
    receiptRequest += 1;
    clearImage();
    if (paged && (refreshNeeded || search.value || reviewFilter.dataset.reviewState !== 'all')) refreshAfterMutation();
  });
  async function saveReceipt(method, file) {
    if (receiptBusy || !receiptRow) return;
    editStarted();
    const row = receiptRow;
    receiptError.hidden = true;
    receiptState(true);
    receiptStatus.textContent = method === 'PUT' ? 'Saving receipt…' : 'Removing receipt…';
    try {
      const response = await fetch(receiptUrl(row), {method, ...(file ? {body: file, headers: {'Content-Type': file.type}} : {})});
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error || 'The receipt could not be saved.');
      markReceipt(row, method === 'PUT');
      if (new URL(location.href).searchParams.has('tx_receipt')) stream?.mutation(true);
      receiptFile.value = '';
      onMutation();
      await loadReceipt(row);
      receiptStatus.textContent = method === 'PUT' ? 'Receipt saved.' : 'Receipt removed.';
    } catch (failure) { receiptError.textContent = failure.message; receiptError.hidden = false; }
    finally { receiptState(false); }
  }
  listen(receiptDialog.querySelector('[data-receipt-form]'), 'submit', event => {
    event.preventDefault();
    const file = receiptFile.files[0];
    if (!file) return;
    if (file.size > 5 * 1024 * 1024 || !['image/jpeg','image/png','application/pdf'].includes(file.type)) {
      receiptError.textContent = 'Choose a JPEG, PNG or PDF file no larger than 5 MiB.'; receiptError.hidden = false; return;
    }
    receiptPromise = saveReceipt('PUT', file).finally(() => { receiptPromise = null; });
  });
  listen(removeReceipt, 'click', () => { receiptPromise = saveReceipt('DELETE').finally(() => { receiptPromise = null; }); });
  function loadReceiptMarkers(targetRows) {
    if (!targetRows.length) return;
    const request = getContext().receiptIndexScoped === true ?
      api('/receipts/index', {workspace, transactionIds: targetRows.map(row => row.dataset.transactionId)}, 'POST') :
      api(`/receipts?workspace=${workspace}`);
    request.then(result => {
      if (disposed) return;
      for (const id of result.transactionIds || []) receiptIds.add(id);
      for (const row of targetRows) {
        const button = row.querySelector('[data-transaction-receipt]');
        button.disabled = result.supported !== true;
        if (result.supported) markReceipt(row, receiptIds.has(row.dataset.transactionId));
        else button.title = 'Receipts are unavailable with this storage plugin.';
      }
    }).catch(() => {if (!disposed) for (const row of targetRows) row.querySelector('[data-transaction-receipt]').title = 'Receipts could not be loaded.';});
  }
  loadReceiptMarkers(rows);
  if (createForm && draft) {
    listen(root.querySelector('[data-add-transaction]'), 'click', () => {
      editStarted(); draft.hidden = false; createRequestId ||= crypto.randomUUID();
      memos?.sync(draft);
      const empty = root.querySelector('.empty-state'); if (empty) empty.hidden = true;
      grid.focus(draft.querySelector('[name="merchant"]'));
    });
    listen(root.querySelector('[data-cancel-transaction]'), 'click', () => {
      if (creating) return;
      createForm.reset(); draft.hidden = true; createRequestId = null; feedback.hidden = true;
      const empty = root.querySelector('.empty-state'); if (empty) empty.hidden = false;
      root.querySelector('[data-add-transaction]').focus();
    });
    listen(draft, 'input', editStarted);
    listen(draft, 'change', editStarted);
    listen(createForm, 'submit', async event => {
      event.preventDefault();
      if (creating) return;
      for (const control of createForm.elements) if ('readOnly' in control) control.readOnly = false;
      if (!createForm.reportValidity()) return;
      const fields = Object.fromEntries(new FormData(createForm));
      try {
        const amountControl = createForm.elements.namedItem('amount');
        fields.amount = parseRegisterAmount(fields.amount, Number(amountControl.dataset.minorUnits));
        fields.categoryId ||= null;
        if (!(await flushRows())) return;
        creating = true; editStarted();
        for (const control of createForm.elements) control.disabled = true;
        await api('/transactions', {workspace, ...fields, requestId: createRequestId});
        draft.hidden = true; createForm.reset(); createRequestId = null; creating = false;
        onMutation(); notify('Transaction saved. Active filters determine where it appears.');
        await go(new URL(location.href), false, true);
      } catch (failure) {error(failure.message || 'The transaction could not be saved.');}
      finally {creating = false; for (const control of createForm.elements) control.disabled = false; syncDiscard();}
    });
  }
  async function flushRows() {
    if (disposed) return true;
    if (bulkPromise) await bulkPromise;
    const results = await Promise.all(rows.map(row => row.saveMemo()));
    if (receiptPromise) await receiptPromise;
    // A newer draft or validation error can arrive while an earlier save is pending.
    const ok = results.every(Boolean) && !timers.size &&
      !rows.some(row => failures.has(row) || editors.get(row).dirty || row.hasDraft());
    if (ok) feedback.hidden = true;
    return ok;
  }
  async function flush() {
    if (disposed) return true;
    if (draft && !draft.hidden) return false;
    if (transfers.dirty && !await transfers.flush()) return false;
    if (categoryBatch.dirty && !await categoryBatch.flush()) return false;
    return flushRows();
  }
  function beforeUnload(event) {
    if (transfers.dirty || categoryBatch.dirty || creating || draft && !draft.hidden || rows.some(row => row.hasDraft()) || bulkBusy || [...editors.values()].some(writer => writer.dirty) || timers.size || receiptBusy) { event.preventDefault(); event.returnValue = ''; }
  }
  stream = initTransactionStream({root, context: {...getContext()},
    ready: () => !memos?.open && !transfers.open && !transfers.dirty && !categoryBatch.dirty && !streamPaused && !disposed && !filterNavigationPending && !pendingDestination() && !searchTimer &&
      search.value === displayedSearch && !searchPicker?.open && accountPopup?.hidden !== false && periodPopup?.hidden !== false &&
      !creating && (!draft || draft.hidden) && !bulkBusy && !receiptBusy && !timers.size &&
      !rows.some(row => row.hasDraft()) && ![...editors.values()].some(writer => writer.dirty),
    changed: () => {
      if (retainedEdits) {streamPaused = true; notify('Transactions changed. Refresh to load the latest matches; saved rows stay visible.');}
      else {notify('Transactions changed. Refreshing this view.'); void go(new URL(location.href), 'heading', true);}
    },
    append(incoming, direction) {
      const known = new Set(rows.map(row => row.dataset.transactionId));
      const added = incoming.filter(row => !known.has(row.dataset.transactionId));
      if (!added.length) return;
      const body = root.querySelector('.transactions-table tbody'), anchor = body.querySelector('.transaction-row');
      for (const row of added) {
        if (direction === 'previous') body.insertBefore(row, anchor);
        else body.append(row);
      }
      if (direction === 'previous') rows.unshift(...added); else rows.push(...added);
      for (const row of added) {bindRow(row); bindReceiptRow(row);}
      loadReceiptMarkers(added); bindLogos(); selection();
    },
  });
  listen(window, 'beforeunload', beforeUnload);
  if (paged) selection();
  else filter();
  function dispose() {
    disposed = true;
    clearTimeout(searchTimer);
    clearTimeout(refreshTimer);
    stream?.dispose();
    memos?.dispose();
    grid.dispose();
    tagEditor?.dispose();
    filters?.dispose();
    columns.dispose();
    transfers.dispose();
    categoryBatch.dispose();
    accountPicker.dispose();
    periodPicker.dispose();
    for (const timer of timers.values()) clearTimeout(timer);
    for (const remove of listeners) remove();
    clearImage();
  }
  return {
    flush,
    get dirty() { return !disposed && (transfers.dirty || categoryBatch.dirty || creating || Boolean(draft && !draft.hidden) || rows.some(row => row.hasDraft()) || bulkBusy || [...editors.values()].some(writer => writer.dirty) || timers.size > 0 || receiptBusy); },
    dispose,
  };
}

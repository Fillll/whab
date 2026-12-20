/* One read-only inspector in the register drawer or the existing Settings window. */
const channels = {web:'Web UI', cli:'CLI', api:'API', bank:'Bank synchronization', import:'Import',
  plugin:'Plugin', background:'Background service'};
const labels = {tags:'Tag', categoryAgent:'Category badge', providerValues:'Provider values',
  review:'Reviewed', merchantLogo:'Payee logo', categoryEdited:'Manual category', transfer:'Transfer peer'};
const title = key => labels[key] || key.replaceAll('_', ' ').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/^./, c => c.toUpperCase());
const when = stamp => new Date(stamp).toLocaleString(undefined, {dateStyle:'medium', timeStyle:'medium'});
const channel = actor => channels[actor.interface] || 'Interface unavailable';
const metricNames = {transactions:'transactions', changes:'changes', categoryChanges:'categories changed',
  memoChanges:'memo edits', tagsAssigned:'tags added', reviewed:'reviewed', transfersMatched:'transfers matched'};

export function auditLabel(row) {
  if (row.action !== 'change') return title(row.action);
  if (row.created) return ['provider','importer'].includes(row.actor.type) ? 'Transaction imported' : 'Transaction created';
  if (row.removed) return 'Transaction removed';
  if (row.operation === 'tag_assign') return 'Tags added';
  if (row.operation === 'tag_remove') return 'Tags removed';
  if (row.changes.length === 1) return title(row.changes[0].field) + ' changed';
  return title(row.operation);
}

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function button(text, action) {
  const node = el('button', text, 'text-link');
  node.type = 'button';
  node.addEventListener('click', action);
  return node;
}
function fold(text, ...children) {
  const details = el('details');
  details.append(el('summary', text), ...children);
  return details;
}
function privateText(tag, text) {
  const node = el(tag, text);
  node.dataset.privateContent = 'Hidden';
  return node;
}
function identifier(label, id) {
  const node = el('div', null, 'audit-copy');
  const value = el('code', id);
  const copy = button('Copy', async () => {
    try {
      await navigator.clipboard.writeText(id);
      copy.textContent = 'Copied';
    } catch {
      const range = document.createRange();
      range.selectNodeContents(value);
      const selection = window.getSelection();
      selection.removeAllRanges(); selection.addRange(range);
      copy.textContent = 'Selected';
    }
  });
  copy.setAttribute('aria-label', 'Copy ' + label);
  node.append(el('span', label), value, copy);
  return node;
}
function value(key, input, currency, transaction = true) {
  if (input == null) return el('span', '—');
  if (['amount','balance','target','assigned'].includes(key) && typeof input === 'number') {
    const node = el('span');
    node.dataset.privateAmount = '';
    node.textContent = input + ' minor units';
    if (/^[A-Z]{3}$/.test(currency || '')) {
      node.dataset.privateCurrency = currency;
      const format = new Intl.NumberFormat('en-US', {style:'currency', currency});
      const decimals = format.resolvedOptions().maximumFractionDigits;
      node.textContent = format.format((key === 'amount' && transaction ? -input : input) / (10 ** decimals));
    }
    return node;
  }
  if (typeof input === 'object') {
    if (input.name) return el('span', [input.group, input.name].filter(Boolean).join(' ⟩ '));
    if (key === 'subscription') return el('span', input.isSubscription ? title(input.cadence || 'unknown') : 'Not a subscription');
    return privateText('span', JSON.stringify(input));
  }
  return el('span', typeof input === 'boolean' ? (input ? 'Yes' : 'No') : input || '—');
}
function changeRow(part, row) {
  const node = el('div', null, 'audit-change');
  const currency = row.changes.find(change => change.field === 'currency');
  const isTx = Boolean(row.transactionId);
  node.append(el('span', title(part.field)), value(part.field, part.before, currency?.before || row.currency, isTx),
    el('span', '→'), value(part.field, part.after, row.currency, isTx));
  return node;
}
function metrics(summary) {
  const node = el('div', null, 'audit-metrics');
  for (const [key, name] of Object.entries(metricNames)) {
    if (!summary[key] && key !== 'transactions' && key !== 'changes') continue;
    const metric = el('span');
    metric.append(el('b', summary[key].toLocaleString()), name);
    node.append(metric);
  }
  return node;
}

export function initAudit({api, getContext, pageUrl, settingsNavigation}) {
  const page = document.getElementById('budget-history-page');
  const panel = document.querySelector('[data-audit-panel]');
  const root = page.querySelector('[data-audit]');
  const find = key => root.querySelector('[data-audit-' + key + ']');
  const form = root.querySelector('form');
  const intro = find('intro'), rows = find('list'), status = find('status'), heading = find('title');
  let serial = 0, next = null, state = {}, trail = [], originHash = '', openerId;
  const url = filters => '#history?' + new URLSearchParams(filters);
  function route(label, filters) {
    const link = el('a', label, 'text-link');
    link.href = url(filters);
    link.addEventListener('click', event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      go(filters);
    });
    return link;
  }
  function sessionLink(agent, session) {
    return route(session.name || session.id, {view:'session', agent, sessionId:session.id});
  }
  function eventCard(row) {
    const card = el('article', null, 'audit-event');
    card.dataset.kind = row.actor.type;
    const meta = el('div', null, 'audit-meta');
    const actor = row.actor.type === 'user' && row.actor.name === 'User' ? 'User' :
      row.actor.name + ' · ' + title(row.actor.type);
    meta.append(el('span', actor + ' · ' + channel(row.actor)), el('time', when(row.timestamp)));
    card.append(meta);
    if (row.session) card.append(sessionLink(row.actor.name, row.session));
    if (row.transactionId && row.transactionId !== state.transaction) {
      const line = el('div');
      line.append(route(row.transaction?.payee || row.transactionId, {view:'transaction', transaction:row.transactionId}));
      if (row.transaction) line.append(' · ' + row.transaction.date);
      card.append(line);
    }
    card.append(el('strong', auditLabel(row)));
    const changes = el('div', null, 'audit-changes');
    for (const part of row.changes) changes.append(changeRow(part, row));
    if (row.created && row.changes.length > 4) {
      const main = row.changes.filter(part => ['payee','amount','date','category'].includes(part.field));
      card.append(...main.map(part => changeRow(part, row)), fold('All recorded fields', changes));
    } else card.append(changes);
    if (row.reason) card.append(privateText('p', 'Reason — ' + row.reason));
    const details = fold('Technical details', identifier('Event ID', row.eventId),
      identifier('Entry ID', row.entryId), el('p', row.timestamp + ' · ' + row.operation + ' · ' + row.actor.identitySource));
    for (const [label, id] of [['Transaction ID',row.transactionId], ['Session ID',row.session?.id],
      ['Parent session',row.session?.parentId], ['Agent instance',row.instanceId], ['Batch ID',row.batchId], ['Target',row.target]]) {
      if (id) details.append(identifier(label, id));
    }
    details.append(privateText('pre', JSON.stringify(row, null, 2)));
    card.append(details);
    return card;
  }
  function transaction(tx) {
    const current = tx.currentDisplay;
    intro.append(el('h3', current?.payee || 'Removed transaction'));
    if (current) {
      const amount = value('amount', current.amount, current.currency);
      amount.className = 'audit-value';
      intro.append(amount, el('div', [current.date, current.account?.name, current.category?.name].filter(Boolean).join(' · ')));
      if (!tx.current.deleted) {
        const register = el('a', 'Open in Transactions', 'text-link');
        const target = pageUrl({page:'transactions', period:'custom', startDate:current.date, endDate:current.date,
          accounts:[current.account.id], month:current.date.slice(0,7), review:'all', q:null});
        for (const key of ['tag','exclude_tag','untagged','sort']) target.searchParams.delete(key);
        target.hash = 'entry?' + new URLSearchParams({id:tx.id});
        register.href = target.href;
        intro.append(register);
      }
    }
    intro.append(identifier('Transaction ID', tx.id));
    const details = fold('Original and current values');
    if (!tx.originalAvailable) details.append(el('p','Original unavailable. Recording began after this transaction was created.'));
    if (!tx.originalAvailable && tx.earliestKnown) details.append(el('strong','Earliest known → current'));
    const original = tx.original || tx.earliestKnown || {}, latest = tx.current || {};
    for (const key of new Set([...Object.keys(original), ...Object.keys(latest)])) {
      if (key === 'id') continue;
      const line = el('div', null, 'audit-change');
      const name = {categoryId:'category', accountId:'account', merchant:'payee', note:'memo'}[key] || key;
      line.append(el('span', title(name)), value(key, tx.originalDisplay?.[name] ?? original[key], tx.originalDisplay?.currency),
        el('span','→'), value(key, current?.[name] ?? latest[key], current?.currency));
      details.append(line);
    }
    if (tx.providerValues) details.append(el('strong','Provider values for overridden fields'), privateText('pre',JSON.stringify(tx.providerValues, null, 2)));
    intro.append(details);
    const editors = fold('Latest change by field');
    for (const [field, entry] of Object.entries(tx.latest)) {
      const line = el('p', title(field) + ' · ' + entry.actor.name + ' · ' + channel(entry.actor) + ' · ' + when(entry.timestamp));
      if (entry.session) line.append(' · ', sessionLink(entry.actor.name, entry.session));
      editors.append(line);
    }
    if (!Object.keys(tx.latest).length) editors.append(el('p', 'No recorded editors.'));
    intro.append(editors);
  }
  async function load(more = false) {
    const token = ++serial;
    find('more').hidden = true;
    if (!more) {
      intro.replaceChildren(); rows.replaceChildren();
      heading.textContent = {transaction:'Transaction history', session:'Session history', sessions:'Agent sessions'}[state.view] || 'Budget history';
      find('back').hidden = !trail.length && state.view === 'events';
      find('sessions').hidden = state.view !== 'events';
      find('safeguards').hidden = panel.open || state.view !== 'events';
      for (const field of form.elements) {
        if (!field.name) continue;
        field.value = state[field.name] || '';
        field.disabled = (state.view === 'transaction' && field.name === 'transaction') ||
          (state.view === 'session' && ['agent','sessionId'].includes(field.name));
      }
      find('filters').open = [...find('filters').querySelectorAll('input,select')].some(f => f.value && !f.disabled);
      heading.focus({preventScroll:true});
      const scroll = panel.open ? panel : root.closest('[data-settings-content]');
      if (scroll) scroll.scrollTop = 0;
    }
    status.textContent = 'Reading history…';
    try {
      const filters = {...state, limit:30};
      if (more) filters.before = next;
      for (const k of ['since','until']) if (filters[k]) filters[k] = new Date(filters[k]).toISOString();
      const {data} = await api('/history/search', {workspace:getContext().workspace, filters});
      if (token !== serial) return;
      if (!more) {
        if (data.transaction) transaction(data.transaction);
        if (state.view === 'session') {
          const first = data.events[0];
          heading.textContent = first?.session?.name || 'Session history';
          intro.append(el('p', (state.agent || first?.actor.name || 'Agent') + (first ? ' · ' + when(first.timestamp) : '')),
            identifier('Session ID', state.sessionId));
        }
        intro.append(metrics(data.summary));
      }
      for (const row of data.events || []) rows.append(eventCard(row));
      for (const session of data.sessions || []) {
        const card = el('article', null, 'audit-event');
        card.dataset.kind = 'agent';
        card.append(sessionLink(session.agent, session), el('p', session.agent + ' · ' + when(session.last)),
          identifier('Session ID', session.id), metrics(session.summary));
        rows.append(card);
      }
      status.textContent = data.total ? rows.children.length + ' of ' + data.total + (data.sessions ? ' sessions' : ' events') + ' · Newest first' :
        'No recorded changes match these filters.';
      next = data.next;
      find('more').hidden = !next;
    } catch (error) {
      if (token === serial) status.textContent = error.message;
    }
  }
  function go(filters, remember = true) {
    if (remember) trail.push(state);
    state = filters;
    history.replaceState(history.state, '', url(state));
    void load();
  }
  function base() {
    if (state.view === 'transaction') return {view:state.view, transaction:state.transaction};
    if (state.view === 'session') return {view:state.view, agent:state.agent, sessionId:state.sessionId};
    return {view:state.view};
  }
  form.addEventListener('submit', event => {
    event.preventDefault();
    const values = base();
    for (const [key, input] of new FormData(form)) if (input.trim()) values[key] = input.trim();
    go(values, false);
  });
  find('sessions').addEventListener('click', () => go({...state, view:'sessions'}));
  find('clear').addEventListener('click', () => go(base(), false));
  find('more').addEventListener('click', () => load(true));
  find('back').addEventListener('click', () => go(trail.pop() || {view:'events'}, false));
  function entryButton(id) {
    const row = [...document.querySelectorAll('[data-transaction-id]')].find(item => item.dataset.transactionId === id);
    return row?.querySelector('[data-audit-open]');
  }
  function reset() {
    ++serial; trail = [];
    if (location.hash.startsWith('#history?')) history.replaceState(history.state, '', location.pathname + location.search + originHash);
    page.append(root);
    rows.replaceChildren(); intro.replaceChildren();
    if (openerId) entryButton(openerId)?.focus({preventScroll:true});
    openerId = null;
  }
  panel.addEventListener('close', reset);
  page.addEventListener('close', reset);
  page.addEventListener('whab:settings-enter', () => {
    const saved = location.hash.startsWith('#history?') ? new URLSearchParams(location.hash.slice(9)) : null;
    originHash = saved ? '' : location.hash;
    go(saved ? Object.fromEntries(saved) : {view:'events'}, false);
  });
  document.addEventListener('click', event => {
    const clicked = event.target.closest('[data-audit-open]');
    if (!clicked) return;
    originHash = location.hash;
    openerId = clicked.closest('[data-transaction-id]').dataset.transactionId;
    panel.append(root);
    panel.showModal();
    go({view:'transaction', transaction:openerId}, false);
  });
  if (location.hash.startsWith('#history?')) settingsNavigation.open(page.id);
  if (location.hash.startsWith('#entry?')) {
    const id = new URLSearchParams(location.hash.slice(7)).get('id');
    const button = entryButton(id);
    button?.scrollIntoView({block:'center', inline:'nearest'});
    button?.focus({preventScroll:true});
  }
}

/* Shared local HTTP and feedback helpers. No provider integration runs here. */

const context = JSON.parse(document.getElementById('whab-context').textContent);
const toast = document.getElementById('toast');

export function updateContext(next, replace = false) {
  if (replace) for (const key of Object.keys(context)) delete context[key];
  Object.assign(context, next);
  document.getElementById('whab-context').textContent = JSON.stringify(context);
}

export function getContext() {
  return context;
}

export function parsePageRoute(url) {
  const accounts = url.pathname.match(/^\/budgets\/([^/]+)\/accounts$/);
  if (accounts) return {budget: accounts[1], accountSlug: null, page: 'accounts', month: null, currency: null};
  const match = url.pathname.match(/^\/budgets\/([^/]+)\/(?:([^/]+)\/)?(budget|transactions|insights|accounts|subscriptions)\/(current-month|\d{4}-\d{2})(?:\/([a-z]{3}))?$/);
  if (!match || (match[2] || !match[5]) && match[3] !== 'transactions') return null;
  if (match[3] === 'accounts') return {budget: match[1], accountSlug: null, page: 'accounts', month: null, currency: null};
  return {budget: match[1], accountSlug: match[2] || null, page: match[3], month: match[4], currency: match[5] || 'usd'};
}

export function pagePath(budgetUrl, page, month, currency, accountSlug = null) {
  if (page === 'accounts') return `${budgetUrl}/accounts`.toLowerCase();
  const accountPath = page === 'transactions' && accountSlug ? `${accountSlug}/` : '';
  const suffix = page === 'transactions' && currency.toLowerCase() === 'usd' ? '' : `/${currency}`;
  return `${budgetUrl}/${accountPath}${page}/${month}${suffix}`.toLowerCase();
}

export function apiUrl(path) {
  return `${context.apiPrefix}${path}`;
}

// The visual worker accepts 128 query pairs and 4096 characters per value.
// Leave room for the next streamed page, including when filters fill the URL.
export function registerQueryFits(url) {
  const pairs = [...url.searchParams];
  return pairs.length + Number(!url.searchParams.has('tx_page')) <= 128 &&
    pairs.every(([key, value]) => [...key].length <= 4096 && [...value].length <= 4096);
}

export function pageUrl(overrides = {}) {
  const url = new URL(location.href);
  const page = overrides.page ?? context.page;
  if (page !== context.page) for (const key of ['tag', 'exclude_tag', 'untagged']) url.searchParams.delete(key);
  const month = overrides.month ?? context.monthToken;
  const currency = overrides.currency ?? context.currency;
  const current = parsePageRoute(url);
  const accountSlugs = context.accountSlugs || {};
  const oldAccount = context.selectedAccountId ?? url.searchParams.get('account') ??
    Object.keys(accountSlugs).find(id => accountSlugs[id] === current?.accountSlug);
  let accounts = 'accounts' in overrides ? overrides.accounts :
    'account' in overrides ? (overrides.account && overrides.account !== 'all' ? [overrides.account] : []) :
    context.selectedAccountIds ?? (url.searchParams.has('accounts') ? url.searchParams.getAll('accounts') : oldAccount ? [oldAccount] : []);
  accounts = [...new Set(accounts || [])];
  if (page !== 'transactions' || 'currency' in overrides) accounts = [];
  const accountId = accounts.length === 1 ? accounts[0] : null;
  const accountSlug = accountId && accountSlugs[accountId];
  url.pathname = pagePath(context.budgetUrl, page, month, currency, accountSlug);
  if (page === 'insights' && 'month' in overrides) {
    url.searchParams.delete('calendar_day');
    if (url.searchParams.get('insight_report')?.startsWith('plugin:') && url.searchParams.get('overview_period') === 'current') {
      url.searchParams.set('overview_period', 'month');
    }
    if (url.searchParams.get('insight_report') === 'payees' && url.searchParams.get('payee_period') === 'current') {
      url.searchParams.set('payee_period', 'month');
    }
  }
  url.searchParams.delete('account');
  url.searchParams.delete('accounts');
  for (const key of [...url.searchParams.keys()]) {
    if (key.startsWith('tx_') && (page !== 'transactions' ||
        currency !== context.currency && !['tx_memo', 'tx_receipt'].includes(key))) url.searchParams.delete(key);
  }
  const clearPeriod = () => ['all_dates', 'period', 'start_date', 'end_date'].forEach(key => url.searchParams.delete(key));
  if (page !== 'transactions') {
    clearPeriod();
    url.searchParams.delete('sort');
    url.searchParams.delete('review');
    url.searchParams.delete('q');
    url.searchParams.delete('tx_page');
  } else {
    if (['account', 'accounts', 'month', 'currency', 'allDates', 'period', 'startDate', 'endDate', 'review', 'q'].some(key => key in overrides)) url.searchParams.delete('tx_page');
    if ('month' in overrides && !('period' in overrides)) clearPeriod();
    if (accountId && !accountSlug) url.searchParams.set('account', accountId);
    if (accounts.length > 1) accounts.forEach(id => url.searchParams.append('accounts', id));
    if ('allDates' in overrides) {
      clearPeriod();
      if (overrides.allDates) url.searchParams.set('all_dates', 'true');
    }
    if ('period' in overrides) {
      clearPeriod();
      url.searchParams.set('period', overrides.period);
    }
    for (const [property, query] of [['startDate', 'start_date'], ['endDate', 'end_date']]) {
      if (property in overrides) {
        if (overrides[property] && (!overrides.period || overrides.period === 'custom')) url.searchParams.set(query, overrides[property]);
        else url.searchParams.delete(query);
      }
    }
    if ('review' in overrides) {
      if (overrides.review === 'all') url.searchParams.delete('review');
      else url.searchParams.set('review', overrides.review);
    }
    if ('q' in overrides) {
      if (overrides.q) url.searchParams.set('q', overrides.q);
      else url.searchParams.delete('q');
    }
  }
  url.hash = '';
  return url;
}
let toastTimer;

export function notify(message) {
  toast.querySelector('span').textContent = message;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toast.hidden = true;
  }, 6000);
}

export async function api(path, body, method = 'POST') {
  const response = await fetch(apiUrl(path), {
    method: body === undefined ? 'GET' : method,
    ...(body === undefined ? {} : {
      body: JSON.stringify(body)
    }),
    headers: {
      'Content-Type': 'application/json'
    },
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (context.household && response.status === 403) window.dispatchEvent(new Event('whab:access-check'));
    const failure = new Error(result.error || 'The request could not be completed.');
    failure.code = result.code;
    throw failure;
  }
  return result;
}

/* The plugin supplies all financial figures. Filter labels stay out of URLs. */
import {api, getContext, pageUrl} from './client.js';
import {element as el} from './ai-credentials-settings.js';
import {initMonthlyFilter} from './monthly-insights.js';
import {money} from './subscriptions.js';

let scope;
let selected = {};

function amount(value, currency) {
  const span = el('span', money(value, currency));
  span.dataset.privateAmount = '';
  return span;
}

function metrics(data, preview) {
  const list = el('dl', '', preview ? 'insight-preview-metrics insight-preview' : 'subscription-metrics');
  const unknown = data.activePlans > 0 && data.activePlans === data.unknownPlans;
  const entries = [
    ['Full-month estimate', unknown ? null : data.estimatedMonthly],
    ['Charged in ' + periodLabel(data.month, 'short'), data.actualMonth],
  ];
  if (!preview) entries.push(['Annual estimate', unknown ? null : data.estimatedAnnual]);
  for (const [label, value] of entries) {
    const row = el('div'), figure = el('dd');
    if (value === null) {
      figure.textContent = 'Unknown';
    } else {
      figure.append(amount(value, data.currency));
    }
    row.append(el('dt', label), figure);
    list.append(row);
  }
  const plans = el('div');
  plans.append(el('dt', 'Active plans'), el('dd', String(data.activePlans)));
  list.append(plans);
  return list;
}

function periodLabel(month, format = 'long') {
  const date = new Date(month + '-01T12:00:00Z');
  return date.toLocaleDateString('en-US', {month:format, year:'numeric', timeZone:'UTC'});
}

function postedTrend({months, currency}) {
  const chart = el('table', '', 'subscription-preview-trend');
  chart.dataset.privateContent = 'Monthly chart hidden';
  chart.append(el('caption', 'Posted charges · 6 months · ' + currency));
  const body = el('tbody');
  const peak = Math.max(1, ...months.map(row => row.amount));
  for (const {month, amount: value} of months) {
    const row = el('tr'), label = el('th', periodLabel(month, 'short'));
    label.scope = 'row';
    const track = el('td'), bar = el('i');
    track.setAttribute('aria-hidden', 'true');
    bar.style.width = (100 * value / peak) + '%';
    track.append(bar);
    row.append(label, track, el('td', money(value, currency)));
    body.append(row);
  }
  chart.append(body);
  return chart;
}

function historyChart(data, readout) {
  const chart = el('div', '', 'subscription-bars');
  chart.dataset.privateContent = 'Monthly chart hidden';
  const peak = Math.max(1, ...data.months.map(row => row.amount));
  for (const {month, amount: value} of data.months) {
    const link = el('a');
    const period = periodLabel(month);
    link.href = pageUrl({month});
    link.dataset.privateAmountAttributes = 'aria-label';
    link.dataset.privateAmountLabel = period;
    link.setAttribute('aria-label', period + ' · ' + money(value, data.currency));
    function showMonth() {
      readout.replaceChildren(period + ' · ', amount(value, data.currency));
    }
    link.addEventListener('pointerenter', showMonth);
    link.addEventListener('focus', showMonth);
    if (month === data.month) {
      link.setAttribute('aria-current', 'date');
      showMonth();
    }
    const bar = el('i');
    bar.style.height = (100 * value / peak) + '%';
    link.append(bar, el('span', period.slice(0, 3)));
    chart.append(link);
  }
  return chart;
}

function rankings(label, rows, currency) {
  const table = el('table', '', 'subscription-rankings');
  const head = table.createTHead().insertRow();
  for (const name of [label, 'Est. monthly', 'Charged']) {
    const th = el('th', name);
    th.scope = 'col';
    head.append(th);
  }
  const body = table.createTBody();
  for (const entry of rows) {
    const row = body.insertRow();
    const name = el('th', entry.name);
    name.scope = 'row';
    row.append(name);
    const estimate = row.insertCell();
    if (entry.estimatedMonthly === null) estimate.textContent = '—';
    else estimate.append(amount(entry.estimatedMonthly, currency));
    row.insertCell().append(amount(entry.actualMonth, currency));
  }
  return table;
}

function render(data, target) {
  target.replaceChildren(metrics(data, false));
  if (data.unknownPlans) {
    target.append(el('p', 'Estimates exclude plans with an unknown billing frequency.', 'settings-notice'));
  }
  if (!data.activePlans && !data.months.some(row => row.amount)) {
    target.append(el('p', Object.keys(selected).length ? 'No subscriptions match these filters.' :
      'No labeled subscriptions in this period. Use Manage subscriptions to label recurring payments.', 'empty-inline'));
    return;
  }
  const heading = el('div', '', 'subscription-trend-heading');
  const readout = el('span', '', 'subscription-readout');
  heading.append(el('h2', 'Actual charges by month'), readout);
  target.append(heading, historyChart(data, readout));
  if (data.byCategory.length) {
    const ranks = el('div', '', 'subscription-splits');
    ranks.append(rankings('Category', data.byCategory, data.currency), rankings('Payee', data.byPayee, data.currency));
    target.append(ranks);
  }
}

function initFilters(form, choices, apply) {
  const pickers = [...form.querySelectorAll('[data-monthly-filter]')];
  for (const picker of pickers) {
    const key = picker.dataset.monthlyFilter;
    const empty = picker.querySelector('[data-monthly-filter-empty]');
    const values = new Set([...choices[key], ...(selected[key] || [])]);
    for (const value of values) {
      const label = el('label'), input = el('input');
      label.dataset.monthlyFilterOption = '';
      input.type = 'checkbox';
      input.name = key;
      input.value = value;
      input.checked = !selected[key] || selected[key].includes(value);
      label.append(input, el('span', value));
      empty.before(label);
    }
    empty.hidden = values.size > 0;
    for (const button of picker.querySelectorAll('button')) button.disabled = !values.size;
    if (selected[key]) picker.removeAttribute('data-monthly-filter-all');
    initMonthlyFilter(picker);
  }
  form.addEventListener('submit', event => {
    event.preventDefault();
    const filters = {};
    for (const picker of pickers) {
      picker.open = false;
      const options = [...picker.querySelectorAll('input[type=checkbox]')];
      const checked = options.filter(input => input.checked);
      if (checked.length < options.length) filters[picker.dataset.monthlyFilter] = checked.map(input => input.value);
    }
    apply(filters);
  });
  form.querySelector('[data-clear-subscriptions]').addEventListener('click', () => {
    for (const picker of pickers) {
      picker.open = false;
      picker.querySelector('[data-monthly-filter-select-all]').click();
    }
    apply({});
  });
  form.hidden = false;
}

export function initSubscriptionInsight(root) {
  const preview = root.querySelector('[data-subscription-preview]');
  const report = root.querySelector('[data-subscription-insight]');
  if (!report && !preview) {
    if (!root.querySelector('[data-subscriptions-mount]')) selected = {};
    return;
  }
  const {apiPrefix, workspace, currency, month, tagSelections, household, budgetId} = getContext();
  const key = JSON.stringify([apiPrefix, workspace, currency]);
  if (!report || key !== scope) selected = {};
  scope = key;
  const target = preview || report.querySelector('[data-subscription-results]');
  const status = preview || report.querySelector('[role=status]');
  const form = report?.querySelector('form');
  let request = 0;
  async function update(filters) {
    const serial = ++request;
    selected = filters;
    status.textContent = 'Loading subscription costs…';
    target.setAttribute('aria-busy', 'true');
    try {
      const query = {month, currency, preview:Boolean(preview), filters};
      if (report && tagSelections && Object.keys(tagSelections).length) query.tags = tagSelections;
      const result = household ? await api('/subscriptions/insight', query)
        : await api('/plugin-settings/subscriptions', {workspace, action:'insight', ...query});
      if (household && result.budgetId !== budgetId) throw new Error();
      const {data} = result;
      if (!target.isConnected || serial !== request) return;
      if (data?.month !== month || data.currency !== currency || data.report !== 'subscriptions') throw new Error();
      if (preview) {
        preview.replaceChildren(metrics(data, true));
        // Older optional installations supply the totals alone.
        if (data.months?.length === 6) preview.append(postedTrend(data));
      } else {
        if (form.hidden) initFilters(form, data.choices, update);
        render(data, target);
        status.textContent = 'As of ' + data.asOfDate;
      }
    } catch {
      if (!target.isConnected || serial !== request) return;
      target.replaceChildren();
      status.textContent = 'Subscription costs unavailable. Check the plugin and try again.';
      if (report) {
        const retry = el('button', 'Retry', 'text-link');
        retry.type = 'button';
        retry.addEventListener('click', () => update(filters));
        status.append(' ', retry);
      }
    } finally {
      if (serial === request) target.removeAttribute('aria-busy');
    }
  }
  void update(selected);
}

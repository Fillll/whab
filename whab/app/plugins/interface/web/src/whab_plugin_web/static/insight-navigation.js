/* Make reports usable immediately, then fill in the authoritative month totals
   while the same request finishes rendering charts in isolated workers. */
function displayMoney(value, currency, digits) {
  const unit = 10n ** BigInt(digits);
  const minor = BigInt(value);
  const whole = ((minor < 0 ? -minor : minor) + unit / 2n) / unit;
  const sign = minor < 0 && whole ? '-' : '';
  return sign + (currency === 'USD' ? '$' : currency + ' ') + whole.toLocaleString('en-US');
}

async function readGallery(body, showSummary) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let receivedSummary = false;
  try {
    while (true) {
      const {value, done} = await reader.read();
      buffer += decoder.decode(value, {stream: !done});
      let boundary;
      while ((boundary = buffer.indexOf('\n')) !== -1 || (done && buffer)) {
        const frame = JSON.parse(boundary === -1 ? buffer : buffer.slice(0, boundary));
        buffer = boundary === -1 ? '' : buffer.slice(boundary + 1);
        if (typeof frame.html === 'string' && receivedSummary) return frame.html;
        if (frame.fallback || !frame.month) throw new Error('Incomplete Insights response.');
        showSummary(frame);
        receivedSummary = true;
      }
      if (done) throw new Error('Incomplete Insights response.');
    }
  } finally {
    reader.releaseLock();
  }
}

export function beginInsights(target, current, context, monthToken) {
  const template = document.querySelector('template[data-insights-preview]');
  if (!template || !current) return null;
  const preview = template.content.firstElementChild.cloneNode(true);
  for (const link of preview.querySelectorAll('[data-preview-report]')) {
    const url = new URL(target);
    url.searchParams.set('insight_report', link.dataset.previewReport);
    if ('previewCurrent' in link.dataset) url.searchParams.set('overview_period', 'current');
    if (link.dataset.previewReport === 'payees') {
      url.pathname = url.pathname.replace(/\/insights\/[^/]+\//, '/insights/current-month/');
      url.search = '?insight_report=payees&payee_period=current';
    }
    link.href = url.href;
  }
  // A matching planner already owns these two totals. Refresh them from the
  // first frame, without retaining anything after the page is replaced.
  const planner = current.querySelector('.budget-planner')?.dataset;
  if (planner?.insightPeriod && planner.budgetId === context.budgetId && planner.workspace === context.workspace &&
      planner.currency === context.currency && (planner.month === monthToken ||
      (monthToken === 'current-month' && context.monthToken === monthToken && planner.month === context.month))) {
    preview.querySelector('[data-preview-period]').textContent = planner.insightPeriod;
    preview.querySelector('[data-preview-spent]').textContent = planner.insightSpent;
    preview.querySelector('[data-preview-income]').textContent = planner.insightIncome;
  }
  const breadcrumb = document.querySelector('.breadcrumb > span');
  const previous = breadcrumb?.textContent;
  const active = document.querySelector('.sidebar .nav-item.active');
  const insights = document.querySelector('.sidebar .nav-item[href*="/insights/"]');
  const wasCurrent = active?.getAttribute('aria-current');
  const position = {left: window.scrollX, top: window.scrollY, behavior: 'instant'};
  if (breadcrumb) breadcrumb.textContent = 'Insights';
  active?.classList.remove('active');
  active?.removeAttribute('aria-current');
  insights?.classList.add('active');
  insights?.setAttribute('aria-current', 'page');
  current.classList.add('is-awaiting-insights');
  current.after(preview);
  window.scrollTo({left: 0, top: 0, behavior: 'instant'});
  return {
    dispose() {
      current.classList.remove('is-awaiting-insights');
      preview.remove();
      if (breadcrumb) breadcrumb.textContent = previous;
      insights?.classList.remove('active');
      insights?.removeAttribute('aria-current');
      active?.classList.add('active');
      if (wasCurrent) active.setAttribute('aria-current', wasCurrent);
      window.scrollTo(position);
    },
    read(response) {
      if (response.headers.get('X-WHAB-Insights-Stream') !== '1') return response.text();
      return readGallery(response.body, summary => {
        if (!preview.isConnected) return;
        const {budgetId, workspace, uiGeneration, month, currency, digits} = summary;
        if (budgetId !== context.budgetId || workspace !== context.workspace || currency !== context.currency ||
            uiGeneration !== (context.uiGeneration ?? null) || !/^\d{4}-(0[1-9]|1[0-2])$/.test(month) ||
            (monthToken !== 'current-month' && month !== monthToken) ||
            !Number.isInteger(digits) || digits < 0 || digits > 4) throw new Error('Insights context changed.');
        const values = summary.trend;
        if (values?.length === 6 && values.every(Number.isSafeInteger)) {
          const low = Math.min(0, ...values);
          const range = Math.max(0, ...values) - low || 1;
          const chart = preview.querySelector('[data-preview-trend]');
          const points = values.map((value, index) => (5 + index * 48) + ',' + (55 - (value - low) * 50 / range));
          chart.querySelector('polyline').setAttribute('points', points.join(' '));
          chart.hidden = false;
        }
        const period = new Date(month + '-01T00:00:00Z').toLocaleDateString('en-US',
          {month: 'long', year: 'numeric', timeZone: 'UTC'});
        preview.querySelector('[data-preview-period]').textContent = period + ' · ' + currency;
        for (const name of ['spent', 'income']) {
          preview.querySelector('[data-preview-' + name + ']').textContent = displayMoney(summary[name], currency, digits);
        }
      });
    },
  };
}

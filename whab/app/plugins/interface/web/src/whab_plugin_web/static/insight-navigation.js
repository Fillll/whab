/* Make reports usable immediately, then fill in the authoritative month totals
   while the same request finishes rendering charts in isolated workers. */
function displayMoney(value, currency, digits) {
  const unit = 10n ** BigInt(digits);
  const minor = BigInt(value);
  const whole = ((minor < 0 ? -minor : minor) + unit / 2n) / unit;
  const sign = minor < 0 && whole ? '-' : '';
  return sign + (currency === 'USD' ? '$' : currency + ' ') + whole.toLocaleString('en-US');
}

export async function readGallery(body, showSummary) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let waiting = true;
  try {
    while (true) {
      const {value, done} = await reader.read();
      buffer += decoder.decode(value, {stream: !done});
      if (waiting && buffer.includes('\n')) {
        const boundary = buffer.indexOf('\n');
        showSummary(JSON.parse(buffer.slice(0, boundary)));
        buffer = buffer.slice(boundary + 1);
        waiting = false;
      }
      if (done) break;
    }
    const {html} = JSON.parse(buffer);
    if (waiting || typeof html !== 'string') throw new Error('Incomplete Insights response.');
    return html;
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
    link.href = url.href;
  }
  current.classList.add('is-awaiting-insights');
  current.after(preview);
  return {
    dispose() {
      current.classList.remove('is-awaiting-insights');
      preview.remove();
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

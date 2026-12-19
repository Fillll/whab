/* Property forms stay tied to the exact Accounts fragment that rendered them. */

export function proposal(form, budgetId, requestId, minorAmount) {
  const {propertyForm: action, propertyId, accountId, currency, periodId} = form.dataset;
  const params = {budgetId, requestId, currency: form.elements.currency?.value || currency};
  if (propertyId) Object.assign(params, {propertyId, accountId});
  if (periodId) params.periodId = periodId;
  const digits = Number(form.elements.currency?.selectedOptions[0].dataset.digits ?? form.dataset.digits);
  for (const input of form.elements) {
    if (!input.name || input.name === 'currency' || input.disabled) continue;
    const value = input.value.trim();
    if (['part','portion','detail'].includes(input.name)) continue;
    if (input.name === 'year') params.year = Number(value);
    else if (input.name === 'improvement') {
      if (input.checked) (params.improvements ??= []).push(value);
    } else if (input.name === 'noImprovements') {
      if (input.checked) {
        if (params.improvements?.length) throw new Error('Choose projects or confirm none, not both.');
        params.improvements = [];
      }
    } else if (input.dataset?.rate !== undefined) {
      if (value) params[input.name] = minorAmount(value,2);
    } else if (input.name === 'attachment') [params.target, params.targetId] = value.split(':');
    else if (input.name === 'pdf') params.filename = input.files[0].name;
    else if (input.name === 'mortgageId') params.mortgageId = value || null;
    else if (input.type === 'checkbox') params[input.name] = input.checked;
    else if (!value && action === 'edit') params[input.name] = null;
    else if (value) params[input.name] = input.hasAttribute('data-property-money') ? minorAmount(value, digits)
      : input.name === 'state' ? value.toUpperCase() : value;
  }
  if (action === 'payment_set') {
    if (!params.transactionId) throw new Error('Choose a transaction before reviewing this payment.');
    params.lines = [...form.querySelectorAll('.property-line')].map(line => {
      const label = line.querySelector('[name=detail]').value.trim();
      return {kind:line.querySelector('[name=part]').value,
        amount:minorAmount(line.querySelector('[name=portion]').value, digits), ...(label ? {label} : {})};
    });
  }
  return {action, parameters: params};
}

export function previewMessage(action, result, digits) {
  const home = result.proposed;
  const amount = value => new Intl.NumberFormat('en-US', {style: 'currency', currency: home.currency,
    minimumFractionDigits: digits, maximumFractionDigits: digits}).format(value / 10 ** digits);
  if (action === 'payment_set' && result.review) {
    const {transaction, allocation} = result.review;
    return 'Allocate ' + amount(allocation) + ' of ' + amount(Math.abs(transaction.amount)) + ' · ' +
      transaction.date + ' · ' + transaction.merchant + ' · ' + transaction.account + '. The register stays unchanged.';
  }
  if (action === 'worksheet_set') {
    const report = result.review;
    const value = n => n == null ? 'Unknown' : amount(n);
    return 'Replace the ' + report.year + ' worksheet? Rental result ' + value(report.rental.result) +
      ' · Adjusted basis ' + value(report.basis.adjusted) + ' · ' + report.missing.length + ' review items.';
  }
  if (action === 'worksheet_remove') return 'Remove the worksheet for this year and keep its history?';
  if (action === 'document_unlink') return 'Remove this PDF from the budget.';
  if (action === 'value') {
    const row = home.valuations.at(-1);
    const effect = row.delta ? 'Record one adjustment of ' + amount(row.delta) : 'No entry needed';
    return effect + '. New balance ' + amount(row.value) + '.';
  }
  if (action === 'create') return result.ledgerPayload
    ? 'Create ' + result.ledgerPayload.name + ' with an opening balance of ' + amount(result.ledgerPayload.balance) + '.'
    : 'Link this home to the selected account. Its balance stays unchanged.';
  return action === 'archive' ? 'This home will become read-only. The account stays open.'
    : 'The change is ready. Account balances will stay the same.';
}

export function initProperties(panel, {api, getContext, minorAmount, notify, navigate}) {
  const search = panel.querySelector('[data-home-search]');
  search?.addEventListener('input', () => {
    const term = search.value.trim().toLowerCase();
    let matches = 0;
    for (const card of panel.querySelectorAll('[data-property-card]')) {
      card.hidden = !card.querySelector('.property-card-copy').textContent.toLowerCase().includes(term);
      if (!card.hidden) {
        matches++;
        if (term && card.closest('details')) card.closest('details').open = true;
      }
    }
    panel.querySelector('[data-no-properties]').hidden = matches > 0;
  });
  const form = panel.querySelector('[data-property-form]');
  const sale = panel.querySelector('[data-property-sale]');
  const year = panel.querySelector('[data-property-year]');
  const editor = form || sale || year;
  if (!editor || editor.dataset.bound) return;
  editor.dataset.bound = 'true';
  const {budgetId, revision, portfolio} = panel.dataset;
  const {apiPrefix, householdSession} = getContext();
  const samePage = () => panel.isConnected && getContext().apiPrefix === apiPrefix &&
    getContext().budgetId === budgetId && getContext().householdSession === householdSession;
  if (year) {
    year.addEventListener('submit', async event => {
      event.preventDefault();
      if (!samePage()) return;
      const target = new URL(location.href);
      target.searchParams.set('property_year', year.elements.property_year.value);
      if (!await navigate(target) && samePage()) location.assign(target);
    });
    return;
  }
  if (sale) return saleCalculator(panel,sale,{api,budgetId,revision,samePage,minorAmount});
  const {accountId, currency, current, end} = form.elements;
  function updateFields() {
    if (accountId) {
      for (const group of form.querySelectorAll('[data-new-account]')) {
        group.hidden = group.querySelector('input').disabled = Boolean(accountId.value);
      }
      currency.disabled = Boolean(accountId.value);
      if (currency.disabled) currency.value = accountId.selectedOptions[0].dataset.code;
      for (const label of form.querySelectorAll('[data-money-code]')) label.textContent = currency.value;
    }
    if (end) end.disabled = current.checked;
    if (form.elements.noImprovements) {
      const chosen = form.querySelectorAll('[name=improvement]:checked');
      form.elements.noImprovements.disabled = chosen.length > 0;
      for (const box of form.querySelectorAll('[name=improvement]')) box.disabled = form.elements.noImprovements.checked;
    }
  }
  updateFields();
  const submit = form.querySelector('[type="submit"]');
  const message = form.querySelector('[data-property-preview]');
  const error = form.querySelector('.field-error');
  let reviewed = null, confirmation = null;
  function invalidate() {
    reviewed = confirmation = null;
    message.hidden = error.hidden = true;
    // Replacing even identical button text during blur cancels WebKit's pending click.
    if (submit.textContent !== 'Review change') submit.textContent = 'Review change';
    updateFields();
  }
  form.addEventListener('input', invalidate);
  form.addEventListener('change', invalidate);
  if (form.dataset.propertyForm === 'payment_set') {
    paymentPicker(form, {api, budgetId, revision, error, invalidate, samePage});
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!samePage() || form.dataset.busy) return;
    error.hidden = true;
    const saving = Boolean(reviewed);
    try {
      const draft = proposal(form, budgetId, reviewed?.parameters.requestId || crypto.randomUUID(), minorAmount);
      if (saving && JSON.stringify(draft) !== JSON.stringify(reviewed)) {
        invalidate();
        throw new Error('The form changed. Review it again.');
      }
      form.dataset.busy = 'true';
      form.inert = true;
      const parameters = confirmation ? {...draft.parameters, confirm:confirmation} : draft.parameters;
      const response = draft.action === 'document_attach'
        ? await uploadDocument(apiPrefix, form.elements.pdf.files[0], {parameters, revision, preview: !saving})
        : await api('/property', {...draft, parameters, revision, workspace: 'personal', preview: !saving});
      if (!samePage()) return;
      if (response.budgetId !== budgetId) throw new Error('Budget changed. Reload before continuing.');
      if (!saving) {
        const digits = Number(currency?.selectedOptions[0].dataset.digits ?? form.dataset.digits);
        message.textContent = draft.action === 'document_attach'
          ? 'Attach ' + draft.parameters.filename + ' to ' + form.elements.attachment.selectedOptions[0].textContent + '?'
          : previewMessage(draft.action, response.data, digits);
        if (response.data.ledgerOperation || ['value','payment_set','worksheet_set'].includes(draft.action)) message.dataset.privateContent = 'Amounts hidden. Show amounts to review the change.';
        message.hidden = false;
        reviewed = draft;
        confirmation = response.data.review?.confirm;
        submit.textContent = 'Confirm and save';
      } else {
        const target = new URL(form.dataset.reportUrl || portfolio, location.href);
        target.searchParams.set('properties', response.data.property.propertyId);
        if (form.dataset.returnActivity !== undefined) target.searchParams.set('property_action','activity');
        delete form.dataset.busy;
        notify('Property saved');
        if (!await navigate(target) && samePage()) location.assign(target);
      }
    } catch (failure) {
      error.textContent = failure.message + (saving ? ' Inspect this home before retrying. An unchanged retry keeps its request ID.' : '');
      error.hidden = false;
    } finally {
      delete form.dataset.busy;
      form.inert = false;
      if (samePage()) submit.focus();
    }
  });
}


async function uploadDocument(apiPrefix, file, info) {
  if (!file || !file.size || file.size > 5 * 1024 * 1024) throw new Error('Choose a PDF up to 5 MiB.');
  const header = btoa(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(info))));
  const response = await fetch(apiPrefix + '/property/evidence', {method:'PUT',
    headers:{'Content-Type':'application/pdf','X-WHAB-Property':header}, body:file});
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 403) window.dispatchEvent(new Event('whab:access-check'));
    throw new Error(result.error || result.detail || 'Could not attach the PDF.');
  }
  return result;
}

function updateProject(parts, project) {
  const rent = [...parts.querySelectorAll('[name=part]')].some(input => input.value === 'rent');
  if (rent) project.value = '';
  project.disabled = rent;
}

function paymentPicker(form, {api, budgetId, revision, error, invalidate, samePage}) {
  const parts = form.querySelector('[data-lines]');
  const add = form.querySelector('[data-add-part]');
  parts.addEventListener('change', updateLines);
  function updateLines() {
    updateProject(parts, form.elements.projectId);
    for (const remove of parts.querySelectorAll('[data-drop-part]')) remove.disabled = parts.children.length === 1;
    add.disabled = parts.children.length >= 32;
  }
  add.addEventListener('click', () => {
    const line = parts.firstElementChild.cloneNode(true);
    for (const input of line.querySelectorAll('input')) input.value = '';
    parts.append(line);
    updateLines();
    invalidate();
    line.querySelector('select').focus();
  });
  parts.addEventListener('click', event => {
    if (event.target.matches('[data-drop-part]') && parts.children.length > 1) {
      event.target.closest('.property-line').remove();
      updateLines();
      invalidate();
      add.focus();
    }
  });
  updateLines();
  const {propertyId, accountId, currency, digits} = form.dataset;
  const search = form.querySelector('[data-find-payments]');
  const more = form.querySelector('[data-more-payments]');
  const list = form.querySelector('[data-payment-options]');
  const status = form.querySelector('[data-found]');
  const picked = form.querySelector('[data-picked]');
  const format = value => new Intl.NumberFormat('en-US',{style:'currency',currency,
    minimumFractionDigits:Number(digits),maximumFractionDigits:Number(digits)}).format(value / 10 ** Number(digits));
  let parameters = null;
  async function find(append) {
    if (search.disabled || !samePage()) return;
    if (!append) {
      parameters = {propertyId, accountId};
      for (const input of form.querySelectorAll('[data-find]')) {
        const value = input.type === 'checkbox' ? input.checked : input.value.trim();
        if (value) parameters[input.dataset.find] = value;
      }
      list.replaceChildren();
    }
    search.disabled = more.disabled = true;
    more.hidden = error.hidden = true;
    status.textContent = 'Finding payments…';
    try {
      const reply = await api('/property/candidates',{budgetId,parameters:{...parameters,offset:list.children.length}});
      if (!samePage()) return;
      if (reply.budgetId !== budgetId || reply.revision !== revision) throw new Error('Budget changed. Reopen this home.');
      for (const row of reply.data.matches) {
        const option = document.createElement('button');
        option.className = 'property-candidate'; option.type = 'button';
        const copy = document.createElement('span'), value = document.createElement('strong');
        copy.textContent = [row.date,row.merchant,row.account,row.category,row.memo,...row.tags.map(t=>t.name)].filter(Boolean).join(' · ');
        value.dataset.privateAmount = '';
        value.textContent = (row.amount < 0 ? 'In ' : 'Out ') + format(Math.abs(row.amount)) +
          (row.allocated ? ' · ' + format(row.remaining) + ' left' : '');
        option.append(copy,value);
        option.addEventListener('click', () => {
          form.elements.transactionId.value = row.transactionId;
          picked.textContent = 'Selected · ' + copy.textContent;
          const amount = form.elements.amount;
          if (!form.elements.paymentId) amount.value = (row.remaining / 10 ** Number(digits)).toFixed(Number(digits));
          invalidate();
          list.replaceChildren(); more.hidden = true; status.textContent = '';
          amount.focus();
        });
        list.append(option);
      }
      status.textContent = list.children.length + ' of ' + reply.data.total + ' matches';
      more.hidden = list.children.length >= reply.data.total;
    } catch (failure) {
      error.textContent = failure.message; error.hidden = false; status.textContent = '';
    } finally {
      search.disabled = more.disabled = false;
    }
  }
  search.addEventListener('click', () => find(false));
  more.addEventListener('click', () => find(true));
  for (const input of form.querySelectorAll('[data-find]')) input.addEventListener('keydown', event => {
    if (event.key === 'Enter') {event.preventDefault(); find(false);}
  });
}

function saleParameters(form, minorAmount) {
  const {propertyId,accountId,digits,year} = form.dataset;
  const params = {propertyId,accountId,year:Number(year)};
  for (const input of form.elements) {
    if (!input.name || input.disabled || !input.value.trim()) continue;
    params[input.name] = input.hasAttribute('data-property-money') ? minorAmount(input.value,Number(digits)) : input.value;
  }
  return params;
}

function saleCalculator(panel, form, {api,budgetId,revision,samePage,minorAmount}) {
  const result = panel.querySelector('[data-sale-result]');
  const error = form.querySelector('.field-error');
  const {relief,nonqualifiedGain} = form.elements;
  const reset = () => {
    result.hidden = error.hidden = true;
    const full = relief.value === 'full';
    nonqualifiedGain.closest('label').hidden = nonqualifiedGain.disabled = !full;
    nonqualifiedGain.required = full;
    form.querySelector('[data-relief-note]').hidden = !full;
  };
  reset();
  form.addEventListener('input',reset);
  form.addEventListener('change',reset);
  form.addEventListener('submit',async event => {
    event.preventDefault();
    if (form.inert || !samePage()) return;
    reset();
    form.inert = true;
    try {
      const parameters = saleParameters(form,minorAmount);
      const response = await api('/property/sale',{budgetId,revision,parameters});
      if (!samePage()) return;
      if (response.budgetId !== budgetId || response.revision !== revision) throw new Error('Budget changed. Reopen this report.');
      const data = response.data;
      const digits = Number(form.dataset.digits);
      const format = new Intl.NumberFormat('en-US',{style:'currency',currency:form.dataset.currency,
        minimumFractionDigits:digits,maximumFractionDigits:digits});
      for (const label of result.querySelectorAll('[data-sale-amount]')) {
        const value = data[label.dataset.saleAmount];
        label.textContent = value == null ? 'Unknown' : format.format(value / 10 ** digits);
      }
      result.querySelector('[data-sale-days]').textContent = 'Recorded residence days in the last five years · ' + (data.ownerDays ?? 'Unknown');
      result.querySelector('[data-sale-review]').replaceChildren(...data.missing.map(item => {
        const li = document.createElement('li');
        li.textContent = item;
        return li;
      }));
      result.querySelector('[data-sale-limits]').textContent = data.guidance + '. ' + data.limits.join(' ');
      result.hidden = false;
      result.focus();
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    } finally {
      form.inert = false;
    }
  });
}

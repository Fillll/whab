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
    if (input.type === 'checkbox') params[input.name] = input.checked;
    else if (!value && action === 'edit') params[input.name] = null;
    else if (value) params[input.name] = input.hasAttribute('data-property-money') ? minorAmount(value, digits)
      : input.name === 'state' ? value.toUpperCase() : value;
  }
  return {action, parameters: params};
}

export function previewMessage(action, result, digits) {
  const home = result.proposed;
  const amount = value => new Intl.NumberFormat('en-US', {style: 'currency', currency: home.currency,
    minimumFractionDigits: digits, maximumFractionDigits: digits}).format(value / 10 ** digits);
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
  if (!form || form.dataset.bound) return;
  form.dataset.bound = 'true';
  const {budgetId, revision, portfolio} = panel.dataset;
  const {apiPrefix, householdSession} = getContext();
  const samePage = () => panel.isConnected && getContext().apiPrefix === apiPrefix &&
    getContext().budgetId === budgetId && getContext().householdSession === householdSession;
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
  }
  updateFields();
  const submit = form.querySelector('[type="submit"]');
  const message = form.querySelector('[data-property-preview]');
  const error = form.querySelector('.field-error');
  let reviewed = null;
  function invalidate() {
    reviewed = null;
    message.hidden = error.hidden = true;
    // Replacing even identical button text during blur cancels WebKit's pending click.
    if (submit.textContent !== 'Review change') submit.textContent = 'Review change';
    updateFields();
  }
  form.addEventListener('input', invalidate);
  form.addEventListener('change', invalidate);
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
      const response = await api('/property', {...draft, revision, workspace: 'personal', preview: !saving});
      if (!samePage()) return;
      if (response.budgetId !== budgetId) throw new Error('Budget changed. Reload before continuing.');
      if (!saving) {
        const digits = Number(currency?.selectedOptions[0].dataset.digits ?? form.dataset.digits);
        message.textContent = previewMessage(draft.action, response.data, digits);
        if (response.data.ledgerOperation || draft.action === 'value') message.dataset.privateContent = 'Amounts hidden. Show amounts to review the change.';
        message.hidden = false;
        reviewed = draft;
        submit.textContent = 'Confirm and save';
      } else {
        const target = new URL(portfolio, location.href);
        target.searchParams.set('properties', response.data.property.propertyId);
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

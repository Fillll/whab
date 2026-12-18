/* Tracked asset values. The provider key is sent once and never kept in the page. */
import {element, field, option} from './ai-credentials-settings.js';
import {api, getContext, notify} from './client.js';
import {isSettingsPageOpen} from './settings-navigation.js';

const NAMES = {'home-value': 'Home value'};
const request = (pluginId, action, values = {}) =>
  api(`/plugin-settings/${pluginId}`, {workspace: getContext().workspace, action, ...values});

function dollars(cents) {
  const digits = cents % 100 ? 2 : 0;
  return new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD', minimumFractionDigits: digits, maximumFractionDigits: digits}).format(cents / 100);
}
function day(value) {
  return new Intl.DateTimeFormat('en-US', {dateStyle: 'medium', timeZone: 'UTC'}).format(new Date(`${value}T00:00:00Z`));
}
function cents(text) {
  const match = text.trim().match(/^\$?(\d+|\d{1,3}(?:,\d{3})+)(?:\.(\d{1,2}))?$/);
  const value = match ? Number(match[1].replaceAll(',', '') + (match[2] || '').padEnd(2, '0')) : 0;
  if (!Number.isSafeInteger(value) || value <= 0) throw new Error('Enter a value above zero, such as 405,000.');
  return value;
}
function amount(tag, text) {
  const node = element(tag, text); node.dataset.privateAmount = ''; return node;
}
const range = ({low, high}) => low === null || high === null ? '' : `${dollars(low)} to ${dollars(high)}`;

export async function initAssetValue(dialog, content, pluginId, onRecorded = () => {}) {
  const note = dialog.querySelector('[data-plugin-settings-status]');
  const error = dialog.querySelector('[data-plugin-settings-error]');
  const readOnly = dialog.dataset.pluginReadOnly === 'true';
  let busy = false, data = await request(pluginId, 'status');
  if (!isSettingsPageOpen(dialog)) return;
  content.className = 'plugin-settings llm-settings asset-value';
  content.dataset.privateCurrency = 'USD';
  if (getContext().workspace === 'demo') {
    content.replaceChildren(element('p', "Home value isn't available in the sample budget.", 'settings-notice'));
    return;
  }
  const controls = () => content.querySelectorAll('input,select,button');
  const lock = value => { for (const node of controls()) node.disabled = value || readOnly; };

  async function act(action, values, waiting, done) {
    if (busy || readOnly) return;
    busy = true; error.hidden = true; note.textContent = waiting; lock(true);
    try {
      const before = data.account?.id;
      data = await request(pluginId, action, typeof values === 'function' ? values() : values);
      if (data.changed || (data.account && data.account.id !== before)) onRecorded();
      render(); note.textContent = done(data);
    } catch (failure) {
      if (action === 'update') { data = await request(pluginId, 'status').catch(() => data); render(); }
      note.textContent = ''; error.textContent = failure.message; error.hidden = false;
      error.scrollIntoView({block: 'nearest'});
    } finally { busy = false; lock(false); }
  }
  function button(label, action, style = 'secondary') {
    const node = element('button', label, `button ${style}`); node.type = 'button';
    node.addEventListener('click', action); return node;
  }
  function form(name, submit) {
    const node = element('form', '', 'llm-profile-form'); node.dataset.form = name; node.noValidate = true;
    node.addEventListener('submit', event => { event.preventDefault(); submit(); }); return node;
  }
  const result = value => value.pending ? 'New estimate received. Nothing changes until you choose.' : value.changed ? 'Value updated.' : 'No change in value.';

  function valueSection() {
    const section = element('section'), facts = element('dl', '', 'plugin-settings-insights');
    const current = element('div'); current.append(element('dt', 'Current value'));
    current.append(data.value === null ? element('dd', 'No value yet') : amount('dd', dollars(data.value)));
    const dated = data.enteredOn ? `Entered by you ${day(data.enteredOn)}` : data.lookedUpOn && data.value !== null ? `Last lookup ${day(data.lookedUpOn)}` : '';
    if (dated) current.append(element('p', dated));
    facts.append(current);
    if (range(data)) {
      const likely = element('div'); likely.append(element('dt', 'Likely range'), amount('dd', range(data))); facts.append(likely);
    }
    section.append(facts);
    if (data.pending) section.append(pendingChoice());
    const actions = element('div', '', 'llm-profile-actions');
    if (data.enabled) actions.append(button('Update value', () => act('update', {}, 'Looking up the value…', result), data.pending ? 'secondary' : 'primary'));
    section.append(actions);
    if (data.hasKey) actions.append(button('Turn off lookups', () => askToTurnOff(actions)));
    section.append(...lookupNotes());
    const typed = form('value', () => act('enter-value', () => ({value: cents(input.value)}), 'Saving…', result));
    const input = field(typed, 'Enter a value yourself (US dollars)', 'value'); input.inputMode = 'decimal'; input.autocomplete = 'off';
    const save = element('button', 'Save value', 'button secondary'); save.type = 'submit'; typed.append(save);
    section.append(typed);
    return section;
  }
  function lookupNotes() {
    const notes = [], failure = data.lookupFailure;
    if (failure) notes.push(element('p', `Lookup failed ${day(failure.on)}. ${failure.message}${failure.stopped ? ' Automatic lookups are paused until you save the details again or a lookup works.' : ''}`, 'settings-notice'));
    if (data.enabled) notes.push(element('p', `${data.lookupsThisMonth} of ${data.lookupLimit} lookups used this month.`, 'settings-notice'));
    return notes;
  }
  function pendingChoice() {
    const shown = data.pending.value;
    const saved = value => value.pending ? 'A newer estimate arrived. Check it before you choose.' : value.value === shown ? 'Value saved.' : 'That estimate is no longer waiting. Nothing changed.';
    const choice = element('div', '', 'asset-value-pending'), sentence = element('p');
    sentence.append(element('span', 'RentCast estimates '), amount('strong', dollars(data.pending.value)));
    if (range(data.pending)) sentence.append(element('span', ', likely '), amount('span', range(data.pending)));
    const change = data.pending.value - data.value;
    if (data.value === null) sentence.append(element('span', '. Use it as the value?'));
    else if (!change) sentence.append(element('span', ', the same as the current value.'));
    else sentence.append(element('span', '. That is '), amount('span', dollars(Math.abs(change))), element('span', `${change > 0 ? ' more' : ' less'} than the current value.`));
    const actions = element('div', '', 'llm-profile-actions');
    actions.append(button('Use this value', () => act('confirm', {value: shown}, 'Saving…', saved), 'primary'),
      button(data.value === null ? 'Not now' : 'Keep current value', () => act('discard', {}, 'Saving…', () => 'Estimate dismissed.')));
    choice.append(sentence, actions); return choice;
  }
  function askToTurnOff(actions) {
    const keep = button('Keep lookups on', render);
    actions.replaceChildren(
      element('p', 'This removes the address and key from this computer. Your account, its value and its history stay.', 'settings-notice'),
      button('Turn off and remove details', () => act('turn-off', {}, 'Turning off…', () => 'Lookups are off.')), keep);
    keep.focus();
  }
  function detailsForm() {
    const node = form('details', () => {
      const apiKey = key.value.trim() || null; key.value = '';
      void act('configure', {accountId: account.value || null, accountName: account.value ? null : name.value.trim(), address: address.value, apiKey},
        'Saving…', value => value.enabled ? 'Saved. Choose Update value to look it up.' : 'Saved.');
    });
    const account = field(node, 'Account', 'account', 'select');
    for (const row of data.accounts) option(account, row.id, row.name);
    option(account, '', 'New Home account'); account.value = data.account?.id || data.accounts[0]?.id || '';
    const named = element('div'); named.dataset.newAccount = ''; node.append(named);
    const name = field(named, 'New account name', 'accountName'); name.maxLength = 200; name.autocomplete = 'off';
    const toggle = () => { named.hidden = account.value !== ''; }; account.addEventListener('change', toggle); toggle();
    const address = field(node, 'Address (street, city, state, ZIP code)', 'address'); address.maxLength = 300; address.autocomplete = 'off'; address.value = data.address;
    const key = field(node, data.hasKey ? 'RentCast key (saved; enter a new one to replace it)' : 'RentCast key', 'apiKey', 'password');
    key.autocomplete = 'new-password'; key.maxLength = 200;
    node.append(element('p', 'Sent to RentCast for each lookup. Stored on this computer, not encrypted. Leave both blank to enter values yourself.', 'settings-notice'));
    const save = element('button', 'Save details', `button ${data.enabled ? 'secondary' : 'primary'}`); save.type = 'submit'; node.append(save);
    return node;
  }
  function render() {
    const parts = data.account ? [valueSection()] : [element('p', "Track a home's value in your net worth. Use your own RentCast key, or enter the value yourself.", 'settings-notice')];
    if (data.enabled) {
      const more = element('details', '', 'llm-disclosure'); more.append(element('summary', 'Account, address and key'), detailsForm()); parts.push(more);
    } else parts.push(detailsForm());
    if (!data.account && data.hasKey) {
      const actions = element('div', '', 'llm-profile-actions');
      actions.append(button('Turn off lookups', () => askToTurnOff(actions))); parts.push(actions);
    }
    content.replaceChildren(...parts); lock(false);
  }
  render();
}

/* Ask once when the budget opens. The plugin decides whether a lookup is due. */
export async function refreshIfDue(pluginId) {
  const page = document.querySelector(`[data-plugin-id="${pluginId}"][data-plugin-active="true"]`);
  const {workspace, household} = getContext();
  if (!page || page.dataset.pluginReadOnly === 'true' || household || workspace !== 'personal') return;
  try {
    const data = await request(pluginId, 'refresh-due'), name = NAMES[pluginId], place = `Settings → Plugins → ${name}`;
    if (data.changed) notify(`${name} updated. Reload to see it.`);
    else if (data.pending) notify(`A new ${name.toLowerCase()} estimate is waiting. Check it in ${place}.`);
    else if (data.enabled && data.lookupFailure?.stopped) notify(`${name} lookups are paused. Check the details in ${place}.`);
  } catch { /* The last value stays, and the settings page shows why a lookup failed. */ }
}

const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');

class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.listeners = {}; this.dataset = {}; this.value = ''; this.disabled = false; this.hidden = false; this.textContent = ''; this.className = ''; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  addEventListener(event, handler) { (this.listeners[event] ||= []).push(handler); }
  setAttribute(name, value) { this[name] = value; }
  all() { return this.children.flatMap(child => [child, ...child.all()]); }
  querySelectorAll(selector) { return this.all().filter(child => selector.split(',').includes(child.tag)); }
  scrollIntoView(options) { this.scrolled = options; }
  focus() { globalThis.document.activeElement = this; }
  emit(event) { for (const handler of this.listeners[event] || []) handler({preventDefault() {}}); }
}
const settle = async () => { for (let i = 0; i < 10; i++) await new Promise(done => setImmediate(done)); };
const READY = {enabled: true, account: {id: 'home', name: 'Example house'}, accounts: [{id: 'home', name: 'Example house'}],
  address: '12 Example St, Springfield, IL 62701', hasKey: true, value: 40500000, low: 37200000, high: 43800000,
  lookedUpOn: '2026-12-17', enteredOn: null, pending: null, lookupsThisMonth: 1, lookupLimit: 10, lookupFailure: null, changed: false};
const EMPTY = {...READY, enabled: false, account: null, accounts: [], address: '', hasKey: false, value: null, low: null, high: null, lookedUpOn: null, lookupsThisMonth: 0};

async function load(reply, {workspace = 'personal', household = false, pages = []} = {}) {
  const requests = [], notices = [];
  const api = async (path, body) => { requests.push({path, ...body}); return reply(body); };
  globalThis.__assetValue = {api, notify: text => notices.push(text), getContext: () => ({workspace, household}), isSettingsPageOpen: value => value.open};
  globalThis.document = {createElement: tag => new Element(tag), activeElement: null, querySelector: () => pages[0] || null};
  const source = readFileSync(resolve(__dirname, '../src/whab_plugin_web/static/asset-value-settings.js'), 'utf8')
    .replace(/import .* from '.\/ai-credentials-settings.js';/, `
      const element = (tag, value = '', className = '') => { const node = document.createElement(tag); node.textContent = value; node.className = className; return node; };
      const field = (parent, label, name, type = 'text') => { const input = document.createElement(type === 'select' ? 'select' : 'input'); input.type = type; input.name = name; const wrapper = element('label', label); wrapper.append(input); parent.append(wrapper); return input; };
      const option = (select, value, label) => { const item = element('option', label); item.value = value; select.append(item); };`)
    .replace(/import .* from '.\/client.js';/, 'const {api, getContext, notify} = globalThis.__assetValue;')
    .replace(/import .* from '.\/settings-navigation.js';/, 'const {isSettingsPageOpen} = globalThis.__assetValue;');
  const module = await import(`data:text/javascript;base64,${Buffer.from(source + `\n// ${Math.random()}`).toString('base64')}`);
  return {module, requests, notices};
}

async function fixture(status, {readOnly = false, replies = {}, workspace} = {}) {
  const content = new Element('section'), note = new Element('p'), error = new Element('p'), dialog = new Element('article');
  error.hidden = true; dialog.open = true; dialog.dataset.pluginReadOnly = String(readOnly);
  dialog.querySelector = selector => selector.includes('error') ? error : note;
  const held = {};
  const {module, requests} = await load(async body => {
    const next = replies[body.action];
    if (next instanceof Error) throw next;
    if (next === 'hold') await new Promise(done => { held[body.action] = done; });
    return next && next !== 'hold' ? next : status;
  }, {workspace});
  let recorded = 0;
  await module.initAssetValue(dialog, content, 'home-value', () => { recorded++; });
  const controls = () => content.querySelectorAll('input,select,button');
  const text = () => content.all().filter(node => !node.hidden).map(node => node.textContent).join('\n');
  return {content, dialog, note, error, requests, held, controls, text, recorded: () => recorded,
    field: name => controls().find(node => node.name === name),
    button: label => controls().find(node => node.textContent === label),
    async press(label) { const node = this.button(label); assert(node, `no button: ${label}`); assert(!node.disabled, `disabled: ${label}`); node.emit('click'); await settle(); },
    async submit(name) { content.all().find(node => node.tag === 'form' && node.dataset.form === name).emit('submit'); await settle(); }};
}

test('shows the value, range and dates, and marks amounts private', async () => {
  const ui = await fixture(READY);
  assert.match(ui.text(), /\$405,000/);
  assert.match(ui.text(), /\$372,000 to \$438,000/);
  assert.match(ui.text(), /Last lookup Dec 17, 2026/);
  assert.match(ui.text(), /Sent to RentCast for each lookup\. Stored on this computer, not encrypted\./);
  const amounts = ui.content.all().filter(node => /\$\d/.test(node.textContent));
  assert(amounts.length >= 2 && amounts.every(node => 'privateAmount' in node.dataset));
});

test('a typed value says so, and a home without a value says that', async () => {
  assert.match((await fixture({...READY, low: null, high: null, enteredOn: '2026-12-20'})).text(), /Entered by you Dec 20, 2026/);
  assert.match((await fixture({...READY, value: null, low: null, high: null, lookedUpOn: null})).text(), /No value yet/);
});

test('setup sends the details once, then clears the key and never fills it in', async () => {
  const ui = await fixture(EMPTY, {replies: {configure: {...READY, value: null, low: null, high: null, lookedUpOn: null}}});
  assert.equal(ui.button('Update value'), undefined);
  assert.equal(ui.field('account').value, '');
  ui.field('accountName').value = ' Example house ';
  ui.field('address').value = READY.address;
  const key = ui.field('apiKey');
  assert.equal(key.type, 'password'); assert.equal(key.autocomplete, 'new-password');
  key.value = 'fictional-key';
  await ui.submit('details');
  assert.deepEqual(ui.requests.at(-1), {path: '/plugin-settings/home-value', workspace: 'personal', action: 'configure',
    accountId: null, accountName: 'Example house', address: READY.address, apiKey: 'fictional-key'});
  assert.equal(key.value, ''); assert.equal(ui.field('apiKey').value, '');
  assert.match(ui.note.textContent, /Saved/);
  assert(ui.button('Update value'));
});

test('an existing account and key are kept unless changed', async () => {
  const ui = await fixture(READY);
  assert.equal(ui.field('account').value, 'home');
  const named = ui.content.all().find(node => 'newAccount' in node.dataset);
  assert.equal(named.hidden, true);
  ui.field('account').value = ''; ui.field('account').emit('change');
  assert.equal(named.hidden, false);
  ui.field('account').value = 'home'; ui.field('account').emit('change');
  await ui.submit('details');
  const sent = ui.requests.at(-1);
  assert.equal(sent.accountId, 'home'); assert.equal(sent.accountName, null); assert.equal(sent.apiKey, null);
});

test('a failed save keeps the typed details but not the key', async () => {
  const ui = await fixture(EMPTY, {replies: {configure: new Error('Name the new account.')}});
  ui.field('address').value = READY.address; ui.field('apiKey').value = 'fictional-key';
  await ui.submit('details');
  assert.equal(ui.error.textContent, 'Name the new account.'); assert.equal(ui.error.hidden, false);
  assert.equal(ui.field('address').value, READY.address); assert.equal(ui.field('apiKey').value, '');
});

test('a waiting estimate offers both choices and hides nothing about the current value', async () => {
  const pending = {...READY, pending: {value: 90000000, low: 85000000, high: 95000000}};
  for (const [label, action] of [['Use this value', 'confirm'], ['Keep current value', 'discard']]) {
    const ui = await fixture(pending, {replies: {confirm: {...READY, value: 90000000, changed: true}, discard: READY}});
    assert.match(ui.text(), /\$900,000/); assert.match(ui.text(), /\$405,000/);
    assert.match(ui.text(), /\$495,000\n more than the current value/);
    await ui.press(label);
    assert.equal(ui.requests.at(-1).action, action);
    if (action === 'confirm') { assert.equal(ui.requests.at(-1).value, 90000000); assert.equal(ui.note.textContent, 'Value saved.'); }
    assert.equal(ui.button('Use this value'), undefined);
  }
  const lower = await fixture({...READY, pending: {value: 20000000, low: null, high: null}});
  assert.match(lower.text(), /\$205,000/); assert.match(lower.text(), /less than the current value/);
  const same = await fixture({...READY, pending: {value: 40500000, low: null, high: null}});
  assert.match(same.text(), /the same as the current value/);
  const first = await fixture({...pending, value: null});
  assert(first.button('Not now')); assert.equal(first.button('Keep current value'), undefined);
});

test('a newer or withdrawn estimate is never reported as saved', async () => {
  const pending = {...READY, pending: {value: 60000000, low: null, high: null}};
  const newer = await fixture(pending, {replies: {confirm: {...READY, pending: {value: 90000000, low: null, high: null}}}});
  await newer.press('Use this value');
  assert.match(newer.note.textContent, /newer estimate/); assert.match(newer.text(), /\$900,000/);
  const gone = await fixture(pending, {replies: {confirm: READY}});
  await gone.press('Use this value');
  assert.match(gone.note.textContent, /no longer waiting/);
});

test('the page behind is refreshed only after the ledger changed', async () => {
  const ui = await fixture(READY, {replies: {update: READY, 'enter-value': {...READY, value: 42000000, changed: true}}});
  await ui.press('Update value'); assert.equal(ui.recorded(), 0);
  ui.field('value').value = '420,000'; await ui.submit('value'); assert.equal(ui.recorded(), 1);
  const created = await fixture(EMPTY, {replies: {configure: READY}});
  await created.submit('details'); assert.equal(created.recorded(), 1);
});

test('the last failed lookup and the month\'s count stay visible', async () => {
  const ui = await fixture({...READY, lookupsThisMonth: 3, lookupFailure: {on: '2026-12-20', message: 'RentCast refused the key.', stopped: true}});
  assert.match(ui.text(), /Lookup failed Dec 20, 2026\. RentCast refused the key\./);
  assert.match(ui.text(), /Automatic lookups are paused until you save the details again or a lookup works\./);
  assert.match(ui.text(), /3 of 10 lookups used this month/);
  const brief = await fixture({...READY, lookupFailure: {on: '2026-12-20', message: 'RentCast could not be reached.', stopped: false}});
  assert.doesNotMatch(brief.text(), /paused/);
  assert.doesNotMatch((await fixture(READY)).text(), /Lookup failed/);
});

test('a saved key can be removed after its account is archived', async () => {
  const ui = await fixture({...READY, enabled: false, account: null, accounts: []}, {replies: {'turn-off': EMPTY}});
  await ui.press('Turn off lookups'); await ui.press('Turn off and remove details');
  assert.equal(ui.requests.at(-1).action, 'turn-off');
  assert.equal(ui.button('Turn off lookups'), undefined);
});

test('a failed lookup shows the message and keeps the last value on screen', async () => {
  const ui = await fixture(READY, {replies: {update: new Error('RentCast could not be reached. The last value was kept.')}});
  await ui.press('Update value');
  assert.equal(ui.error.textContent, 'RentCast could not be reached. The last value was kept.');
  assert.equal(ui.error.hidden, false); assert.equal(ui.note.textContent, '');
  assert.deepEqual(ui.error.scrolled, {block: 'nearest'});
  assert.match(ui.text(), /\$405,000/); assert.equal(ui.button('Update value').disabled, false);
});

test('a failed lookup updates the count and reason right away', async () => {
  const replies = {update: new Error('RentCast refused the key.')};
  const ui = await fixture(READY, {replies});
  replies.status = {...READY, lookupsThisMonth: 2, lookupFailure: {on: '2026-12-17', message: 'RentCast refused the key.', stopped: true}};
  await ui.press('Update value');
  assert.match(ui.text(), /2 of 10 lookups/); assert.match(ui.text(), /paused/);
  assert.equal(ui.error.textContent, 'RentCast refused the key.');
  replies.status = new Error('offline');
  await ui.press('Update value');
  assert.match(ui.text(), /2 of 10 lookups/); assert.equal(ui.error.textContent, 'RentCast refused the key.');
});

test('controls are off while a lookup runs, so it is sent once', async () => {
  const ui = await fixture(READY, {replies: {update: 'hold'}});
  ui.button('Update value').emit('click'); await settle();
  assert(ui.controls().every(node => node.disabled));
  assert.match(ui.note.textContent, /Looking up/);
  ui.button('Update value').emit('click'); await settle();
  assert.equal(ui.requests.filter(row => row.action === 'update').length, 1);
  ui.held.update(); await settle();
  assert.equal(ui.button('Update value').disabled, false);
  assert.match(ui.note.textContent, /No change/);
});

test('read-only budgets can look but not act', async () => {
  const ui = await fixture(READY, {readOnly: true});
  assert(ui.controls().every(node => node.disabled));
  ui.button('Update value').emit('click'); await settle();
  assert.deepEqual(ui.requests.map(row => row.action), ['status']);
});

test('the sample budget explains itself and offers no controls', async () => {
  const ui = await fixture(EMPTY, {workspace: 'demo'});
  assert.deepEqual(ui.controls(), []); assert.match(ui.text(), /sample budget/);
});

test('turning off asks first', async () => {
  const ui = await fixture(READY, {replies: {'turn-off': {...READY, enabled: false, hasKey: false, address: ''}}});
  await ui.press('Turn off lookups');
  assert.equal(ui.requests.at(-1).action, 'status');
  assert.match(ui.text(), /Your account, its value and its history stay/);
  await ui.press('Keep lookups on');
  assert.equal(ui.button('Keep lookups on'), undefined);
  await ui.press('Turn off lookups'); await ui.press('Turn off and remove details');
  assert.equal(ui.requests.at(-1).action, 'turn-off');
  assert.equal(ui.button('Update value'), undefined);
});

test('typed values become exact cents', async () => {
  for (const [typed, cents] of [['420000', 42000000], ['$420,000.50', 42000050], [' 1,234.5 ', 123450], ['0.29', 29]]) {
    const ui = await fixture(READY);
    ui.field('value').value = typed; await ui.submit('value');
    assert.equal(ui.requests.at(-1).action, 'enter-value'); assert.equal(ui.requests.at(-1).value, cents);
  }
  for (const typed of ['', 'abc', '-5', '0', '1.234', '1e6', '99999999999999999']) {
    const ui = await fixture(READY);
    ui.field('value').value = typed; await ui.submit('value');
    assert.deepEqual(ui.requests.map(row => row.action), ['status'], typed);
    assert.equal(ui.error.hidden, false);
  }
});

test('a page closed while loading is left alone', async () => {
  const content = new Element('section'), dialog = new Element('article'); dialog.open = false; dialog.querySelector = () => new Element('p');
  const {module} = await load(async () => READY);
  await module.initAssetValue(dialog, content, 'home-value');
  assert.equal(content.children.length, 0);
});

test('opening the budget asks once and mentions what needs attention', async () => {
  for (const changed of [true, false]) {
    const {module, requests, notices} = await load(async () => ({...READY, changed}), {pages: [new Element('article')]});
    await module.refreshIfDue('home-value');
    assert.deepEqual(requests, [{path: '/plugin-settings/home-value', workspace: 'personal', action: 'refresh-due'}]);
    assert.deepEqual(notices, changed ? ['Home value updated. Reload to see it.'] : []);
  }
  const failure = {on: '2026-12-20', message: 'RentCast refused the key.', stopped: true};
  for (const [reply, notice] of [
    [{pending: {value: 1, low: null, high: null}}, 'A new home value estimate is waiting. Check it in Settings → Plugins → Home value.'],
    [{lookupFailure: failure}, 'Home value lookups are paused. Check the details in Settings → Plugins → Home value.'],
    [{lookupFailure: {...failure, stopped: false}}, null],
    [{enabled: false, lookupFailure: failure}, null],
  ]) {
    const {module, notices} = await load(async () => ({...READY, ...reply}), {pages: [new Element('article')]});
    await module.refreshIfDue('home-value');
    assert.deepEqual(notices, notice ? [notice] : []);
  }
});

test('an automatic lookup is quiet on failure and skipped where it does not apply', async () => {
  const failed = await load(async () => { throw new Error('offline'); }, {pages: [new Element('article')]});
  await failed.module.refreshIfDue('home-value');
  assert.deepEqual(failed.notices, []);
  const readOnly = new Element('article'); readOnly.dataset.pluginReadOnly = 'true';
  for (const options of [{pages: []}, {workspace: 'demo', pages: [new Element('article')]}, {household: true, pages: [new Element('article')]}, {pages: [readOnly]}]) {
    const skipped = await load(async () => READY, options);
    await skipped.module.refreshIfDue('home-value');
    assert.deepEqual(skipped.requests, []);
  }
});

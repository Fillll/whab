const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../src/whab_plugin_web/static/household-setup.js'), 'utf8')
  .replace(/^import .*;$/m, '').replace('export function', 'function');
const reference = 'ABCD-EFGH-JKLM';
const approval = {name: 'Fern', budget: 'Garden', role: 'owner'};

function tab(storage = new Map()) {
  const controls = {}, events = {}, requests = [], prompts = [];
  const element = id => controls[id] ??= {
    hidden: ['pairing', 'approval', 'cancel', 'prove'].includes(id),
    style: {}, isConnected: true, checked: false, value: '', textContent: '',
    addEventListener(name, callback) {this[name] = callback;},
    focus() {}, select() {this.selected = true;}, reset() {},
    querySelector() {return this;},
  };
  const document = {getElementById: element, addEventListener(name, callback) {events[name] = callback;}};
  const context = vm.createContext({
    document, window: {...document, PublicKeyCredential: class {}}, navigator: {credentials: {}},
    BroadcastChannel: class {constructor() {events.channel = this;}},
    location: {reload() {events.reloaded = true;}},
    sessionStorage: {setItem: (k,v) => storage.set(k,v), removeItem: k => storage.delete(k), getItem: k => storage.get(k)},
    setInterval(fn) {events.tick = fn;}, clearInterval() {},
    async access(route, body) {
      requests.push({route, body: JSON.parse(JSON.stringify(body))});
      if (route === 'setup/request') return {reference, seconds: 600};
      if (route === 'setup/review') return {approval};
      if (route === 'setup/confirm') return {create: true};
      if (route === 'setup/cancel') return {canceled: true};
      assert.fail('Unexpected browser operation');
    },
  });
  vm.runInContext(source, context);
  const flow = context.setupRequests({run: fn => fn, promptFor: (...args) => prompts.push(args)});
  flow.resume();
  return {flow, storage, events, element, requests, prompts, click: name => element(name).click()};
}

test('only the shareable reference and timing survive reload, with fresh consent required', async () => {
  const first = tab();
  await first.click('request');
  await first.click('copy');
  assert(first.element('reference').selected);
  await first.click('review');
  assert.equal(first.element('recipient').textContent, 'Fern');
  const saved = JSON.parse([...first.storage.values()][0]);
  assert.deepEqual(Object.keys(saved).sort(), ['deadline', 'reference', 'started']);
  assert.equal(saved.reference, reference);
  first.events.pagehide();
  assert.equal(first.element('recipient').textContent, '');
  const second = tab(first.storage);
  assert.equal(second.element('reference').value, reference);
  assert(second.element('approval').hidden);
  assert.equal(second.requests.length, 0);
  await second.click('review');
  assert.equal(second.prompts.length, 0);
  assert.equal(second.element('trust-setup').checked, false);
  second.element('trust-setup').checked = true;
  await second.click('confirm');
  assert.deepEqual(second.requests.at(-1), {route: 'setup/confirm', body: {reference, ...approval, remember: true}});
  assert.equal(second.prompts[0][1], 'Create passkey');
  const interrupted = tab(second.storage);
  assert.equal(interrupted.flow.active(), false);
  assert.equal(interrupted.storage.size, 0);
  assert.match(interrupted.element('status').textContent, /interrupted/);
});

test('cancel, a changed browser session and expired tab state remove the pending scope', async () => {
  const t = tab();
  await t.click('request');
  await t.click('review');
  await t.click('cancel');
  assert.deepEqual(t.requests.at(-1), {route: 'setup/cancel', body: {reference}});
  assert.equal(t.storage.size, 0);
  assert.equal(t.element('approved-budget').textContent, '');
  await t.click('request');
  t.events.channel.onmessage();
  assert(t.events.reloaded);
  assert.equal(t.flow.active(), false);
  const storage = new Map([['whab.pending-setup', JSON.stringify({reference, deadline: 1})]]);
  assert(!tab(storage).flow.active());
  assert.equal(storage.size, 0);
});

test('sign-out can detach the page before WebKit sends pagehide', () => {
  const t = tab();
  t.element('pairing').isConnected = false;
  Object.defineProperty(t.element('start'), 'hidden', {set() {assert.fail('Detached sign-in page');}});
  t.events.pagehide();
});

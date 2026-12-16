const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../src/whab_plugin_web/static/household-auth.js'), 'utf8');
const ready = import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);

test('WebAuthn JSON options restore every binary field for Safari and Chrome', async () => {
  const {publicKeyOptions} = await ready;
  const input = {challenge:'-_8', user:{id:'AQI', name:'Pine'}, allowCredentials:[{id:'_w',type:'public-key'}],
    excludeCredentials:[{id:'AA'}], userVerification:'required', rpId:'example.test'};
  const result = publicKeyOptions(input);
  assert.deepEqual([...result.challenge], [251, 255]);
  assert.deepEqual([...result.user.id], [1,2]);
  assert.deepEqual([...result.allowCredentials[0].id], [255]);
  assert.deepEqual([...result.excludeCredentials[0].id], [0]);
  assert.equal(result.userVerification,'required');
  assert.equal(input.user.id,'AQI');
  assert.equal(publicKeyOptions({challenge:'AQ'}).allowCredentials, undefined);
});

test('only public assertion or attestation fields go back to the same origin', async () => {
  const {publicKeyReply} = await ready;
  const bytes = Uint8Array.of(251,255).buffer;
  const common = {id:'-_8', type:'public-key', rawId:bytes};
  assert.deepEqual(publicKeyReply({...common,response:{clientDataJSON:bytes,authenticatorData:bytes,
    signature:bytes,userHandle:null,extra:'not returned'}}), {...common,rawId:'-_8',
    response:{clientDataJSON:'-_8',authenticatorData:'-_8',signature:'-_8'}});
  assert.deepEqual(publicKeyReply({...common,response:{clientDataJSON:bytes,attestationObject:bytes}}).response,
    {clientDataJSON:'-_8',attestationObject:'-_8'});
});

test('a bookmark can use the unlocked alias or permanent URL including the original home', async () => {
  const {matchesBudgetKey} = await ready;
  const original = {id:'default', key:'garden'};
  assert(matchesBudgetKey(original, 'garden'));
  assert(matchesBudgetKey(original, 'home'));
  assert(!matchesBudgetKey(original, 'default'));
  assert(!matchesBudgetKey(original, 'demo'));
  const saved = {id:'other-id', key:'other'};
  assert(matchesBudgetKey(saved, 'other-id'));
  assert(!matchesBudgetKey(saved, 'garden'));
  assert(!matchesBudgetKey(saved, 'home'));
});

const vm = require('node:vm');
const sessionSource = fs.readFileSync(path.join(__dirname, '../src/whab_plugin_web/static/household-session.js'), 'utf8');
function browser() {
  const handlers = {}, requests = [], timers = [], redirects = [];
  const root = {hidden: false, childElementCount: 2, replaceChildren() {this.childElementCount = 0;}};
  const events = {addEventListener(name, fn) {handlers[name] = fn;}};
  const document = {...events, documentElement: root, getElementById: () => null};
  const context = vm.createContext({
    window: events, document, AbortController,
    BroadcastChannel: class {constructor() {handlers.channel = this;}},
    location: {replace(url) {redirects.push(url);}},
    setInterval(callback) {handlers.poll = callback;},
    setTimeout(callback, ms) {timers.push({callback, ms});}, clearTimeout() {},
    fetch(url, options) {
      assert.equal(url, '/api/access/status');
      assert.equal(options.cache, 'no-store');
      return new Promise((resolve, reject) => {
        requests.push({answer(session) {resolve({ok: true, json: () => ({session})});}, reject});
      });
    },
  });
  vm.runInContext(sessionSource.replace('export function', 'function'), context);
  return {root, handlers, requests, timers, redirects, document, watch: context.watchSession};
}

const settled = () => new Promise(resolve => setImmediate(resolve));

test('household history restoration waits for a fresh session and discards stale replies', async () => {
  const b = browser();
  b.watch('first', Date.now() / 1000 + 300);
  b.handlers.pagehide();
  assert.equal(b.root.hidden, true);
  b.handlers.pageshow({persisted:true});
  b.requests[0].answer('first');
  await settled();
  assert.equal(b.root.hidden, true);
  b.requests[1].answer('second');
  await settled();
  assert.equal(b.root.childElementCount, 0);
  assert.deepEqual(b.redirects, ['/access']);
});

test('WebKit navigation cancellation cannot redirect over a bookmark, and revocation clears the page', async () => {
  const b = browser();
  b.watch('first', Date.now() / 1000 + 300);
  b.requests[0].reject(new Error('navigation canceled'));
  await settled();
  assert.equal(b.root.hidden, true);
  assert.deepEqual(b.redirects, []);
  b.handlers.online();
  b.requests[1].answer('first');
  await settled();
  assert.equal(b.root.hidden, false);
  b.handlers.poll();
  b.requests[2].answer(null);
  await settled();
  assert.equal(b.root.childElementCount, 0);
  assert.deepEqual(b.redirects, ['/access']);
});

test('expiration and cross-tab sign-out remove private content without another user action', () => {
  const expired = browser();
  expired.watch('first', 0);
  assert.equal(expired.root.childElementCount, 0);
  assert.equal(expired.requests.length, 0);
  const sibling = browser();
  sibling.watch('first', Date.now() / 1000 + 30 * 86400);
  assert.equal(sibling.timers[0].ms, 2147483647);
  sibling.handlers.channel.onmessage();
  assert.equal(sibling.root.childElementCount, 0);
  assert.deepEqual(sibling.redirects, ['/access']);
});

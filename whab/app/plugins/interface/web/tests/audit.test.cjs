const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = readFileSync(path.join(__dirname, '../src/whab_plugin_web/static/audit.js'), 'utf8');

function node() {
  return {
    children: [], dataset: {}, elements: [], textContent: '',
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
    addEventListener(key, fn) { this[key] = fn; },
    querySelectorAll() { return []; }, setAttribute() {}, focus() { this.focused = true; },
    closest() { return null; }, showModal() { this.open = true; }
  };
}
function flatten(parent) {
  return [parent, ...(parent.children || []).flatMap(flatten)];
}
const next = () => new Promise(resolve => setImmediate(resolve));

test('history opens one internal session across all payments, restores focus and masks amounts', async () => {
  const root = node(), panel = node(), page = node(), trigger = node(), fields = {};
  const document = {...node(), createElement:node, getElementById:()=>page, querySelector:()=>panel};
  page.querySelector = () => root;
  root.querySelector = key => fields[key] ??= node();
  let mounted = trigger;
  const other = node();
  document.querySelectorAll = () => [
    {dataset:{transactionId:'second'},querySelector:()=>other},
    {dataset:{transactionId:'first'},querySelector:()=>mounted},
  ];
  const location = {hash:'', pathname:'/transactions', search:'?period=all'};
  const urls = [], calls = [];
  const history = {replaceState(a,b,url) { urls.push(url); location.hash = url; }};
  const context = {document, location, history, URLSearchParams, Intl};
  vm.runInNewContext(source.replaceAll('export function ', 'function '), context);
  const actor = {type:'agent', name:'Demo', interface:'cli', identitySource:'declared'};
  const session = {id:'a&b', name:'<b>Fictional session</b>'};
  const row = {actor, session, action:'change', operation:'edit_transaction', eventId:'key~0',
    timestamp:'2026-01-13T10:00:00Z', currency:'USD', transactionId:'first', reason:'<script>',
    changes:[{field:'amount', before:500, after:1234}]};
  async function api(path, body) {
    assert.equal(path, '/history/search');
    calls.push({...body.filters});
    const events = body.filters.view === 'session' ? [row, {...row, transactionId:'second'}] : [row];
    return {data:{total:events.length, events, summary:{transactions:events.length, changes:events.length}}};
  }
  context.initAudit({api, getContext:()=>({workspace:'personal'})});
  trigger.closest = () => ({dataset:{transactionId:'first'}});
  document.click({target:{closest:()=>trigger}});
  await next();
  const list = fields['[data-audit-list]'];
  const link = flatten(list).find(o => o.textContent === session.name);
  assert.equal(link.href, '#history?view=session&agent=Demo&sessionId=a%26b');
  assert.equal(flatten(list).filter(o => o.dataset?.privateAmount === '').length, 2);
  assert.ok(flatten(list).some(o => o.textContent === 'Reason — <script>' && o.dataset.privateContent === 'Hidden'));
  link.click({preventDefault(){}});
  await next();
  assert.deepEqual(calls[1], {view:'session', agent:'Demo', sessionId:'a&b', limit:30});
  assert.equal(urls[1], link.href);
  assert.equal(list.children.length, 2);
  fields['[data-audit-back]'].click();
  await next();
  assert.deepEqual(calls[2], calls[0]);
  panel.close();
  assert.equal(trigger.focused, true);
  assert.equal(urls.at(-1), '/transactions?period=all');
  document.click({target:{closest:()=>trigger}});
  await next();
  mounted = node();
  panel.close();
  assert.equal(mounted.focused, true, 'A replacement row owns return focus');
  assert.equal(other.focused, undefined);
});

test('entry links reveal and focus the exact saved transaction history action', () => {
  const root = node(), page = node(), fields = {}, other = node(), expected = node();
  page.querySelector = () => root;
  root.querySelector = key => fields[key] ??= node();
  expected.scrollIntoView = options => {expected.scrolled = options.block;};
  const document = {...node(), getElementById:()=>page, querySelector:()=>node(),
    querySelectorAll:()=>[
      {dataset:{transactionId:'second'}, querySelector:()=>other},
      {dataset:{transactionId:'first&saved'}, querySelector:selector=>selector==='[data-audit-open]' ? expected : null}
    ]};
  const context = {document, location:{hash:'#entry?id=first%26saved'}, URLSearchParams, Intl};
  vm.runInNewContext(source.replaceAll('export function ', 'function '), context);
  context.initAudit({});
  assert.equal(expected.scrolled, 'center');
  assert.equal(expected.focused, true);
  assert.equal(other.focused, undefined);
});

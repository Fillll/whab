const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const runtime = {URL, location: {href: 'https://localhost/budgets/garden/transactions/2026-12'},
  document: {getElementById: () => ({textContent: '{}'})}};
for (const file of ['client', 'transaction-choices']) {
  const source = fs.readFileSync(path.join(__dirname, '../src/whab_plugin_web/static', file + '.js'), 'utf8');
  vm.runInNewContext(source.replaceAll('export function ', 'function ').replaceAll('export async function ', 'async function '), runtime);
}
const {selection, payeeOptions, registerQueryFits} = runtime;
const url = () => new URL(runtime.location.href);
const read = state => {
  const result = url();
  state.write(result.searchParams);
  return result;
};

test('whole groups, split choices, Uncategorized and explicit none survive reopening', () => {
  const group = {name:'Practice', id:'group-a', items:Array.from({length:180}, (_, i) => ({name:'Study ' + i, id:'id-' + i}))};
  const groups = [{items:[{id:'', name:'Uncategorized'}]}, group, {id:'group-b', name:'Other', items:[
    {name:'Study 0', id:'other-0'}, {name:'Study 1', id:'other-1'}]}];
  const state = selection(groups, true, url().searchParams);
  assert.equal(state.total, 183);
  assert.equal(read(state).search, '');
  state.change(group.items, 'only');
  assert.equal(read(state).search, '?tx_group=group-a');
  state.change(groups[0].items, 'add');
  state.change([groups[2].items[0]], 'add');
  const active = read(state);
  assert.equal(active.searchParams.get('tx_uncategorized'), '1');
  assert.deepEqual(active.searchParams.getAll('tx_category'), ['other-0']);
  const reopened = selection(groups, true, active.searchParams);
  assert.equal(reopened.selected.size, 182);
  assert(!reopened.selected.has('other-1'));
  reopened.change([group.items[0]], 'remove');
  assert(!registerQueryFits(read(reopened)));
  reopened.change(groups.flatMap(g => g.items), 'remove');
  assert.equal(read(reopened).search, '?tx_no_categories=1');
  assert.equal(selection(groups, true, read(reopened).searchParams).selected.size, 0);
});

test('payees use exact names beyond the mounted page and Select all has a constant size', () => {
  const names = Array.from({length:500}, (_, i) => 'Fictional ' + i);
  const current = url();
  current.searchParams.append('tx_payee', 'Outside date range');
  const groups = payeeOptions(names, current.searchParams);
  const state = selection(groups, false, current.searchParams);
  const items = groups[0].items;
  assert.equal(state.total, 501);
  assert.deepEqual([...state.selected], ['Outside date range']);
  state.change([items[300]], 'only');
  state.change([items[480]], 'add');
  assert.deepEqual(read(state).searchParams.getAll('tx_payee'), [names[300], names[480]]);
  state.change(items, 'remove');
  assert.equal(read(state).search, '?tx_no_payees=1');
  state.change(items, 'all');
  assert.equal(read(state).search, '');
  state.change([items[0]], 'remove');
  assert.deepEqual([...read(state).searchParams], [['tx_except_payee', names[0]]]);
  const params = read(state).searchParams;
  const reopened = selection(payeeOptions(names.slice(1), params), false, params);
  assert.equal(reopened.selected.size, 499);
  assert(!reopened.selected.has(names[0]));
  reopened.change([items[200]], 'only');
  assert.deepEqual([...read(reopened).searchParams], [['tx_payee', names[200]]]);
  state.change(items.slice(1, 160), 'remove');
  assert(!registerQueryFits(read(state)));
  state.change(items, 'remove');
  assert.equal(read(state).search, '?tx_no_payees=1');
  state.change(items.slice(0, 3), 'add');
  assert.deepEqual(read(state).searchParams.getAll('tx_payee'), names.slice(0, 3));
});

test('worker bounds count repeated keys, reserve a page and count Unicode scalars', () => {
  const target = url();
  for (let i = 0; i < 127; i++) target.searchParams.append('tx_payee', String(i));
  assert(registerQueryFits(target));
  target.searchParams.set('tx_page', '2');
  assert(registerQueryFits(target));
  target.searchParams.append('tag', 'one');
  assert(!registerQueryFits(target));
  target.searchParams.delete('tx_page');
  assert(!registerQueryFits(target));
  const long = url();
  long.searchParams.set('tx_payee', '🌳'.repeat(4096));
  assert(registerQueryFits(long));
  long.searchParams.set('tx_payee', '🌳'.repeat(4097));
  assert(!registerQueryFits(long));
});

const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = readFileSync(path.join(__dirname, '../src/whab_plugin_web/static/transaction-tags.js'), 'utf8');
const context = {};
vm.runInNewContext(source.replaceAll('export function ', 'function '), context);

test('tag overflow reserves space for the exact remainder and a narrow first label', () => {
  assert.equal(context.visibleTags(100, []), 0);
  assert.equal(context.visibleTags(100, [100]), 1);
  assert.equal(context.visibleTags(100, [47, 47]), 2);
  assert.equal(context.visibleTags(100, [47, 47, 47]), 1);
  assert.equal(context.visibleTags(105, [36, 36, 36]), 2);
  assert.equal(context.visibleTags(100, [400, 99, 99]), 1);
  assert.equal(context.visibleTags(400, Array(250).fill(96)), 3);
});

test('tag filters round trip multi-selection without dropping account, sort or date filters', () => {
  const url = new URL('https://localhost/transactions?tag=old&tx_page=4&accounts=a&accounts=b&sort=date&start_date=2026-10-01');
  const choices = [['a', 'tag'], ['b', 'tag'], ['c', 'exclude_tag'], ['d', '']];
  const params = context.tagQuery(url, choices, true).searchParams;
  assert.deepEqual(params.getAll('tag'), ['a', 'b']);
  assert.deepEqual(params.getAll('exclude_tag'), ['c']);
  assert.deepEqual(params.getAll('accounts'), ['a', 'b']);
  assert.equal(params.get('untagged'), '1');
  assert.equal(params.get('sort'), 'date');
  assert.equal(params.get('start_date'), '2026-10-01');
  assert.equal(params.has('tx_page'), false);
  context.tagQuery(url, [], false);
  assert.equal(params.has('untagged') || params.has('tag') || params.has('exclude_tag'), false);
});

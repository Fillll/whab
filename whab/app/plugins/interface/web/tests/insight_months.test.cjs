const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../src/whab_plugin_web/static/insight-months.js'), 'utf8');

class Element extends EventTarget {
  options = [];
  children = [];
  append(...children) { this.children.push(...children); }
  setAttribute(key, value) { this[key] = value; }
  add(option) { this.options.push(option); }
  get selectedOptions() { return this.options.filter(option => option.value === this.value); }
  choose(value) { this.value = value; this.dispatchEvent(new Event('change')); }
}

function mount({value, caption = 'From', optional = false, max = '2026-04'}) {
  const context = {
    document: {createElement: () => new Element()},
    Option: class { constructor(text, value = text) { Object.assign(this, {text, value}); } },
  };
  vm.runInNewContext(source.replace('export function', 'function'), context);
  const label = {textContent: caption, className: 'pace-option pace-from', replaceWith(group) { this.group = group; }};
  const input = Object.assign(new Element(), {
    type: 'text', value, min: '1900-01', max, closest: () => label,
    hasAttribute: key => optional && key === 'data-pace-new',
  });
  const native = {type: 'month', value: '2025-03'};
  const root = {querySelectorAll: () => [native, input].filter(field => field.type !== 'hidden')};
  context.initInsightMonths(root);
  const group = label.group;
  context.initInsightMonths(root);
  assert.equal(label.group, group);
  assert.deepEqual(native, {type: 'month', value: '2025-03'});
  assert.equal(input.type, 'hidden');
  assert.equal(group.children[2], input);
  const [month, year] = group.children[1].children;
  return {group, month, year, input};
}

test('text fallback preserves range labels, zero-padded values and native pickers across mounts', () => {
  const {group, month, year, input} = mount({value: '2025-09'});
  assert.match(group.className, /pace-from/);
  assert.equal(month['aria-label'], 'From month');
  assert.equal(year['aria-label'], 'From year');
  assert.equal(month.selectedOptions[0].text, 'Sep');
  assert.equal(year.value, '2025');
  assert.equal(input.value, '2025-09');
  month.choose('02');
  year.choose('2024');
  assert.equal(input.value, '2024-02');
  const monthly = mount({caption: 'To', value: '2026-07', max: '2200-12'});
  monthly.year.choose('2200');
  assert.equal(monthly.input.value, '2200-07');
});

test('changing year clears an unavailable month and restores earlier choices without allowing future dates', () => {
  const {input, year, month} = mount({value: '2025-12'});
  assert.equal(year.options.at(-1).value, '1900');
  assert.equal(year.options[0].value, '2026');
  year.choose('2026');
  assert.equal(month.required, true);
  assert.equal(month.options[4].disabled, false);
  assert.equal(month.options[5].disabled, true);
  assert.equal(month.value, '');
  assert.equal(input.value, '');
  month.choose('04');
  assert.equal(input.value, '2026-04');
  year.choose('2025');
  assert.equal(month.options[5].disabled, false);
});

test('adding a comparison resets its optional month and keeps the chosen year', () => {
  const {input, year, month} = mount({caption: 'Comparison months', optional: true, value: ''});
  assert.equal(input.value, '');
  assert.equal(month.required, false);
  year.choose('2024');
  month.choose('08');
  assert.equal(input.value, '2024-08');
  input.choose('');
  assert.equal(month.value, '');
  assert.equal(year.value, '2024');
  month.choose('09');
  assert.equal(input.value, '2024-09');
});

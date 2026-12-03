const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

test('the day tracker aligns hover, keyboard and touch with exact daily values and privacy', () => {
  const source = fs.readFileSync(path.join(__dirname, '../src/whab_plugin_web/static/spending-pace.js'), 'utf8');
  const plot = new EventTarget();
  const attrs = new Map();
  const guide = {hidden: true, style: {}};
  const heading = {};
  const values = [{}, {}];
  const tooltip = {
    hidden: true, style: {}, offsetWidth: 70,
    querySelector: () => heading,
    querySelectorAll: tag => tag === 'dd' ? values : [{textContent: 'March'}, {textContent: 'February'}],
  };
  Object.assign(plot, {
    dataset: {paceTrack: '31'}, clientWidth: 310, offsetLeft: 0,
    closest: () => ({clientWidth: 310, querySelector: () => tooltip}),
    querySelector: () => guide, getBoundingClientRect: () => ({left: 5, width: 310}),
    setAttribute: (key, value) => attrs.set(key, value), removeAttribute: key => attrs.delete(key),
    contains: target => target === plot, focus: () => plot.dispatchEvent(new Event('focus')),
  });
  const rows = Array.from({length: 31}, (_, day) => ({cells: [
    {}, {dataset: day === 0 ? {paceValue: '$0.49'} : {}}, {dataset: {paceValue: '-$8.50'}},
  ]}));
  const form = {querySelector: selector => selector.includes('track') ? plot : {rows}};
  const document = Object.assign(new EventTarget(), {documentElement: {dataset: {amounts: 'shown'}}});
  let privacyChanged;
  const context = {document, window: new EventTarget(), AbortController,
    MutationObserver: class {
      constructor(callback) { privacyChanged = callback; }
      observe() {}
      disconnect() { privacyChanged = undefined; }
    },
  };
  vm.runInNewContext(source.replace('export function ', 'function '), context);
  context.initDayTracker(form);
  const emit = (type, fields) => plot.dispatchEvent(Object.assign(new Event(type, {cancelable: true}), fields));

  emit('pointermove', {clientX: 15});
  assert.equal(heading.textContent, 'Day 1');
  assert.deepEqual(values.map(cell => cell.textContent), ['$0.49', '-$8.50']);
  emit('pointermove', {clientX: 125});
  assert.equal(heading.textContent, 'Day 12');
  assert.deepEqual(values.map(cell => cell.textContent), ['No data yet', '-$8.50']);
  assert.match(attrs.get('aria-valuetext'), /Day 12.*March, No data yet.*February, -\$8.50/);
  emit('keydown', {key: 'End'});
  assert.equal(guide.style.left, '100%');
  assert.ok(parseFloat(tooltip.style.left) + tooltip.offsetWidth <= plot.clientWidth);
  emit('keydown', {key: 'Home'});
  emit('keydown', {key: 'ArrowRight'});
  assert.equal(attrs.get('aria-valuenow'), '2');
  emit('keydown', {key: 'Escape'});
  assert.equal(tooltip.hidden && guide.hidden, true);
  emit('pointerdown', {pointerType: 'touch', clientX: 305});
  emit('pointerleave', {pointerType: 'touch'});
  assert.equal(heading.textContent, 'Day 30');
  assert.equal(tooltip.hidden, false);
  document.dispatchEvent(new Event('pointerdown'));
  assert.equal(tooltip.hidden, true);
  emit('focus');
  document.documentElement.dataset.amounts = 'hidden';
  privacyChanged();
  assert.equal(tooltip.hidden, true);
  assert.equal(attrs.has('aria-valuetext'), false);
  emit('pointermove', {clientX: 25});
  assert.equal(tooltip.hidden, true);
});

/* Enhance server-rendered monthly reports. The host supplies every value. */

const contributorTrigger = '[data-monthly-contributor-trigger]';
let dismissPreview;
let dismissFilter;

function initContributorPreview(plot, categoryLabels) {
  const preview = plot.querySelector('[data-monthly-contributor-preview]');
  if (!preview) return;
  const triggers = [...plot.querySelectorAll(contributorTrigger)];
  if (!triggers.length) return;

  const document = plot.ownerDocument;
  const window = document.defaultView;
  const viewport = document.documentElement;
  const scroll = plot.querySelector('.monthly-chart-scroll');
  const context = preview.querySelector('[data-monthly-contributor-context]');
  const table = preview.querySelector('tbody');
  let current = triggers[0];
  let active, pinned, leaveTimer, lifetime, privacy;
  current.setAttribute('tabindex', '0');

  function close() {
    window.clearTimeout(leaveTimer);
    if (!active) return;
    active.setAttribute('aria-expanded', 'false');
    active.removeAttribute('aria-describedby');
    if (preview.hidePopover && preview.matches(':popover-open')) preview.hidePopover();
    preview.hidden = true;
    table.replaceChildren();
    context.textContent = '';
    lifetime.abort();
    privacy.disconnect();
    active = null;
    pinned = false;
    dismissPreview = undefined;
  }

  function position() {
    const anchor = active.getBoundingClientRect();
    const chart = scroll.getBoundingClientRect();
    const width = viewport.clientWidth;
    const height = viewport.clientHeight;
    if (anchor.right < Math.max(0, chart.left) || anchor.left > Math.min(width, chart.right)
        || anchor.bottom < 0 || anchor.top > height) { close(); return; }
    const panel = preview.getBoundingClientRect();
    const inset = 8;
    const below = anchor.bottom + inset;
    const above = anchor.top - panel.height - inset;
    preview.style.left = `${Math.max(inset, Math.min(anchor.left, width - panel.width - inset))}px`;
    preview.style.top = `${Math.max(inset, Math.min(below + panel.height <= height - inset ? below : above, height - panel.height - inset))}px`;
  }

  function show(trigger) {
    if (viewport.dataset.amounts === 'hidden') return;
    window.clearTimeout(leaveTimer);
    if (active === trigger) return;
    dismissPreview?.();
    active = trigger;
    dismissPreview = close;
    context.textContent = trigger.getAttribute('aria-label');
    for (const [account, payee, amount, categoryId] of JSON.parse(trigger.dataset.monthlyContributorTrigger)) {
      const row = table.insertRow();
      row.setAttribute('data-monthly-contributor-row', '');
      row.insertCell().textContent = account;
      const payeeCell = row.insertCell();
      payeeCell.textContent = payee;
      const categoryLabel = document.createElement('span');
      categoryLabel.setAttribute('data-monthly-contributor-category', '');
      categoryLabel.textContent = categoryId === null ? 'Uncategorized' : categoryLabels.get(`category:${categoryId}`) ?? 'Unknown category';
      payeeCell.append(categoryLabel);
      const amountCell = row.insertCell();
      amountCell.setAttribute('data-monthly-contributor-amount', '');
      amountCell.textContent = amount;
    }
    preview.hidden = false;
    preview.showPopover?.();
    trigger.setAttribute('aria-expanded', 'true');
    trigger.setAttribute('aria-describedby', preview.id);
    lifetime = new AbortController();
    const signal = lifetime.signal;
    document.addEventListener('pointerdown', event => {
      if (!active.contains(event.target) && !preview.contains(event.target)) close();
    }, {capture: true, signal});
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape') { event.preventDefault(); close(); }
    }, {signal});
    document.addEventListener('scroll', position, {capture: true, signal});
    window.addEventListener('resize', position, {signal});
    privacy = new MutationObserver(() => { if (viewport.dataset.amounts === 'hidden') close(); });
    privacy.observe(viewport, {attributes: true, attributeFilter: ['data-amounts']});
    position();
  }

  function toggle(trigger) {
    if (active === trigger && pinned) close();
    else {
      show(trigger);
      pinned = active === trigger;
    }
  }

  plot.addEventListener('pointerover', event => {
    if (preview.contains(event.target)) window.clearTimeout(leaveTimer);
    const trigger = event.target.closest(contributorTrigger);
    if (trigger && !pinned && event.pointerType !== 'touch') show(trigger);
  });
  plot.addEventListener('pointerout', event => {
    if (!pinned && active && document.activeElement !== active
        && (active.contains(event.target) || preview.contains(event.target))
        && !active.contains(event.relatedTarget) && !preview.contains(event.relatedTarget)) {
      window.clearTimeout(leaveTimer);
      leaveTimer = window.setTimeout(close, 180);
    }
  });
  plot.addEventListener('focusin', event => {
    const trigger = event.target.closest(contributorTrigger);
    if (!trigger) return;
    current.setAttribute('tabindex', '-1');
    current = trigger;
    current.setAttribute('tabindex', '0');
    show(trigger);
  });
  plot.addEventListener('focusout', event => { if (event.target === active) close(); });
  plot.addEventListener('click', event => {
    const trigger = event.target.closest(contributorTrigger);
    if (trigger) toggle(trigger);
  });
  plot.addEventListener('keydown', event => {
    const trigger = event.target.closest(contributorTrigger);
    if (!trigger) return;
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      toggle(trigger);
    }
    const step = {ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1}[event.key];
    if (step) {
      event.preventDefault();
      triggers[triggers.indexOf(trigger) + step]?.focus();
    }
  });
}

function initCategoryGroup(group) {
  const check = group.querySelector('[data-pace-group-check]');
  const count = group.querySelector('[data-pace-group-count]');
  const disclosure = group.querySelector('[data-pace-group-disclosure]');
  const children = group.querySelector('[data-pace-group-children]');
  const options = [...children.querySelectorAll('[data-monthly-filter-option]')];
  const inputs = options.map(option => option.querySelector('input'));

  function sync() {
    const selected = inputs.filter(input => input.checked).length;
    check.checked = selected === inputs.length;
    check.indeterminate = selected > 0 && selected < inputs.length;
    count.textContent = `${selected}/${inputs.length}`;
  }
  function showChildren(open) {
    children.hidden = !open;
    disclosure.setAttribute('aria-expanded', String(open));
  }

  sync();
  let expanded = check.indeterminate;
  showChildren(expanded);
  check.hidden = false;
  disclosure.hidden = false;
  disclosure.addEventListener('click', () => {
    expanded = children.hidden;
    showChildren(expanded);
  });
  check.addEventListener('change', () => {
    inputs.forEach(input => { input.checked = check.checked; });
  });
  return {
    sync,
    filter(query) {
      group.hidden = options.every(option => option.hidden);
      showChildren(Boolean(query) || expanded);
    },
  };
}

export function initMonthlyFilter(picker) {
  const summary = picker.querySelector('summary');
  const label = picker.querySelector('[data-monthly-filter-label]');
  const panel = picker.querySelector('[data-monthly-filter-panel]');
  const search = picker.querySelector('[data-monthly-filter-search]');
  const empty = picker.querySelector('[data-monthly-filter-empty]');
  const options = [...picker.querySelectorAll('[data-monthly-filter-option]')];
  const checkboxes = options.map(option => option.querySelector('input'));
  const groups = picker.dataset.categoryTree === undefined ? []
    : Array.from(picker.querySelectorAll('[data-pace-category-group]'), initCategoryGroup);
  const initialNone = picker.dataset.monthlyFilterNone;
  const explicitEmpty = initialNone !== undefined;
  const name = picker.dataset.monthlyFilter;
  const selectedCount = () => checkboxes.filter(input => input.checked).length;
  const noneSelected = count => count === 0 && (checkboxes.length > 0 || initialNone === '1');
  // A saved list of all group IDs still excludes uncategorized activity.
  let keepGroupScope = explicitEmpty && name === 'insight_category_group'
    && checkboxes.length > 0 && selectedCount() === checkboxes.length;
  const searchKey = text => text.toLocaleLowerCase().normalize('NFKD').replace(/\p{Mark}/gu, '');
  const names = options.map(option => searchKey(option.dataset?.searchLabel ?? option.textContent));

  function filter() {
    const query = searchKey(search.value.trim());
    options.forEach((option, index) => { option.hidden = !names[index].includes(query); });
    groups.forEach(group => group.filter(query));
    empty.hidden = options.some(option => !option.hidden);
    empty.textContent = query ? 'No matching options.' : 'No options available.';
  }
  function updateLabel() {
    groups.forEach(group => group.sync());
    const count = selectedCount();
    if (explicitEmpty && noneSelected(count)) label.textContent = 'None selected';
    else if (!count || (explicitEmpty && !keepGroupScope && count === checkboxes.length)) label.textContent = picker.dataset.allLabel;
    else if (name === 'overview_account' || name === 'payee_account') {
      const scope = Array.from(picker.querySelectorAll('[data-pace-category-group]')).find(group => {
        const inputs = group.querySelectorAll('[data-monthly-filter-option] input');
        return inputs.length === count && [...inputs].every(input => input.checked);
      });
      label.textContent = scope ? scope.querySelector('label span').textContent + ' accounts' : count + ' selected';
    }
    else label.textContent = `${count} selected`;
  }
  function selectEvery(checked) {
    keepGroupScope = false;
    checkboxes.forEach(input => { input.checked = checked; });
    updateLabel();
  }
  function close() {
    picker.open = false;
    summary.focus();
  }

  picker.setAttribute('data-monthly-filter-enhanced', '');
  picker.querySelector('[data-monthly-filter-tools]').hidden = false;
  let pointerActive = false;
  function dismiss() {
    picker.open = false;
    picker.ownerDocument.removeEventListener('pointerdown', startPointer, true);
    picker.ownerDocument.removeEventListener('click', outside, true);
    if (dismissFilter === dismiss) dismissFilter = undefined;
  }
  function startPointer() { pointerActive = true; }
  function outside(event) {
    pointerActive = false;
    if (!picker.contains(event.target)) dismiss();
  }
  picker.addEventListener('toggle', () => {
    if (!picker.open) {
      if (dismissFilter === dismiss) dismiss();
      return;
    }
    if (dismissFilter !== dismiss) dismissFilter?.();
    dismissFilter = dismiss;
    pointerActive = false;
    picker.ownerDocument.addEventListener('pointerdown', startPointer, true);
    // Closing on click lets the outside target receive pointerup even if closing
    // a panel at the bottom of a page changes the document's scroll position.
    picker.ownerDocument.addEventListener('click', outside, true);
    search.value = '';
    filter();
    picker.removeAttribute('data-monthly-filter-align-end');
    if (picker.dataset.compactSelection !== undefined) {
      const bounds = picker.getBoundingClientRect();
      const below = picker.ownerDocument.documentElement.clientHeight - bounds.bottom;
      picker.toggleAttribute('data-filter-above', below < panel.offsetHeight + 6 && bounds.top > below);
    }
    const viewport = picker.ownerDocument.documentElement.clientWidth;
    picker.toggleAttribute('data-monthly-filter-align-end', panel.getBoundingClientRect().right > viewport - 12);
  });
  picker.addEventListener('change', event => {
    if (checkboxes.includes(event.target)) keepGroupScope = false;
    updateLabel();
  });
  picker.addEventListener('focusout', event => {
    // WebKit blurs the search box to null before a label or button click.
    if (!pointerActive && event.relatedTarget && !picker.contains(event.relatedTarget)) picker.open = false;
  });
  picker.addEventListener('keydown', event => {
    pointerActive = false;
    if (event.isComposing) return;
    if (event.key === 'Escape' && picker.open) {
      event.preventDefault();
      close();
    } else if (event.key === 'Enter' && event.target === search) {
      event.preventDefault();
    }
  });
  search.addEventListener('input', filter);
  if (!explicitEmpty) {
    picker.querySelector('[data-monthly-filter-clear]').addEventListener('click', () => {
      selectEvery(false);
      close();
    });
    return;
  }
  picker.querySelector('[data-monthly-filter-select-all]').addEventListener('click', () => selectEvery(true));
  picker.querySelector('[data-monthly-filter-deselect-all]').addEventListener('click', () => selectEvery(false));
  if (picker.dataset.monthlyFilterAll !== undefined) selectEvery(true);
  else updateLabel();

  return filters => {
    const count = selectedCount();
    const noneName = `${name}_none`;
    filters.delete(noneName);
    if (picker.dataset.compactSelection !== undefined) {
      // DOMParser exposes noscript inputs in an enhanced navigation fragment.
      filters.delete(name + '_set');
      filters.delete(name + '_except');
    }
    if (noneSelected(count)) filters.set(noneName, '1');
    else if (!keepGroupScope && count === checkboxes.length) {
      filters.delete(name);
      if (name === 'overview_account') filters.set(name + '_all', '1');
    }
    else if (picker.dataset.compactSelection !== undefined && count > checkboxes.length / 2) {
      filters.delete(name);
      for (const input of checkboxes) {
        if (!input.checked) filters.append(name + '_except', input.value);
      }
    }
  };
}

// Fit the actual font to the slice. The server-rendered leaders remain the fallback.
let payeeResize;

function payeeLabel(name, others, measure, available, wrap = false) {
  if (!wrap && measure(name) <= available) return name;
  const words = name.split(/\s+/);
  let best, width = Infinity;
  for (let i = 1; i < words.length; i++) {
    const lines = [words.slice(0, i).join(' '), words.slice(i).join(' ')];
    const size = Math.max(...lines.map(measure));
    if (size < width) {best = lines; width = size;}
  }
  if (width <= available) return best.join('\n');
  // Preserve a distinguishing suffix when several merchants share a long prefix.
  const shared = others.some(other => other.slice(0, 5).toLowerCase() === name.slice(0, 5).toLowerCase());
  const shorten = (text, tail) => {
    if (measure(text) <= available) return text;
    const chars = Array.from(text);
    let length = 0, limit = chars.length;
    const cut = n => tail ? '…' + chars.slice(chars.length - n).join('') : chars.slice(0, n).join('') + '…';
    while (length + 1 < limit) {
      const mid = Math.floor((length + limit) / 2);
      if (measure(cut(mid)) <= available) length = mid;
      else limit = mid;
    }
    return cut(length);
  };
  if (!best) return shorten(name, shared);
  return shorten(best[0], false) + '\n' + shorten(best[1], shared);
}

function insideSlice(start, end, radius, width, height) {
  const angle = (start + end) * Math.PI / 100;
  const dx = Math.sin(angle), dy = -Math.cos(angle);
  const half = Math.min(Math.PI / 2, (end - start) * Math.PI / 100);
  // Keep every corner inside the circle and the two radial edges, even for narrow wedges.
  const distances = end - start > 80 ? [.3, .4, .5, .6] : [.6, .5, .7, .4, .8, .3];
  for (const distance of end - start === 100 ? [0] : distances) {
    const x = radius * distance * dx, y = radius * distance * dy;
    const fits = [x - width / 2, x + width / 2].every(u =>
      [y - height / 2, y + height / 2].every(v => Math.hypot(u, v) <= radius &&
        (!distance || u * dx + v * dy >= Math.hypot(u, v) * Math.cos(half))));
    if (fits) return {x, y};
  }
  return null;
}

function initPayeePreview(figure) {
  payeeResize?.disconnect();
  payeeResize = null;
  if (!figure || typeof ResizeObserver === 'undefined') return;
  const labels = [...figure.querySelectorAll('.payee-name')];
  const leaders = figure.querySelectorAll('svg g');
  const names = labels.map(label => label.textContent);
  const pen = document.createElement('canvas').getContext('2d');
  if (!pen) return;
  payeeResize = new ResizeObserver(([entry]) => {
    const {width} = entry.contentRect;
    if (!width) return;
    const style = getComputedStyle(labels[0]);
    pen.font = style.fontWeight + ' ' + style.fontSize + ' ' + style.fontFamily;
    const measure = text => pen.measureText(text).width;
    const height = parseFloat(style.lineHeight);
    const radius = width / 4;
    const outside = [];
    labels.forEach((label, index) => {
      const others = names.filter((_, i) => i !== index);
      const name = names[index];
      const {start, end} = label.dataset;
      const candidates = [name, payeeLabel(name, others, measure, radius * 1.22, true)];
      const first = name.split(/\s+/)[0];
      if (first.length >= 4 && !others.some(other => other.startsWith(first))) candidates.push(first);
      let at, text;
      for (text of candidates) {
        const lines = text.split('\n');
        at = insideSlice(Number(start), Number(end), radius, Math.max(...lines.map(measure)) + 5, lines.length * height + 4);
        if (at) break;
      }
      label.classList.toggle('inside', !!at);
      leaders[index].style.display = at ? 'none' : '';
      if (at) {
        label.style.setProperty('--x', at.x + 'px');
        label.style.setProperty('--y', at.y + 'px');
        label.textContent = text;
      } else {
        outside.push({label, name, others});
      }
    });
    // When only one side needs callouts, give those names some of the unused space.
    const left = outside.some(item => item.label.classList.contains('left'));
    const right = outside.some(item => item.label.classList.contains('right'));
    const offset = left === right ? 0 : width * .08;
    figure.style.setProperty('--shift', (left ? offset : -offset) + 'px');
    for (const {label, name, others} of outside) {
      label.textContent = payeeLabel(name, others, measure, width * .19 + offset - 1);
    }
  });
  payeeResize.observe(figure);
}

function initSpendingPeriod(form) {
  const period = form.elements?.namedItem('overview_period') || form.elements?.namedItem('payee_period');
  if (!period) return;
  const dates = form.querySelector('[data-spending-dates]');
  const month = form.querySelector('[data-spending-month]');
  const year = form.querySelector('[data-spending-year]');
  function sync() {
    if (month && year) {
      month.hidden = !['month', 'last3', 'last6'].includes(period.value);
      year.hidden = month.hidden && period.value !== 'selected';
      month.querySelector('select').disabled = month.hidden;
      year.querySelector('select').disabled = year.hidden;
    }
    dates.hidden = period.value !== 'custom';
    for (const input of dates.querySelectorAll('input')) {
      input.disabled = dates.hidden;
      input.required = !dates.hidden;
    }
  }
  period.addEventListener('change', sync);
  sync();
  // Commit any pending filter choices along with the chart or grouping switch.
  for (const radio of form.querySelectorAll('input[type="radio"]')) {
    radio.addEventListener('change', () => form.requestSubmit());
  }
}

function spendingTarget(form, filters, monthUrl) {
  const prefix = form.hasAttribute('data-payee-form') ? 'payee' : 'overview';
  const period = filters.get(prefix + '_period');
  const year = filters.get(prefix + '_year');
  const month = form.querySelector('[data-spending-month] select');
  // Keep the existing bookmark format and the displayed budget month in sync.
  filters.delete(prefix + '_year');
  filters.delete(prefix + '_month');
  if (period === 'current') return monthUrl('current-month');
  return year && month ? monthUrl(year + '-' + month.value) : new URL(form.action);
}

export function initMonthlyInsights({root, navigate, monthUrl}) {
  dismissPreview?.();
  dismissFilter?.();
  initPayeePreview(root.querySelector('.payee-figure'));
  const report = root.querySelector('[data-monthly-chart]');
  const form = report ? report.querySelector('[data-monthly-insight-filters]')
    : root.querySelector('[data-pace-controls][data-monthly-filter-max-fields]') || root.querySelector('[data-overview-form]')
      || root.querySelector('[data-payee-form]');
  if (form) {
    const spendingForm = form.hasAttribute?.('data-overview-form') || form.hasAttribute?.('data-payee-form');
    if (spendingForm) {
      initOverview(root);
      initSpendingPeriod(form);
    }
    const maxFields = Number(form.dataset?.monthlyFilterMaxFields);
    const limitError = maxFields && form.querySelector('[data-monthly-filter-limit-error]');
    const writeSelections = Array.from((report || form).querySelectorAll('[data-monthly-filter]'), initMonthlyFilter).filter(Boolean);
    form.addEventListener('submit', async event => {
      if (event.defaultPrevented) return;
      event.preventDefault();
      const filters = new URLSearchParams(new FormData(form));
      for (const writeSelection of writeSelections) writeSelection(filters);
      const url = spendingForm ? spendingTarget(form, filters, monthUrl) : new URL(form.action);
      if (limitError) {
        limitError.hidden = filters.size <= maxFields;
        if (!limitError.hidden) return;
      }
      url.search = filters;
      const selectedRadio = form.elements?.namedItem('overview_period') && form.querySelector('input[type="radio"]:focus');
      const focus = selectedRadio ? `input[name="${selectedRadio.name}"]:checked`
        : report ? undefined : spendingForm ? '[data-overview-apply]'
        : event.submitter?.matches('[data-pace-apply-filters]')
        ? '[data-pace-apply-filters]' : '[data-pace-apply]';
      if (!(await navigate(url, focus))) location.assign(url);
    });
  }
  if (!report) return;

  const categoryLabels = new Map(Array.from(
    report.querySelectorAll('[data-monthly-filter="insight_category"] [data-monthly-filter-option]'),
    option => [option.querySelector('input').value, option.querySelector('span').textContent],
  ));
  for (const plot of report.querySelectorAll('.monthly-insight')) {
    initContributorPreview(plot, categoryLabels);
    const controls = [...plot.querySelectorAll('[data-chart-emphasis]')];
    const segments = plot.querySelectorAll('[data-chart-series]');
    let selected = null;
    for (const button of controls) {
      button.disabled = false;
      button.addEventListener('click', () => {
        const series = button.dataset.chartEmphasis;
        selected = selected === series ? null : series;
        for (const control of controls) {
          control.setAttribute('aria-pressed', String(control.dataset.chartEmphasis === selected));
        }
        for (const segment of segments) {
          segment.toggleAttribute('data-chart-dimmed', selected !== null && segment.dataset.chartSeries !== selected);
        }
      });
    }
  }
}

// Use the server-formatted numbers from the accessible table in the chart key.
function initOverview(root) {
  const report = root.querySelector('.overview-breakdown');
  if (!report) return;
  const select = report.querySelector('[data-area-select]');
  const guides = report.querySelectorAll('[data-area-guide]');
  const cells = report.querySelectorAll('[data-area-column]');
  const bands = report.querySelectorAll('[data-area-series]');
  const keys = report.querySelectorAll('button[data-area-key]');
  const rows = report.querySelectorAll('tr[data-area-key]');
  let month, pinned;
  function showMonth(index) {
    if (month === index) return;
    month = select.value = index;
    guides.forEach(line => line.classList.toggle('is-active', month === line.dataset.areaGuide));
    cells.forEach(td => td.classList.toggle('is-active', month === td.dataset.areaColumn));
    keys.forEach((key, i) => {
      const cell = rows[i].cells[Number(index) + 1];
      key.querySelector('strong').textContent = cell.firstChild.textContent.trim() + ' · ' + cell.querySelector('small').textContent;
    });
  }
  function highlight(row) {
    bands.forEach(band => band.classList.toggle('is-muted', row !== undefined && row !== band.dataset.areaSeries));
  }
  function inspect(event) {
    const cell = event.target.closest('[data-area-column], [data-area-month]');
    if (cell) showMonth(cell.dataset.areaColumn ?? cell.dataset.areaMonth);
    const key = event.target.closest('[data-area-key]');
    if (event.type === 'click' && key?.matches('button')) {
      pinned = pinned === key.dataset.areaKey ? undefined : key.dataset.areaKey;
      keys.forEach(item => item.setAttribute('aria-pressed', String(item.dataset.areaKey === pinned)));
    }
    highlight(key?.dataset.areaKey ?? pinned);
  }
  const panels = [...report.querySelectorAll('.overview-scroll')];
  function revealMonth() {
    for (const panel of panels) {
      const guide = panel.querySelector(`[data-area-guide="${select.value}"]`);
      const distance = guide.getBoundingClientRect().left - panel.getBoundingClientRect().left;
      const scaleWidth = panel.querySelector('.overview-scale').offsetWidth;
      panel.scrollLeft += distance - (panel.clientWidth + scaleWidth) / 2;
    }
  }
  select.addEventListener('change', () => {
    showMonth(select.value);
    revealMonth();
  });
  // Match the two timelines without moving the surrounding page on touch or keyboard scroll.
  for (const panel of panels) {
    panel.addEventListener('scroll', () => {
      for (const other of panels) {
        if (Math.abs(other.scrollLeft - panel.scrollLeft) > 1) other.scrollLeft = panel.scrollLeft;
      }
    }, {passive: true});
  }
  report.addEventListener('pointerover', inspect);
  report.addEventListener('pointerleave', () => highlight(pinned));
  report.addEventListener('click', inspect);
  showMonth(select.value);
  report.querySelector('.overview-legend').hidden = false;
  revealMonth();
}

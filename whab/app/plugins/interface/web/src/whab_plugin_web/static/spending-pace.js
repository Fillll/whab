let dismissTrackedDay;

// The plot, tooltip and accessible table share a single set of daily values.
function initDayTracker(form) {
  const plot = form.querySelector('[data-pace-track]');
  if (!plot) return;
  const chart = plot.closest('.pace-chart');
  const tooltip = chart.querySelector('[data-pace-tooltip]');
  const heading = tooltip.querySelector('[data-pace-day]');
  const values = [...tooltip.querySelectorAll('dd')];
  const names = [...tooltip.querySelectorAll('dt')].map(cell => cell.textContent);
  const guide = plot.querySelector('.pace-guide');
  const rows = form.querySelector('.pace-breakdown tbody').rows;
  const days = Number(plot.dataset.paceTrack);
  let day = 1;
  let observers;

  plot.tabIndex = 0;
  plot.setAttribute('role', 'slider');
  plot.setAttribute('aria-label', 'Inspect cumulative spending by day');
  plot.setAttribute('aria-valuemin', '1');
  plot.setAttribute('aria-valuemax', String(days));
  plot.setAttribute('aria-valuenow', String(day));

  function hide() {
    tooltip.hidden = guide.hidden = true;
    plot.removeAttribute('aria-valuetext');
    observers?.abort();
    observers = undefined;
    if (dismissTrackedDay === hide) dismissTrackedDay = undefined;
  }
  function show(next) {
    if (document.documentElement.dataset.amounts === 'hidden') return hide();
    const bounded = Math.max(1, Math.min(days, next));
    if (bounded === day && !tooltip.hidden) return;
    day = bounded;
    if (tooltip.hidden) {
      dismissTrackedDay?.();
      dismissTrackedDay = hide;
      observers = new AbortController();
      const privacy = new MutationObserver(() => {
        if (document.documentElement.dataset.amounts === 'hidden') hide();
      });
      privacy.observe(document.documentElement, {attributes: true, attributeFilter: ['data-amounts']});
      observers.signal.addEventListener('abort', () => privacy.disconnect());
      document.addEventListener('pointerdown', event => {
        if (!plot.contains(event.target)) hide();
      }, {capture: true, signal: observers.signal});
      window.addEventListener('resize', hide, {signal: observers.signal});
    }
    const label = 'Day ' + day;
    const row = rows[day - 1];
    heading.textContent = label;
    const descriptions = values.map((cell, i) => {
      const value = row?.cells[i + 1]?.dataset.paceValue ?? 'No data yet';
      cell.textContent = value;
      return names[i] + ', ' + value;
    });
    plot.setAttribute('aria-valuenow', String(day));
    plot.setAttribute('aria-valuetext', [label, ...descriptions].join('. '));
    guide.style.left = (day / days * 100) + '%';
    tooltip.hidden = guide.hidden = false;
    const x = plot.offsetLeft + plot.clientWidth * day / days;
    const width = tooltip.offsetWidth;
    const left = x + width + 12 <= chart.clientWidth ? x + 12 : x - width - 12;
    tooltip.style.left = Math.max(0, Math.min(chart.clientWidth - width, left)) + 'px';
  }
  function point(event) {
    const bounds = plot.getBoundingClientRect();
    if (bounds.width) show(Math.round((event.clientX - bounds.left) * days / bounds.width));
  }
  plot.addEventListener('pointermove', point);
  plot.addEventListener('pointerdown', event => {
    plot.focus({preventScroll: true});
    point(event);
  });
  plot.addEventListener('pointerleave', event => { if (event.pointerType !== 'touch') hide(); });
  plot.addEventListener('pointercancel', hide);
  plot.addEventListener('blur', hide);
  plot.addEventListener('focus', () => show(day));
  plot.addEventListener('keydown', event => {
    const next = {ArrowLeft: day - 1, ArrowDown: day - 1, ArrowRight: day + 1, ArrowUp: day + 1, Home: 1, End: days}[event.key];
    if (next !== undefined) {
      event.preventDefault();
      show(next);
    } else if (event.key === 'Escape') hide();
  });
}

// Keep the plain GET form and its shareable query usable without JavaScript.
export function initPaceControls(root) {
  dismissTrackedDay?.();
  for (const form of root.querySelectorAll('[data-pace-controls]')) {
    if (form.dataset.ready) continue;
    form.dataset.ready = '1';
    initDayTracker(form);
    const mode = form.elements.pace_mode;
    const field = form.elements.pace_selected;
    const picker = form.querySelector('[data-pace-picker]');
    const input = picker.querySelector('[data-pace-new]');
    const chips = picker.querySelector('[data-pace-chips]');
    const addButton = picker.querySelector('[data-pace-add]');
    const months = new Set(field.value.split(',').map(month => month.trim()).filter(Boolean));
    form.querySelector('[data-pace-fallback]').hidden = true;
    picker.hidden = false;

    function render() {
      field.value = [...months].join(',');
      chips.replaceChildren();
      for (const month of months) {
        const item = document.createElement('li');
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.textContent = month + ' ×';
        remove.setAttribute('aria-label', 'Remove ' + month);
        remove.addEventListener('click', () => {
          months.delete(month);
          render();
          (chips.querySelector('button') || addButton).focus();
        });
        item.append(remove);
        chips.append(item);
      }
    }
    function add() {
      if (!input.reportValidity()) return false;
      if (!input.value) return true;
      months.add(input.value);
      input.value = '';
      input.dispatchEvent(new Event('change'));
      render();
      return true;
    }
    function activate() {
      form.elements.pace_reference.disabled = mode.value !== 'month';
      form.elements.pace_from.disabled = form.elements.pace_to.disabled = mode.value !== 'range';
      field.disabled = input.disabled = !['months', 'selected'].includes(mode.value);
      for (const group of form.querySelectorAll('.insight-month')) {
        group.disabled = group.querySelector('input').disabled;
      }
    }
    addButton.addEventListener('click', add);
    input.form.addEventListener('submit', event => {
      event.preventDefault();
      add();
    });
    form.addEventListener('submit', event => {
      if (!input.disabled && input.value && !add()) event.preventDefault();
    });
    mode.addEventListener('change', activate);
    render();
    activate();
  }
}

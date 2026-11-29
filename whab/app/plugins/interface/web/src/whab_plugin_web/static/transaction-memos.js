/* One reader for the register. Only editor input goes through the row's normal save path. */
export function memoPreview(value) {
  const text = value.trim();
  const newline = text.search(/[\r\n]/);
  return newline < 0 ? text : text.slice(0, newline).trimEnd() + '…';
}

export function initTransactionMemos(root, grid, onClose) {
  const panel = root.querySelector('#transaction-memo-reader');
  if (!panel) return null;
  const title = panel.querySelector('h2');
  const text = panel.querySelector('.transaction-memo-text');
  const editor = panel.querySelector('textarea');
  const edit = panel.querySelector('[data-memo-edit]');
  const scroll = root.querySelector('.transactions-scroll');
  const controller = new AbortController();
  const {signal} = controller;
  let active, openEvents;

  function sync(row) {
    const button = row.querySelector('[data-memo-preview]');
    if (!button) return;
    const field = button.parentElement.querySelector('textarea');
    const summary = memoPreview(field.value);
    const payee = row.dataset.merchant || row.querySelector('[name="merchant"]')?.value || 'transaction';
    button.textContent = summary || '—';
    button.setAttribute('aria-label', (summary ? 'Read memo for ' : 'Add memo for ') + payee);
    button.hidden = false;
    field.hidden = true;
    if (active?.button === button) title.textContent = payee + ' · Memo';
  }

  function close(restoreFocus = false, key, shift = false) {
    if (!active) return;
    const {button, row, changed} = active;
    active = null;
    openEvents.abort();
    button.setAttribute('aria-expanded', 'false');
    panel.hidePopover?.();
    panel.hidden = true;
    text.textContent = '';
    editor.value = '';
    if (restoreFocus && button.isConnected) grid.moveFrom(button.parentElement, key, shift);
    onClose(row, changed);
  }

  function position() {
    if (!active) return;
    const anchor = active.button.getBoundingClientRect();
    const bounds = scroll.getBoundingClientRect();
    const viewport = window.visualViewport;
    const inset = 8;
    const left = (viewport?.offsetLeft || 0) + inset;
    const top = (viewport?.offsetTop || 0) + inset;
    const right = left + (viewport?.width || document.documentElement.clientWidth) - 2 * inset;
    const bottom = top + (viewport?.height || document.documentElement.clientHeight) - 2 * inset;
    if (editor.hidden && (anchor.right <= Math.max(left, bounds.left) || anchor.left >= Math.min(right, bounds.right) ||
        anchor.bottom <= Math.max(top, bounds.top) || anchor.top >= Math.min(bottom, bounds.bottom))) {
      close(); return;
    }
    const below = bottom - anchor.bottom - 4, above = anchor.top - top - 4;
    panel.style.maxWidth = Math.max(0, right - left) + 'px';
    panel.style.maxHeight = Math.max(0, Math.min(bottom - top, Math.max(above, below))) + 'px';
    const y = panel.offsetHeight <= below || below >= above ? anchor.bottom + 4 : anchor.top - 4 - panel.offsetHeight;
    panel.style.left = Math.max(left, Math.min(anchor.left, right - panel.offsetWidth)) + 'px';
    panel.style.top = Math.max(top, Math.min(y, bottom - panel.offsetHeight)) + 'px';
  }

  function beginEdit(replacement) {
    text.hidden = true;
    editor.hidden = false;
    edit.textContent = 'Done';
    panel.removeAttribute('aria-describedby');
    editor.value = active.field.value;
    position();
    editor.focus({preventScroll: true});
    if (replacement !== undefined) {
      editor.value = replacement;
      editor.dispatchEvent(new Event('input', {bubbles: true}));
    }
  }

  function open(button, editing, replacement) {
    close();
    const row = button.closest('tr');
    const field = button.parentElement.querySelector('textarea');
    active = {button, row, field, changed: false};
    sync(row);
    button.setAttribute('aria-expanded', 'true');
    text.textContent = field.value;
    text.hidden = false;
    editor.hidden = true;
    edit.textContent = 'Edit';
    panel.setAttribute('aria-describedby', text.id);
    panel.hidden = false;
    panel.showPopover?.();
    openEvents = new AbortController();
    const options = {capture: true, signal: openEvents.signal};
    const outside = event => { if (!button.contains(event.target) && !panel.contains(event.target)) close(); };
    document.addEventListener('pointerdown', outside, options);
    document.addEventListener('focusin', outside, options);
    document.addEventListener('scroll', position, options);
    window.addEventListener('resize', position, options);
    window.visualViewport?.addEventListener('resize', position, options);
    window.visualViewport?.addEventListener('scroll', position, options);
    if (editing || !field.value.trim()) beginEdit(replacement);
    else {
      position();
      if (active) edit.focus({preventScroll: true});
    }
  }

  root.addEventListener('click', event => {
    const button = event.target.closest('[data-memo-preview]');
    if (button) {
      if (button === active?.button) close(true);
      else open(button, false);
    }
  }, {signal});
  // Roving grid focus can be on the cell or on its button.
  root.addEventListener('keydown', event => {
    if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return;
    const cell = event.target.closest('td.transaction-memo-cell');
    const button = cell?.querySelector('[data-memo-preview]');
    if (!button || button.hidden || (event.key !== 'F2' && event.key.length !== 1)) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.key === ' ') button.click();
    else open(button, true, event.key === 'F2' ? undefined : event.key);
  }, {capture: true, signal});
  edit.addEventListener('click', () => { if (editor.hidden) beginEdit(); else close(true); }, {signal});
  panel.querySelector('[data-memo-close]').addEventListener('click', () => close(true), {signal});
  editor.addEventListener('input', () => {
    active.changed = true;
    active.field.value = editor.value;
    active.field.dispatchEvent(new Event('input', {bubbles: true}));
    sync(active.row);
  }, {signal});
  panel.addEventListener('keydown', event => {
    if (event.isComposing) return;
    if (event.key === 'Escape') { event.preventDefault(); close(true); }
    else if (event.key === 'F2' && editor.hidden) { event.preventDefault(); beginEdit(); }
    else if (event.target === editor && event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      const form = active.field.form;
      close(true, 'ArrowDown');
      if (event.ctrlKey && form) form.requestSubmit();
    } else if (event.key === 'Tab' && (event.target === editor ||
        (event.shiftKey ? event.target === edit : editor.hidden && event.target.matches('[data-memo-close]')))) {
      event.preventDefault(); close(true, 'Tab', event.shiftKey);
    }
  }, {signal});
  return {sync, get open() {return Boolean(active);}, dispose() {controller.abort(); close();}};
}

// Keep the plain GET form and its shareable query usable without JavaScript.
export function initPaceControls(root) {
  for (const form of root.querySelectorAll('[data-pace-controls]')) {
    if (form.dataset.ready) continue;
    form.dataset.ready = '1';
    const mode = form.elements.pace_mode;
    const field = form.elements.pace_selected;
    const picker = form.querySelector('[data-pace-picker]');
    const input = picker.querySelector('[data-pace-new]');
    const chips = picker.querySelector('[data-pace-chips]');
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
          input.focus();
        });
        item.append(remove);
        chips.append(item);
      }
    }
    function add() {
      if (!input.value || !input.reportValidity()) return;
      months.add(input.value);
      input.value = '';
      render();
    }
    function activate() {
      form.elements.pace_reference.disabled = mode.value !== 'month';
      form.elements.pace_from.disabled = form.elements.pace_to.disabled = mode.value !== 'range';
      field.disabled = input.disabled = !['months', 'selected'].includes(mode.value);
    }
    picker.querySelector('[data-pace-add]').addEventListener('click', add);
    form.addEventListener('submit', () => { if (!input.disabled) add(); });
    mode.addEventListener('change', activate);
    render();
    activate();
  }
}

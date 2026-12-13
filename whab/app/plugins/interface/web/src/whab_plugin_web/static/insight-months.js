// Browsers without month inputs expose the element as a text box. Keep its
// name and form association for the same YYYY-MM query used by native pickers.
export function initInsightMonths(root) {
  for (const input of root.querySelectorAll('.pace-controls input[type="month"], .monthly-insight-dates input[type="month"]')) {
    if (input.type === 'month') continue;
    const label = input.closest('label');
    const group = document.createElement('fieldset');
    group.className = `insight-month ${label.className}`;
    const legend = document.createElement('legend');
    legend.textContent = label.textContent.trim();
    const caption = legend.textContent.replace(/ months?$/, '');
    const pair = document.createElement('div');
    const month = document.createElement('select');
    const year = document.createElement('select');
    month.setAttribute('aria-label', caption + ' month');
    year.setAttribute('aria-label', caption + ' year');
    // The extra comparison entry is optional until the user picks a month.
    month.required = !input.hasAttribute('data-pace-new');
    const blank = new Option('—', '');
    blank.disabled = month.required;
    month.add(blank);
    const names = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    names.forEach((name, i) => month.add(new Option(name, String(i + 1).padStart(2, '0'))));
    const first = Number(input.min.slice(0, 4));
    const last = Number(input.max.slice(0, 4));
    for (let y = last; y >= first; y--) year.add(new Option(String(y)));
    const [yyyy, mm] = input.value.split('-');
    year.value = Number(yyyy) >= first && Number(yyyy) <= last ? yyyy : String(last);
    month.value = mm || '';

    function update() {
      for (const option of month.options) {
        if (!option.value) continue;
        const value = year.value + '-' + option.value;
        option.disabled = value < input.min || value > input.max;
      }
      if (!month.value || month.selectedOptions[0].disabled) month.value = '';
      input.value = month.value ? year.value + '-' + month.value : '';
    }
    month.addEventListener('change', update);
    year.addEventListener('change', update);
    // Adding an individual comparison clears the entry but keeps its year.
    input.addEventListener('change', () => { month.value = input.value.slice(5); });
    input.type = 'hidden';
    label.replaceWith(group);
    pair.append(month, year);
    group.append(legend, pair, input);
    update();
  }
}

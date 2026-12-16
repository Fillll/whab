import {access, signOutHere} from './household-auth.js';

function node(tag, text = '', className = '') {
  const item = document.createElement(tag);
  item.className = className;
  item.textContent = text;
  return item;
}

export function initHouseholdAccess({api, getContext, settingsNavigation, requireSavedEdits}) {
  const page = document.querySelector('[data-access]');
  if (getContext().readOnly) {
    const controls = [
      '[data-budget-theme-choice]', '[data-dialog="category-dialog"]', '[data-dialog="account-dialog"]',
      '[data-dialog="account-classification-dialog"]', '[data-add-transaction]', '[data-edit-tags]',
      '[data-transaction-reviewed]', '[data-transfer-unmatch]', '[data-transaction-field]', '[data-select-transaction]',
      '[data-inline-account] :is(input,select,button)', '.budget-assignment input', '.budget-rollover-form input',
      '.assign-form :is(input,button)', '[data-history-snapshot]', '[data-history-apply]', '[data-history-baseline]',
    ].join(',');
    const disable = root => {
      if (root.nodeType !== 1) return;
      if (root.matches(controls)) root.disabled = true;
      for (const element of root.querySelectorAll(controls)) element.disabled = true;
    };
    disable(document.body);
    new MutationObserver(records => {
      for (const record of records) for (const element of record.addedNodes) disable(element);
    }).observe(document.body, {childList: true, subtree: true});
  }
  if (!page) return;
  const local = page.dataset.access === 'local';
  const find = key => page.querySelector(`[data-access-${key}]`);
  const error = find('error'), status = find('status');
  let epoch = 0, recovery;
  function task(work) {
    return async event => {
      event?.preventDefault();
      if (page.hasAttribute('aria-busy')) return;
      const active = epoch;
      page.setAttribute('aria-busy', 'true');
      status.textContent = '';
      error.hidden = true;
      try {await work(() => active === epoch);}
      catch (failure) {
        if (active !== epoch) return;
        error.hidden = false;
        error.textContent = failure.name === 'NotAllowedError' ? 'Passkey canceled or unavailable. Try again, or request a new invitation.' : failure.message;
        error.scrollIntoView({block: 'nearest'});
      } finally {if (active === epoch) page.removeAttribute('aria-busy');}
    };
  }
  function button(label, callback, primary = false) {
    const item = node('button', label, 'button ' + (primary ? 'primary' : 'secondary'));
    item.type = 'button';
    item.addEventListener('click', task(callback));
    return item;
  }
  function row(title, description) {
    const item = node('div', '', 'access-row'), text = node('span');
    text.append(node('strong', title), node('small', description));
    item.append(text);
    return item;
  }
  function section(title) {
    const block = node('section', '', 'budget-section');
    block.append(node('h3', title));
    return block;
  }

  function localControls() {
    const form = find('invite'), budget = find('budget'), role = form.elements.role;
    const dismiss = () => {find('code').value = ''; find('issued').hidden = true;};
    function sync() {
      const demo = budget.value === 'demo';
      find('demo').hidden = !demo;
      if (demo) role.value = 'view';
      role.disabled = demo || Boolean(recovery);
      budget.disabled = form.elements.person.readOnly = Boolean(recovery);
    }
    const reset = () => {
      recovery = undefined;
      form.querySelector('[type=reset]').hidden = find('recovery').hidden = true;
      form.querySelector('[type=submit]').textContent = 'Create invitation';
      queueMicrotask(sync);
    };
    find('dismiss').addEventListener('click', dismiss);
    form.addEventListener('reset', reset);
    budget.addEventListener('change', sync);
    form.addEventListener('submit', task(async current => {
      dismiss();
      const result = await api('/household-access/invite', {
        name: form.elements.person.value.trim(), role: role.value, budgetId: budget.value, replaceId: recovery,
      });
      if (!current()) return;
      form.reset();
      find('issued').hidden = false;
      find('code').value = result.code;
      find('code').select();
    }));
    async function load(current) {
      const data = await api('/household-access');
      if (!current()) return;
      form.reset();
      budget.replaceChildren(new Option('Choose one budget', ''));
      const labels = new Map();
      for (const item of data.budgets) {
        const label = item.name + (item.active ? ' · Startup budget' : '');
        labels.set(item.id, label);
        budget.append(new Option(label, item.id));
      }
      sync();
      find('people').replaceChildren();
      if (!data.people.length) find('people').append(node('p', 'No passkeys enrolled.', 'settings-notice'));
      for (const user of data.people) {
        const detail = {owner: 'Owner', edit: 'Can edit', view: 'View only'}[user.role];
        const item = row(user.name, `${labels.get(user.budgetId) || 'Unavailable'} · ${detail} · ${user.id.slice(0, 6)} · ${user.sessions} active sessions`);
        const actions = node('div', '', 'access-actions');
        actions.append(button('Recover', () => {
          dismiss();
          form.reset();
          recovery = user.id;
          form.elements.person.value = user.name;
          budget.value = user.budgetId;
          role.value = user.role;
          sync();
          form.querySelector('[type=reset]').hidden = find('recovery').hidden = false;
          form.querySelector('[type=submit]').textContent = 'Create recovery invitation';
          form.elements.person.focus();
        }));
        for (const [action, label] of [['revoke', 'Sign out all'], ['remove', 'Remove access']]) {
          actions.append(button(label, async stillOpen => {
            if (!confirm(`${label} for ${user.name}?`)) return;
            await api('/household-access/' + action, {id: user.id});
            await load(stillOpen);
          }));
        }
        item.append(actions);
        find('people').append(item);
      }
    }
    page.addEventListener('close', () => {dismiss(); form.reset(); find('people').replaceChildren(); budget.replaceChildren();});
    return load;
  }

  async function plugins(parent, current) {
    const block = section('Plugins for this budget');
    const state = await api('/access/plugins');
    if (!current()) return;
    const selected = new Set(state.plugins.filter(p => p.enabled).map(p => p.id));
    const message = node('p', '', 'settings-notice');
    message.setAttribute('role', 'status');
    const save = button('Save selection for restart', async stillOpen => {
      await requireSavedEdits();
      block.inert = true;
      try {
        const result = await api('/access/plugins', {revision: state.revision,
          plugins: state.plugins.filter(p => p.editable && selected.has(p.id)).map(p => p.id)}, 'PUT');
        if (!stillOpen()) return;
        state.revision = result.revision;
        state.plugins = result.plugins;
        state.restart = result.restart;
        update();
        message.textContent = result.restart ? 'Saved. Restart WHAB to apply these changes.' : 'Saved.';
      } finally {block.inert = false;}
    }, true);
    function update() {
      const missing = state.plugins.filter(p => selected.has(p.id)).flatMap(p => p.requires.filter(id => !selected.has(id)));
      const dirty = state.plugins.some(p => p.editable && selected.has(p.id) !== p.enabled);
      message.textContent = missing.length ? `Enable required plugins first — ${[...new Set(missing)].join(', ')}.` :
        dirty ? 'Unsaved changes. Running plugins stay active until restart.' :
        state.restart ? 'Saved changes are waiting for restart.' : 'Changes take effect after restarting WHAB.';
      save.disabled = !dirty || Boolean(missing.length);
    }
    for (const p of state.plugins) {
      const label = node('label', '', 'access-plugin plugin-toggle');
      const input = node('input');
      input.type = 'checkbox';
      input.checked = Boolean(p.enabled ?? true);
      input.disabled = !p.editable;
      input.addEventListener('change', () => {if (input.checked) selected.add(p.id); else selected.delete(p.id); update();});
      const copy = node('span');
      copy.append(node('strong', p.display_name), node('small', p.summary));
      label.append(input, copy, node('small', p.required ? 'Required' : !p.editable ? 'Local only' : p.active ? 'Running' : 'Off'));
      block.append(label);
    }
    block.append(message, save);
    parent.append(block);
    update();
    block.scrollIntoView({block: 'start'});
  }

  function browserControls() {
    const member = find('member');
    async function load(current) {
      const user = await access('session');
      if (!current()) return;
      if (!user.signedIn || !user.sessions.some(s => s.current && s.id === getContext().householdSession)) {
        location.replace('/access');
        return;
      }
      member.hidden = false;
      member.replaceChildren();
      const label = user.owner ? 'Budget owner' : user.budget.mode === 'edit' ? 'Can edit' : 'View only';
      member.append(row(user.name, label));
      const budgets = section(user.budget.name);
      budgets.append(button('Switch budget', async () => {
        await requireSavedEdits();
        const here = user.sessions.find(s => s.current);
        if ((await access('sign-out', {id: here.id})).current) signOutHere();
      }));
      if (user.owner && getContext().workspace !== 'demo') {
        const show = button('Manage plugins for current budget', async stillOpen => {
          await plugins(member, stillOpen);
          show.hidden = true;
        });
        budgets.append(show);
      }
      member.append(budgets);
      const sessions = section('Browsers using this passkey');
      for (const session of user.sessions) {
        const item = row(session.current ? 'This browser' : 'Other browser',
          `Signed in ${new Date(session.created * 1000).toLocaleString()} · expires ${new Date(session.expires * 1000).toLocaleDateString()}`);
        item.append(button(session.current ? 'Sign out' : 'Revoke session', async stillOpen => {
          const result = await access('sign-out', {id: session.id});
          if (result.current) signOutHere();
          else await load(stillOpen);
        }));
        sessions.append(item);
      }
      member.append(sessions);
    }
    page.addEventListener('close', () => {member.replaceChildren(); member.hidden = true;});
    return load;
  }

  const load = local ? localControls() : browserControls();
  page.addEventListener('whab:settings-enter', task(load));
  page.addEventListener('close', () => {
    epoch++; page.removeAttribute('aria-busy'); status.textContent = ''; error.hidden = true;
  });
  if (location.hash === '#access') settingsNavigation.open('access-page');
}

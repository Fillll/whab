/* The host verifies every grant and ceremony. Browser keys stay inside the authenticator. */
const encode = data => btoa(String.fromCharCode(...new Uint8Array(data))).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '');
const decode = text => Uint8Array.from(atob(text.replaceAll('-', '+').replaceAll('_', '/')), c => c.charCodeAt(0));

export function publicKeyOptions(options) {
  const key = {...options, challenge: decode(options.challenge)};
  if (options.user) key.user = {...options.user, id: decode(options.user.id)};
  for (const list of ['allowCredentials', 'excludeCredentials']) {
    if (options[list]) key[list] = options[list].map(item => ({...item, id: decode(item.id)}));
  }
  return key;
}

export function publicKeyReply(credential) {
  const response = {};
  for (const key of ['clientDataJSON', 'attestationObject', 'authenticatorData', 'signature', 'userHandle']) {
    if (credential.response[key] != null) response[key] = encode(credential.response[key]);
  }
  return {id: credential.id, rawId: encode(credential.rawId), type: credential.type, response};
}

function node(tag, text = '', className = '') {
  const item = document.createElement(tag);
  item.className = className;
  item.textContent = text;
  return item;
}

async function access(path, body, headers = {}) {
  const response = await fetch('/api/access/' + path, {
    method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined,
    headers: {'Content-Type': 'application/json', ...headers}, cache: 'no-store', redirect: 'error',
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.detail || result.error || 'Reopen Access and sign in again.');
  return result;
}

export function initHouseholdAccess({api, getContext, settingsNavigation, requireSavedEdits, budgetPasswordHeaders}) {
  const page = document.querySelector('[data-access]');
  if (!page) return;
  const local = page.dataset.access === 'local';
  if (!local) window.addEventListener('pageshow', event => {if (event.persisted) location.reload();});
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
  const find = key => page.querySelector(`[data-access-${key}]`);
  const error = find('error'), status = find('status');
  let epoch = 0, pending, recovery;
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
    const form = find('invite'), grants = find('grants'), role = form.elements.role;
    const dismiss = () => {find('code').value = ''; find('issued').hidden = true;};
    const reset = () => {
      recovery = undefined;
      form.querySelector('[type=reset]').hidden = find('recovery').hidden = true;
      form.querySelector('[type=submit]').textContent = 'Create invitation';
      grants.hidden = false;
    };
    find('dismiss').addEventListener('click', dismiss);
    form.addEventListener('reset', reset);
    role.addEventListener('change', () => {grants.hidden = role.value === 'owner';});
    form.addEventListener('submit', task(async current => {
      const choices = [...grants.querySelectorAll('select')].filter(select => select.value);
      const result = await api('/household-access/invite', {
        name: form.elements.person.value.trim(), owner: role.value === 'owner', replaceId: recovery,
        grants: role.value === 'owner' ? {} : Object.fromEntries(choices.map(select => [select.name, select.value])),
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
      grants.replaceChildren();
      for (const budget of data.budgets) {
        const label = node('label', budget.name, 'access-grant');
        const select = node('select');
        select.name = budget.id;
        select.append(new Option('No access', ''), new Option('View only', 'view'), new Option('Can edit', 'edit'));
        label.append(select);
        grants.append(label);
      }
      find('people').replaceChildren();
      if (!data.people.length) find('people').append(node('p', 'No passkeys enrolled.', 'settings-notice'));
      for (const user of data.people) {
        const detail = user.owner ? 'Owner' : `${Object.keys(user.grants).length} private budgets`;
        const item = row(user.name, `${detail} · ${user.sessions} active sessions`);
        const actions = node('div', '', 'access-actions');
        actions.append(button('Recover', () => {
          dismiss();
          form.reset();
          recovery = user.id;
          form.elements.person.value = user.name;
          role.value = user.owner ? 'owner' : 'member';
          grants.hidden = user.owner;
          for (const input of grants.querySelectorAll('select')) input.value = user.grants[input.name] || '';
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
    page.addEventListener('close', () => {dismiss(); form.reset(); find('people').replaceChildren(); grants.replaceChildren();});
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
    const member = find('member'), guest = find('guest');
    const register = find('register'), verify = find('verify');
    function reset() {
      pending = null;
      register.reset();
      verify.hidden = true;
      find('registration').hidden = find('login').hidden = false;
    }
    async function load(current) {
      const user = await access('session');
      if (!current()) return;
      reset();
      guest.hidden = Boolean(user.signedIn);
      member.hidden = !user.signedIn;
      member.replaceChildren();
      if (!user.signedIn) return;
      member.append(row(user.name, user.owner ? 'Installation owner' : 'Household member'));
      const budgets = section('Your budgets');
      const password = node('input');
      password.type = 'password';
      password.autocomplete = 'off';
      password.placeholder = 'Budget password, if needed';
      password.setAttribute('aria-label', password.placeholder);
      const select = node('select');
      select.setAttribute('aria-label', 'Budget to open');
      for (const item of user.budgets) {
        const active = item.id === getContext().budgetId;
        const label = item.id === 'demo' ? 'Fictional Demo' : {shared: 'Shared', edit: 'Can edit', view: 'View only'}[item.mode];
        select.append(new Option(`${item.name} · ${label}${active ? ' · Current budget' : ''}`, item.id, active, active));
      }
      select.addEventListener('change', () => {password.value = '';});
      const controls = node('div', '', 'modal-form access-open');
      const destination = node('label', 'Budget to open');
      destination.append(select);
      const unlock = node('label', 'Budget password, if needed');
      password.placeholder = '';
      unlock.append(password);
      controls.append(destination, unlock, button('Open selected budget', async stillOpen => {
        await requireSavedEdits();
        const headers = budgetPasswordHeaders(password.value);
        password.value = '';
        const result = await access('open', {id: select.value}, headers);
        if (stillOpen()) location.assign(result.url);
      }, true));
      budgets.append(controls);
      if (user.owner && getContext().workspace !== 'demo') {
        const show = button('Manage plugins for current budget', async stillOpen => {
          await plugins(member, stillOpen);
          show.hidden = true;
        });
        budgets.append(show);
      }
      member.append(budgets);
      const sessions = section('Signed-in browsers');
      for (const session of user.sessions) {
        const item = row(session.current ? 'This browser' : 'Other browser',
          `Signed in ${new Date(session.created * 1000).toLocaleString()} · expires ${new Date(session.expires * 1000).toLocaleDateString()}`);
        item.append(button(session.current ? 'Sign out' : 'Revoke session', async stillOpen => {
          const result = await access('sign-out', {id: session.id});
          if (result.current) location.replace('/');
          else await load(stillOpen);
        }));
        sessions.append(item);
      }
      member.append(sessions);
    }
    async function prove(current, code) {
      if (!window.PublicKeyCredential || !navigator.credentials) throw new Error('Open this HTTPS site in a browser that supports passkeys.');
      const challenge = pending || await access('begin', {code, remember: find('trust').checked});
      if (!current()) return;
      pending = null;
      register.reset();
      const publicKey = publicKeyOptions(challenge.options);
      const credential = challenge.create ? await navigator.credentials.create({publicKey}) : await navigator.credentials.get({publicKey});
      if (!current()) return;
      const result = await access('finish', {credential: publicKeyReply(credential)});
      if (!current()) return;
      if (result.signedIn) {await load(current); return;}
      pending = result;
      verify.hidden = false;
      find('registration').hidden = find('login').hidden = true;
      status.textContent = 'Verify once to finish setting up your passkey.';
      verify.focus();
    }
    find('login').addEventListener('click', task(current => prove(current)));
    verify.addEventListener('click', task(current => prove(current).catch(failure => {reset(); throw failure;})));
    register.addEventListener('submit', task(current => prove(current, register.elements.code.value.trim())));
    page.addEventListener('close', () => {reset(); find('trust').checked = false; member.replaceChildren(); member.hidden = guest.hidden = true;});
    return load;
  }

  const load = local ? localControls() : browserControls();
  page.addEventListener('whab:settings-enter', task(load));
  page.addEventListener('close', () => {
    epoch++; page.removeAttribute('aria-busy'); status.textContent = ''; error.hidden = true;
  });
  if (location.hash === '#access') settingsNavigation.open('access-page');
}

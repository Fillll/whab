import {access, budgetPasswordHeaders, matchesBudgetKey, publicKeyOptions, publicKeyReply, signOutHere} from './household-auth.js';
import {setupRequests} from './household-setup.js';
import {watchSession} from './household-session.js';

const byId = id => document.getElementById(id);
const main = document.querySelector('main'), openForm = byId('open');
const guest = byId('guest'), member = byId('member'), prove = byId('prove');
const login = byId('login'), setup = byId('setup');
const status = byId('status'), error = byId('error');
let pending, session, budget, bookmark, busy = false;
const pairing = setupRequests({run, promptFor});

// Remove identifiers saved by earlier versions on this dedicated household origin.
for (const [kind, prefix] of [['localStorage', 'whab.sidebar-order.v1:'], ['sessionStorage', 'whab-history-intent:']]) {
  try {
    const storage = window[kind];
    for (const key of Object.keys(storage)) if (key.startsWith(prefix)) storage.removeItem(key);
  } catch { /* Storage may be disabled. */ }
}

function run(work) {
  return async event => {
    event?.preventDefault();
    if (busy) return;
    busy = true;
    status.textContent = error.textContent = '';
    main.setAttribute('aria-busy', 'true');
    try {await work();}
    catch (failure) {
      pending = null;
      if (pairing.active()) pairing.clear();
      prove.hidden = true;
      byId('start').hidden = false;
      error.textContent = failure.name === 'NotAllowedError' ?
        'Passkey canceled or unavailable. Try signing in, or ask for a new code.' : failure.message;
      error.scrollIntoView({block: 'nearest'});
    } finally {
      busy = false;
      main.removeAttribute('aria-busy');
    }
  };
}

async function openBudget() {
  const headers = budgetPasswordHeaders(byId('password').value);
  byId('password').value = '';
  const result = await access('open', {id: budget.id}, headers);
  // The server only serves this document at /, /access and recognized page paths.
  // Revisit the exact same page, query and fragment only for its authorized ledger.
  if (bookmark) location.reload();
  else location.replace(result.url);
}

async function load(afterLogin = false) {
  const user = await access('session');
  if (!user.signedIn) {
    if (afterLogin) throw new Error('This browser needs cookies to stay signed in.');
    login.disabled = byId('request').disabled = setup.querySelector('button').disabled = false;
    pairing.resume();
    return;
  }
  if (!afterLogin) pairing.clear();
  guest.hidden = true;
  member.hidden = false;
  session = user.sessions.find(item => item.current);
  if (!session) return location.replace('/access');
  budget = user.budget;
  const [, section, key] = location.pathname.split('/');
  const requested = section === 'budgets';
  bookmark = requested && matchesBudgetKey(budget, key);
  const mismatch = requested && !bookmark;
  byId('budget').textContent = mismatch ? 'Choose a different passkey' : budget.name;
  byId('welcome').textContent = mismatch ? 'This passkey can’t open that link. Switch budget to use its matching passkey.' : 'Signed in as ' + user.name;
  openForm.hidden = mismatch;
  if (!mismatch && (bookmark || afterLogin || location.pathname === '/')) {
    try {return await openBudget();}
    catch (failure) {
      watchSession(session.id, session.expires);
      throw failure;
    }
  }
  watchSession(session.id, session.expires);
  if (mismatch) byId('switch').focus();
}

function promptFor(challenge, label, hint) {
  pending = challenge;
  byId('start').hidden = true;
  prove.hidden = false;
  prove.textContent = label;
  status.textContent = hint;
  prove.focus();
}

async function authenticate(challenge) {
  const publicKey = publicKeyOptions(challenge.options);
  const credential = challenge.create ? await navigator.credentials.create({publicKey}) : await navigator.credentials.get({publicKey});
  const result = await access('finish', {credential: publicKeyReply(credential)});
  if (result.signedIn) {
    pairing.clear();
    try {new BroadcastChannel('whab-access').postMessage('signed-in');} catch {}
    await load(true);
  } else {
    promptFor(result, pairing.active() ? 'Verify and open budget' : 'Verify new passkey',
      'Verify once with your new passkey to finish setup.');
  }
}

async function begin(setupMode) {
  if (!window.PublicKeyCredential || !navigator.credentials) throw new Error('Open this HTTPS site in a browser that supports passkeys.');
  const code = setupMode ? byId('code').value.trim() : undefined;
  setup.reset();
  const challenge = await access('begin', {code, remember: byId('remember').checked});
  // A fresh tap starts each setup step, even if a network request consumed activation.
  if (challenge.create) promptFor(challenge, 'Create passkey', 'Use this device to create your passkey.');
  else if (!navigator.userActivation?.isActive) promptFor(challenge, 'Continue with passkey', 'Confirm sign-in on this device.');
  else await authenticate(challenge);
}

login.addEventListener('click', run(() => begin(false)));
setup.addEventListener('submit', run(() => begin(true)));
prove.addEventListener('click', run(() => authenticate(pending)));
openForm.addEventListener('submit', run(openBudget));
byId('switch').addEventListener('click', run(async () => {
  if (session) await access('sign-out', {id: session.id});
  signOutHere(location.pathname.startsWith('/budgets/'));
}));
byId('logout').addEventListener('click', run(async () => {
  if (session) await access('sign-out', {id: session.id});
  signOutHere();
}));
window.addEventListener('pagehide', () => {
  setup.reset();
  openForm.reset();
  document.documentElement.hidden = true;
});
window.addEventListener('pageshow', event => {if (event.persisted) location.reload();});
run(load)();

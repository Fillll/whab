/* Only the shareable reference lives in this tab. The browser holds the HttpOnly binding. */
import {access} from './household-auth.js';

export function setupRequests({run, promptFor}) {
  const get = id => document.getElementById(id);
  const root = get('pairing'), reference = get('reference'), status = get('status');
  const waiting = get('waiting'), review = get('approval');
  let current, approval, timer, deadline;

  const storageKey = 'whab.pending-setup';
  function save(started) {
    // No binding, person, budget, role, verification options or private code in Web Storage.
    try {sessionStorage.setItem(storageKey, JSON.stringify({reference: current.reference, deadline, started}));}
    catch { /* The current page still works without storage. */ }
  }
  function clear(keepReference = false) {
    if (!keepReference) {
      try {sessionStorage.removeItem(storageKey);} catch {}
    }
    clearInterval(timer);
    root.hidden = get('cancel').hidden = review.hidden = true;
    get('start').hidden = false;
    get('trust-setup').checked = false;
    reference.value = '';
    for (const id of ['recipient', 'approved-budget', 'approved-role', 'remaining']) get(id).textContent = '';
    current = approval = null;
  }

  function tick() {
    const seconds = Math.ceil((deadline - Date.now()) / 1000);
    if (seconds <= 0) {
      clear();
      get('prove').hidden = true;
      status.textContent = 'Setup request expired. Start again for a new reference.';
      return;
    }
    get('remaining').textContent = 'Expires in ' + Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
  }

  function resume() {
    let stored;
    try {stored = JSON.parse(sessionStorage.getItem(storageKey));} catch {}
    if (!stored) return;
    if (stored.started || !Number.isFinite(stored.deadline) || stored.deadline <= Date.now() ||
        !/^[A-HJ-NP-Z2-9]{4}(-[A-HJ-NP-Z2-9]{4}){2}$/.test(stored.reference)) {
      clear();
      status.textContent = 'Setup interrupted or expired. Request a new reference.';
      return;
    }
    show(stored.reference, stored.deadline);
  }

  function show(ref, until) {
    current = {reference: ref};
    reference.value = ref;
    deadline = until;
    get('setup').reset();
    get('start').hidden = true;
    get('trust-setup').checked = get('remember').checked;
    waiting.hidden = root.hidden = get('cancel').hidden = false;
    tick();
    timer = setInterval(tick, 1000);
    waiting.querySelector('h1').focus();
  }

  get('request').addEventListener('click', run(async () => {
    if (!window.PublicKeyCredential || !navigator.credentials) throw new Error('This browser needs passkey support.');
    const result = await access('setup/request', {});
    show(result.reference, Date.now() + result.seconds * 1000);
    save(false);
  }));

  get('copy').addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(reference.value);
      status.textContent = 'Reference copied.';
    } catch {
      reference.focus();
      reference.select();
      status.textContent = 'Use Copy to share the selected reference.';
    }
  });

  get('review').addEventListener('click', run(async () => {
    const result = await access('setup/review', current);
    if (!current) return;
    if (!result.approval) {
      status.textContent = 'Waiting for approval. Check again after the owner confirms.';
      return;
    }
    approval = result.approval;
    get('recipient').textContent = approval.name;
    get('approved-budget').textContent = approval.budget;
    get('approved-role').textContent = {view: 'View only', edit: 'Can edit', owner: 'Owner · Can edit and manage plugins'}[approval.role];
    waiting.hidden = true;
    review.hidden = false;
    review.querySelector('h1').focus();
  }));

  get('confirm').addEventListener('click', run(async () => {
    save(true);
    const options = await access('setup/confirm', {...current, ...approval, remember: get('trust-setup').checked});
    if (!current) return;
    review.hidden = true;
    promptFor(options, 'Create passkey', 'Create the passkey for the budget you confirmed.');
  }));
  get('cancel').addEventListener('click', run(async () => {
    const request = current;
    clear();
    get('prove').hidden = true;
    await access('setup/cancel', request);
    status.textContent = 'Request canceled.';
    get('request').focus();
  }));

  window.addEventListener('pagehide', () => {
    // Sign-out can already have removed the entire document.
    if (current && root.isConnected) clear(true);
  });
  document.addEventListener('visibilitychange', () => {
    if (!current) return;
    if (!document.hidden) tick();
    review.style.visibility = document.hidden ? 'hidden' : '';
  });
  try {
    const channel = new BroadcastChannel('whab-access');
    channel.onmessage = () => {
      if (current) {
        clear();
        location.reload();
      }
    };
  } catch { /* The server also checks the browser binding and session at each step. */ }
  return {clear, resume, active: () => Boolean(current)};
}

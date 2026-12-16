/* A budget document belongs to one verified browser session, including history restores. */
export function watchSession(householdSession, sessionExpires) {
  let closed = false, paused = false, probe;
  function conceal() {
    document.documentElement.hidden = true;
    probe?.abort();
    probe = null;
  }
  function leave() {
    if (closed || paused || !document.documentElement.childElementCount) return;
    closed = true;
    conceal();
    document.documentElement.replaceChildren();
    location.replace('/access');
  }
  async function check() {
    if (closed || paused || document.hidden || probe) return;
    const attempt = new AbortController();
    probe = attempt;
    const stop = setTimeout(() => attempt.abort(), 8000);
    try {
      const response = await fetch('/api/access/status', {cache: 'no-store', redirect: 'error', signal: attempt.signal});
      const current = response.ok && (await response.json()).session === householdSession;
      if (probe !== attempt) return;
      if (!current) return leave();
      if (!closed && !paused && !document.hidden) document.documentElement.hidden = false;
    } catch {
      // WebKit also cancels in-flight requests on reload. Hide until the next
      // verified response without redirecting over the pending navigation.
      if (probe === attempt) conceal();
    } finally {
      clearTimeout(stop);
      if (probe === attempt) probe = null;
    }
  }
  try {
    const channel = new BroadcastChannel('whab-access');
    channel.onmessage = leave;
  } catch { /* Visibility, expiry and server checks also work without messaging. */ }
  window.addEventListener('pagehide', () => {paused = true; conceal();});
  window.addEventListener('pageshow', event => {
    if (event.persisted) {paused = false; check();}
  });
  window.addEventListener('whab:access-check', check);
  document.addEventListener('visibilitychange', () => document.hidden ? conceal() : check());
  window.addEventListener('focus', check);
  window.addEventListener('online', check);
  setInterval(check, 15000);
  function expiry() {
    const remaining = sessionExpires * 1000 - Date.now();
    if (!(remaining > 0)) return leave();
    setTimeout(expiry, Math.min(remaining, 2147483647));
  }
  expiry();
  check();
}

const context = document.getElementById('whab-context');
if (context) {
  const {householdSession, sessionExpires} = JSON.parse(context.textContent);
  watchSession(householdSession, sessionExpires);
}

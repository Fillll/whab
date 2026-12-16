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

// The original ledger's permanent URL uses "home", even when its display name changes.
export function matchesBudgetKey(budget, key) {
  return key === budget.key || key === (budget.id === 'default' ? 'home' : budget.id);
}

export function budgetPasswordHeaders(password) {
  if (!password) return {};
  const bytes = new TextEncoder().encode(password);
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return {'X-Budget-Password': btoa(binary), 'X-Budget-Password-Encoding': 'base64'};
}

export async function access(path, body, headers = {}) {
  const response = await fetch('/api/access/' + path, {
    method: body ? 'POST' : 'GET', body: body ? JSON.stringify(body) : undefined,
    headers: {'Content-Type': 'application/json', ...headers}, cache: 'no-store', redirect: 'error',
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.detail || result.error || 'Reopen Access and sign in again.');
  return result;
}

export function signOutHere(keepBookmark = false) {
  document.documentElement.replaceChildren();
  try {new BroadcastChannel('whab-access').postMessage('signed-out');} catch {}
  if (keepBookmark) location.reload();
  else location.replace('/');
}

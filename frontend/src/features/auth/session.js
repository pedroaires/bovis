import { reactive } from 'vue';

const SESSION_KEY = 'bovis.auth.session';

function readStoredSession() {
  if (typeof window === 'undefined') return null;

  try {
    const stored = window.sessionStorage.getItem(SESSION_KEY);
    if (!stored) return null;

    const session = JSON.parse(stored);
    if (!session?.access_token || !session?.refresh_token) {
      window.sessionStorage.removeItem(SESSION_KEY);
      return null;
    }
    return session;
  } catch {
    window.sessionStorage.removeItem(SESSION_KEY);
    return null;
  }
}

export const authState = reactive({
  user: readStoredSession()?.user ?? null,
});

export function getSession() {
  return readStoredSession();
}

export function hasSession() {
  const session = readStoredSession();
  return Boolean(session?.access_token && session?.refresh_token);
}

export function saveSession(session) {
  if (typeof window === 'undefined') return;

  window.sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
  authState.user = session.user ?? null;
}

export function clearSession() {
  if (typeof window !== 'undefined') {
    window.sessionStorage.removeItem(SESSION_KEY);
  }
  authState.user = null;
}

import api from '@/services/api';
import { clearSession, getSession, saveSession } from './session';

export async function signIn(credentials) {
  const response = await api.login(credentials);
  saveSession(response.data);
  return response.data.user;
}

export async function signOut() {
  const session = getSession();
  try {
    if (session?.refresh_token) {
      await api.logout(session.refresh_token);
    }
  } catch {
    // Local logout should still complete if the API is temporarily unavailable.
  } finally {
    clearSession();
  }
}

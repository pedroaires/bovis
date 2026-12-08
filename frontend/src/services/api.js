import axios from 'axios';
import { clearSession, getSession, saveSession } from '@/features/auth/session';

const baseURL = process.env.VUE_APP_API_URL || 'http://localhost:8000/api/v1';
const apiClient = axios.create({
  baseURL,
  headers: {
    'Content-Type': 'application/json',
  },
});

let refreshRequest = null;

function redirectToLogin() {
  clearSession();
  if (typeof window !== 'undefined' && window.location.pathname !== '/login') {
    window.location.assign('/login');
  }
}

async function refreshSession() {
  if (!refreshRequest) {
    const session = getSession();
    if (!session?.refresh_token) {
      throw new Error('No refresh token is available.');
    }

    refreshRequest = axios
      .post(`${baseURL}/auth/refresh`, { refresh_token: session.refresh_token })
      .then(({ data }) => {
        saveSession(data);
        return data;
      })
      .finally(() => {
        refreshRequest = null;
      });
  }

  return refreshRequest;
}

apiClient.interceptors.request.use((config) => {
  const accessToken = getSession()?.access_token;
  if (accessToken) {
    config.headers.Authorization = `Bearer ${accessToken}`;
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const request = error.config;
    const authLifecycleCall = ['/auth/login', '/auth/refresh', '/auth/logout']
      .some((path) => request?.url?.includes(path));
    if (error.response?.status !== 401 || !request || authLifecycleCall) {
      return Promise.reject(error);
    }

    if (request._retried) {
      redirectToLogin();
      return Promise.reject(error);
    }

    request._retried = true;
    try {
      const session = await refreshSession();
      request.headers.Authorization = `Bearer ${session.access_token}`;
      return apiClient(request);
    } catch (refreshError) {
      redirectToLogin();
      return Promise.reject(refreshError);
    }
  },
);

export function getApiErrorMessage(error, fallback = 'A solicitação falhou.') {
  const problem = error?.response?.data;
  let message = fallback;
  if (typeof problem?.detail === 'string' && problem.detail.trim()) {
    message = problem.detail;
  } else if (typeof problem?.title === 'string' && problem.title.trim()) {
    message = problem.title;
  }
  const reference = [problem?.code, problem?.requestId].filter(Boolean).join(' / ');
  return reference ? `${message} (referência: ${reference})` : message;
}

export function createIdempotencyKey() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export async function fetchAllPages(fetchPage, params = {}) {
  const items = [];
  let page = 1;
  let size = params.size || 100;
  let total = 0;
  let hasNextPage = true;

  while (hasNextPage) {
    const response = await fetchPage({ ...params, page, size });
    const result = response.data;
    const pageItems = result.items ?? [];
    items.push(...pageItems);
    total = result.total ?? items.length;
    size = result.size || size;
    hasNextPage = pageItems.length > 0 && items.length < total;
    page += 1;
  }

  return { items, total };
}

export default {
  async login(credentials) {
    return apiClient.post('/auth/login', credentials);
  },
  async logout(refreshToken) {
    return apiClient.post('/auth/logout', { refresh_token: refreshToken });
  },
  async getCurrentUser() {
    return apiClient.get('/auth/me');
  },
  async getCattle(params = {}) {
    return apiClient.get('/cattle', { params });
  },
  async getTransactionsList(params = {}) {
    return apiClient.get('/transactions', { params });
  },
  async createCompra(compraRequest, idempotencyKey) {
    return apiClient.post('/transactions/purchases', compraRequest, {
      headers: { 'Idempotency-Key': idempotencyKey },
    });
  },
  async createVenda(vendaRequest, idempotencyKey) {
    return apiClient.post('/transactions/sales', vendaRequest, {
      headers: { 'Idempotency-Key': idempotencyKey },
    });
  },
  async createWeighingBatch(weighingRequest, idempotencyKey) {
    return apiClient.post('/weighings/batch', weighingRequest, {
      headers: { 'Idempotency-Key': idempotencyKey },
    });
  },
  async fetchCattlePerformance(params) {
    return apiClient.get('/weighings/herd-summary', { params })
  },
  async fetchCattleWeightHistoryById(cattleId, params = {}) {
    return apiClient.get(`/weighings/cattle/${cattleId}/history`, { params });
  },
  async fetchRacas(params = {}) {
    return apiClient.get('/breeds', { params });
  },
  async getTransacaoById(transactionId) {
    return apiClient.get(`/transactions/${transactionId}`);
  },
  async updateTransaction(transactionId, transactionRequest) {
    return apiClient.patch(
      `/transactions/${transactionId}/metadata`,
      transactionRequest,
    );
  },
  async fetchGroupedWeighings(params = {}) {
    return apiClient.get('/weighings/groups', { params });
  },
  async fetchIndividualWeighingsByDate(date, params = {}) {
    return apiClient.get(`/weighings/groups/${date}/weighings`, { params });
  },
  async updateGroupedWeighingDate(oldDate, newDate) {
    return apiClient.post(
      '/weighings/groups/date-change',
      { newDate },
      { params: { group_date: oldDate } },
    );
  },
  async updateIndividualWeighing(weighingId, payload) {
    return apiClient.patch(`/weighings/${weighingId}`, payload);
  },
  async deleteIndividualWeighing(weighingId, payload) {
    return apiClient.delete(`/weighings/${weighingId}`, { data: payload });
  },
  async deleteGroupedWeighing(groupDate, reason) {
    return apiClient.delete('/weighings/groups', {
      params: { group_date: groupDate },
      ...(reason ? { data: { reason } } : {}),
    });
  },
  async generateWeightMatrix({ dates, cattleIds } = {}) {
    const params = new URLSearchParams();
    dates?.forEach((date) => params.append('dates', date));
    cattleIds?.forEach((cattleId) => params.append('cattle_ids', cattleId));
    return apiClient.get('/weighings/matrix', { params });
  },
  async exportWeightComparison(request) {
    return apiClient.post('/weighings/matrix/export', request, { responseType: 'blob' });
  },
  downloadFile(data, filename) {
    const url = URL.createObjectURL(data);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
    URL.revokeObjectURL(url);
  },
};

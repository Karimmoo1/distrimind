/** Shared FastAPI contract client. No business logic lives in the frontend. */

export const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000/api/v1"
).replace(/\/$/, "");

export class ApiError extends Error {
  constructor(message, { status = 0, code = "API_ERROR", details = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export const SESSION_EXPIRED_MESSAGE = "Your session expired. Please log in again.";

/** A 401 from the API: the access token is missing, invalid or expired. */
export function isSessionExpired(error) {
  return error instanceof ApiError && error.status === 401;
}

function withParams(path, params) {
  const entries = Object.entries(params || {}).filter(
    ([, value]) => value !== undefined && value !== null && value !== "",
  );
  if (!entries.length) return path;
  const query = new URLSearchParams(
    entries.map(([key, value]) => [key, String(value)]),
  ).toString();
  return `${path}?${query}`;
}

export async function request(path, { method = "GET", body, token, params, signal } = {}) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;

  let response;
  try {
    response = await fetch(`${API_BASE_URL}${withParams(path, params)}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    throw new ApiError(`Cannot reach the API: ${error.message}`, { code: "NETWORK_ERROR" });
  }

  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new ApiError(`Invalid API response (HTTP ${response.status})`, {
      status: response.status,
    });
  }

  if (response.status >= 400) {
    const error = (payload && payload.error) || {};
    throw new ApiError(error.message || `API error (${response.status})`, {
      status: response.status,
      code: error.code || "API_ERROR",
      details: error.details || null,
    });
  }
  if (!payload || !("data" in payload)) {
    throw new ApiError("API response is missing the data envelope", {
      status: response.status,
    });
  }
  return payload.data;
}

export const api = {
  login: (email, password) =>
    request("/auth/login", { method: "POST", body: { email, password } }),
  signup: (payload) => request("/auth/signup", { method: "POST", body: payload }),
  me: (token) => request("/auth/me", { token }),

  conversations: (token) => request("/chat/conversations", { token }),
  createConversation: (token, payload) =>
    request("/chat/conversations", { method: "POST", token, body: payload }),
  deleteConversation: (token, id) =>
    request(`/chat/conversations/${id}`, { method: "DELETE", token }),
  messages: (token, id) => request(`/chat/conversations/${id}/messages`, { token }),
  sendMessage: (token, id, payload) =>
    request(`/chat/conversations/${id}/messages`, { method: "POST", token, body: payload }),
  runExecution: (token, id) =>
    request(`/chat/executions/${id}/run`, { method: "POST", token }),
  execution: (token, id) => request(`/chat/executions/${id}`, { token }),

  approvals: (token, status) => request("/approvals", { token, params: { status } }),
  approval: (token, id) => request(`/approvals/${id}`, { token }),
  // decision must be "approve" or "reject": the backend has only these two routes.
  decideApproval: async (token, id, decision, reason) => {
    if (decision !== "approve" && decision !== "reject") {
      throw new ApiError('decision must be "approve" or "reject"', { code: "BAD_DECISION" });
    }
    return request(`/approvals/${id}/${decision}`, { method: "POST", token, body: { reason } });
  },

  askAgent: (token, slug, question, metadata = {}) =>
    request(`/agents/${slug}/ask`, { method: "POST", token, body: { question, metadata } }),
  business: (token, resource, params) =>
    request(`/business/${resource}`, { token, params }),
};

import axios from "axios";

// VITE_API_BASE (dashboard/.env) -- empty by default, so the same build works when served
// by FastAPI at / and in `npm run dev` (Vite proxies /api and /static to :8000).
export const API_BASE = (import.meta.env.VITE_API_BASE || "").replace(/\/$/, "");

const http = axios.create({ baseURL: API_BASE + "/api", timeout: 120000 });

export const asset = (path) => API_BASE + path;

export function errorText(err) {
  const d = err?.response?.data;
  if (d?.message) return `${d.code ? d.code.replace(/_/g, " ") + ": " : ""}${d.message}`;
  if (d?.detail) return typeof d.detail === "string" ? d.detail : JSON.stringify(d.detail);
  return err?.message || "request failed";
}

export const api = {
  health: () => http.get("/health").then((r) => r.data),
  summary: () => http.get("/summary").then((r) => r.data),
  resources: (params) => http.get("/resources", { params }).then((r) => r.data),
  resource: (id) => http.get(`/resources/${encodeURIComponent(id)}`).then((r) => r.data),
  metrics: (id, days = 14) =>
    http.get(`/resources/${encodeURIComponent(id)}/metrics`, { params: { days } }).then((r) => r.data),
  recommendations: (params) => http.get("/recommendations", { params }).then((r) => r.data),
  approve: (id, by) => http.post(`/recommendations/${id}/approve`, { by }).then((r) => r.data),
  reject: (id, by) => http.post(`/recommendations/${id}/reject`, { by }).then((r) => r.data),
  execute: (id, by) => http.post(`/recommendations/${id}/execute`, { by }).then((r) => r.data),
  actions: () => http.get("/actions").then((r) => r.data),
  undo: (id, by) => http.post(`/actions/${id}/undo`, { by }).then((r) => r.data),
  job: (name) => http.post(`/jobs/${name}`).then((r) => r.data),
  model: () => http.get("/model").then((r) => r.data),
};

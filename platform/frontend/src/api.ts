// API client: access token kept in memory only; refresh token is an httpOnly cookie rotated by the server.
import { getLang, t } from "./i18n";
export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export type User = { id: number; username: string; role: "admin" | "analyst"; is_active: boolean };
type TokenResponse = { access_token: string; expires_in: number; user: User };

let accessToken: string | null = null;
let refreshing: Promise<User | null> | null = null;
let onSessionLost: () => void = () => {};

export function setSessionLostHandler(fn: () => void) {
  onSessionLost = fn;
}

const XHR_HEADER = { "X-Requested-With": "XMLHttpRequest" };
const xhr = () => ({ ...XHR_HEADER, "Accept-Language": getLang() });

export async function login(username: string, password: string): Promise<User> {
  const r = await fetch("/api/auth/login", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...xhr() },
    body: JSON.stringify({ username, password }),
  });
  if (!r.ok) throw new ApiError(r.status, await errorMessage(r));
  const body = (await r.json()) as TokenResponse;
  accessToken = body.access_token;
  return body.user;
}

export function refreshSession(): Promise<User | null> {
  if (!refreshing) {
    refreshing = fetch("/api/auth/refresh", { method: "POST", credentials: "include", headers: xhr() })
      .then(async (r) => {
        if (!r.ok) {
          accessToken = null;
          return null;
        }
        const body = (await r.json()) as TokenResponse;
        accessToken = body.access_token;
        return body.user;
      })
      .catch(() => null)
      .finally(() => {
        refreshing = null;
      });
  }
  return refreshing;
}

export async function logout(): Promise<void> {
  await fetch("/api/auth/logout", { method: "POST", credentials: "include", headers: xhr() }).catch(() => undefined);
  accessToken = null;
}

async function errorMessage(r: Response): Promise<string> {
  try {
    const body = await r.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return t("Invalid request");
  } catch {
    /* not JSON */
  }
  return t("Request failed");
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const send = () =>
    fetch(`/api${path}`, {
      ...init,
      credentials: "include",
      headers: {
        ...(typeof init.body === "string" ? { "Content-Type": "application/json" } : {}),
        ...(init.headers || {}),
        ...xhr(),
        ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      },
    });
  let r = await send();
  if (r.status === 401 && (await refreshSession())) r = await send();
  if (r.status === 401) {
    onSessionLost();
    throw new ApiError(401, t("Your session has expired. Please sign in again."));
  }
  if (!r.ok) throw new ApiError(r.status, await errorMessage(r));
  if (r.status === 204) return undefined as T;
  const type = r.headers.get("content-type") || "";
  return (type.includes("application/json") ? r.json() : r.blob()) as Promise<T>;
}

export function query(params: Record<string, string | number | undefined | null>): string {
  const q = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  });
  const s = q.toString();
  return s ? `?${s}` : "";
}

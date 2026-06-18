import AsyncStorage from "@react-native-async-storage/async-storage";

const DEFAULT_BASE_URL = "https://a-razumov-assist.replit.app/dashboard";

const STORAGE = {
  baseUrl: "@razumov/baseUrl",
  cookie: "@razumov/cookie",
  telegramId: "@razumov/telegramId",
};

let cachedBaseUrl: string | null = null;
let cachedCookie: string | null = null;

export async function getBaseUrl(): Promise<string> {
  if (cachedBaseUrl) return cachedBaseUrl;
  let v = await AsyncStorage.getItem(STORAGE.baseUrl);
  if (v === "https://a-razumov-assist.replit.app") {
    v = DEFAULT_BASE_URL;
    await AsyncStorage.setItem(STORAGE.baseUrl, v);
  }
  cachedBaseUrl = v || DEFAULT_BASE_URL;
  return cachedBaseUrl;
}

export async function setBaseUrlValue(url: string): Promise<void> {
  cachedBaseUrl = url;
  await AsyncStorage.setItem(STORAGE.baseUrl, url);
}

export async function getCookie(): Promise<string | null> {
  if (cachedCookie !== null) return cachedCookie;
  const v = await AsyncStorage.getItem(STORAGE.cookie);
  cachedCookie = v;
  return v;
}

export async function setCookie(cookie: string | null): Promise<void> {
  cachedCookie = cookie;
  if (cookie) await AsyncStorage.setItem(STORAGE.cookie, cookie);
  else await AsyncStorage.removeItem(STORAGE.cookie);
}

export async function getTelegramId(): Promise<string | null> {
  return AsyncStorage.getItem(STORAGE.telegramId);
}

export async function setTelegramId(tid: string | null): Promise<void> {
  if (tid) await AsyncStorage.setItem(STORAGE.telegramId, tid);
  else await AsyncStorage.removeItem(STORAGE.telegramId);
}

function parseSetCookie(header: string | null): string | null {
  if (!header) return null;
  // Take first cookie (name=value), drop attributes
  const first = header.split(/,(?=[^ ]+=)/)[0];
  const pair = first.split(";")[0].trim();
  return pair || null;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const baseUrl = await getBaseUrl();
  const cookie = await getCookie();
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...(init.headers as Record<string, string> | undefined),
  };
  if (cookie) headers["Cookie"] = cookie;
  if (init.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(`${baseUrl}${path}`, {
    ...init,
    headers,
    redirect: "manual",
  });
  if (res.status === 401 || res.status === 403) {
    throw new ApiError("Не авторизован", res.status);
  }
  // RN fetch on iOS may silently follow redirects despite redirect:"manual";
  // if we end up on a login/HTML page, treat as auth error to avoid JSON.parse
  // returning HTML strings to query consumers.
  const ct = (res.headers.get("content-type") || "").toLowerCase();
  if (
    res.status >= 300 && res.status < 400
  ) {
    throw new ApiError("Не авторизован", 401);
  }
  if (!res.ok && res.status >= 400) {
    let msg = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      msg = (data as { detail?: string }).detail || msg;
    } catch {}
    throw new ApiError(msg, res.status);
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  if (!text) return undefined as T;
  // Defensive: if server returned HTML (e.g. login page after silent redirect),
  // surface as auth error rather than letting consumers crash on .map/.length.
  if (ct.includes("text/html") || /^\s*<(!doctype|html)/i.test(text)) {
    throw new ApiError("Не авторизован", 401);
  }
  try {
    return JSON.parse(text) as T;
  } catch {
    return text as unknown as T;
  }
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "POST", body: body ? JSON.stringify(body) : undefined }),
  patch: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "PATCH", body: body ? JSON.stringify(body) : undefined }),
  delete: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};

export async function login(telegramId: string, code: string): Promise<void> {
  const baseUrl = await getBaseUrl();
  const body = new URLSearchParams({ telegram_id: telegramId, code }).toString();
  const res = await fetch(`${baseUrl}/login`, {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
      Accept: "text/html",
    },
    body,
    redirect: "manual",
  });
  const setCookieHeader =
    res.headers.get("set-cookie") || res.headers.get("Set-Cookie");
  const cookie = parseSetCookie(setCookieHeader);
  if (!cookie) {
    throw new ApiError(
      "Неверный код или Telegram ID. Получите новый код командой /web в боте.",
      401,
    );
  }
  await setCookie(cookie);
  await setTelegramId(telegramId);
}

export async function logout(): Promise<void> {
  await setCookie(null);
  await setTelegramId(null);
}

// ---- Types matching the backend ----
export type Task = {
  id: number;
  title: string;
  description?: string | null;
  due_at?: string | null;
  priority?: string | null;
  status: string;
  source?: string | null;
  ai_score?: number | null;
  ai_reasoning?: string | null;
};

export type Note = {
  id: number;
  title: string;
  content: string;
  ai_summary?: string | null;
  ai_tags?: string[] | null;
  ai_category?: string | null;
  created_at?: string;
  updated_at?: string;
};

export type Habit = {
  id: number;
  title: string;
  description?: string | null;
  frequency?: string | null;
  streak?: number;
  completed_today?: boolean;
};

export type Suggestion = {
  id: number;
  title: string;
  description?: string | null;
  suggestion_type?: string | null;
  source?: string | null;
  status?: string;
  created_at?: string;
};

export type DashboardSummary = {
  tasks_total?: number;
  tasks_done_today?: number;
  tasks_overdue?: number;
  notes_total?: number;
  habits_active?: number;
  suggestions_pending?: number;
  upcoming_events?: number;
  [k: string]: unknown;
};

export type StrategyResponse = {
  text?: string;
  generated_at?: string;
  [k: string]: unknown;
};

export type PlanToday = {
  morning?: string[];
  afternoon?: string[];
  evening?: string[];
  focus?: string;
  text?: string;
  [k: string]: unknown;
};

export type CalendarInsights = {
  events?: Array<{
    title: string;
    start?: string;
    end?: string;
    location?: string | null;
  }>;
  insights?: string;
  [k: string]: unknown;
};

export type AnalyticsData = {
  tasks_completed_week?: number;
  tasks_completed_month?: number;
  productivity_score?: number;
  habits_streak_avg?: number;
  notes_created_week?: number;
  [k: string]: unknown;
};

// ---- Workspaces / Team ----
export type Workspace = {
  id: number;
  name: string;
  slug?: string;
  is_personal?: boolean;
  owner_user_id?: number;
  role?: string | null;
  created_at?: string | null;
};

export type Member = {
  id: number;
  user_id: number;
  telegram_id?: number | null;
  first_name?: string | null;
  username?: string | null;
  display_name?: string | null;
  email?: string | null;
  role: string;
  role_label?: string;
  status?: string;
  joined_at?: string | null;
};

export type Invitation = {
  id: number;
  role: string;
  role_label?: string;
  email?: string | null;
  phone?: string | null;
  telegram_id?: number | null;
  token: string;
  status: string;
  expires_at?: string | null;
  created_at?: string | null;
  accepted_at?: string | null;
};

export type Me = {
  user: {
    id: number;
    telegram_id?: number | null;
    first_name?: string | null;
    username?: string | null;
    email?: string | null;
    display_name?: string | null;
  };
  workspace: Workspace;
  role: string;
  role_label?: string;
  permissions: string[];
};

export const ROLE_LABELS: Record<string, string> = {
  owner: "Владелец",
  assistant: "Ассистент",
  member: "Участник",
  viewer: "Наблюдатель",
};

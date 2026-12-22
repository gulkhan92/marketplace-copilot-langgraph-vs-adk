/** A thin fetch wrapper. The API answers errors with RFC 7807 problem details. */
export class ApiError extends Error {
  constructor(
    public status: number,
    public title: string,
    message: string,
    public retryAfter?: number,
    public fields?: Record<string, string>,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export const API_BASE = import.meta.env.VITE_API_BASE ?? "";

type Problem = {
  title?: string;
  detail?: string;
  errors?: { loc?: (string | number)[]; msg?: string }[];
};

export async function apiFetch<T>(path: string, init: RequestInit = {}, token?: string | null): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { ...init, headers, credentials: "include" });
  } catch {
    throw new ApiError(0, "Network error", "The service could not be reached. Check your connection and try again.");
  }
  if (response.ok) {
    if (response.status === 204) return undefined as T;
    // CSV exports are text; everything else is JSON.
    if ((response.headers.get("Content-Type") ?? "").startsWith("text/csv")) return (await response.text()) as T;
    return (await response.json()) as T;
  }
  let problem: Problem = {};
  try {
    problem = (await response.json()) as Problem;
  } catch {
    /* not a problem document */
  }
  const fields: Record<string, string> = {};
  for (const error of problem.errors ?? []) {
    const name = error.loc?.[error.loc.length - 1];
    if (typeof name === "string" && error.msg) fields[name] = error.msg;
  }
  const retry = Number(response.headers.get("Retry-After"));
  throw new ApiError(
    response.status,
    problem.title ?? response.statusText,
    problem.detail ?? "The request failed.",
    Number.isFinite(retry) && retry > 0 ? retry : undefined,
    Object.keys(fields).length ? fields : undefined,
  );
}

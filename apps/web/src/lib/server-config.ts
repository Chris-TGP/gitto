// Single source for server-side API base URL (GIT-ADR-020).
// All Next.js API route handlers import from here — never inline the fallback.
export const API_BASE_URL =
  process.env.GITTO_API_BASE_URL ?? "http://localhost:8000";

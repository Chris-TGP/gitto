export type PasswordLoginOutcome = { ok: true } | { ok: false; message: string };

export async function submitPasswordLogin(
  email: string,
  password: string
): Promise<PasswordLoginOutcome> {
  let resp: Response | null = null;
  try {
    resp = await fetch("/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: email.trim().toLowerCase(), password }),
    });
  } catch {
    return { ok: false, message: "Connection error — check your network." };
  }
  if (resp.ok) return { ok: true };
  if (resp.status === 401) return { ok: false, message: "Incorrect email or password." };
  if (resp.status === 429) return { ok: false, message: "Too many attempts — wait a moment." };
  if (resp.status === 422) return { ok: false, message: "Enter a valid email address." };
  return { ok: false, message: "Something went wrong. Try again." };
}

import { describe, it, expect, vi, afterEach } from "vitest";
import { submitPasswordLogin } from "./password-login";

afterEach(() => vi.restoreAllMocks());

describe("submitPasswordLogin", () => {
  it("returns ok:true on 200", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true }));
    expect(await submitPasswordLogin("a@b.com", "pw")).toEqual({ ok: true });
  });

  it("returns wrong-creds message on 401", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 401 }));
    expect(await submitPasswordLogin("a@b.com", "wrong")).toEqual({
      ok: false,
      message: "Incorrect email or password.",
    });
  });

  it("returns rate-limit message on 429", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 429 }));
    expect(await submitPasswordLogin("a@b.com", "pw")).toEqual({
      ok: false,
      message: "Too many attempts — wait a moment.",
    });
  });

  it("returns validation message on 422", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 422 }));
    expect(await submitPasswordLogin("bademail", "pw")).toEqual({
      ok: false,
      message: "Enter a valid email address.",
    });
  });

  it("returns generic message on unexpected status", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 500 }));
    expect(await submitPasswordLogin("a@b.com", "pw")).toEqual({
      ok: false,
      message: "Something went wrong. Try again.",
    });
  });

  it("returns connection error when fetch throws", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("Network error")));
    expect(await submitPasswordLogin("a@b.com", "pw")).toEqual({
      ok: false,
      message: "Connection error — check your network.",
    });
  });

  it("lowercases and trims email before sending", async () => {
    const mockFetch = vi.fn().mockResolvedValue({ ok: true });
    vi.stubGlobal("fetch", mockFetch);
    await submitPasswordLogin("  A@B.COM  ", "pw");
    const body = JSON.parse(mockFetch.mock.calls[0][1].body) as { email: string };
    expect(body.email).toBe("a@b.com");
  });
});

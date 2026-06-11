import { afterEach, describe, expect, it, vi } from "vitest";

import { isCompleteRepoUrl } from "../components/workspace/utils";

// Hoisted mock so serverCookieHeader's dynamic `import("next/headers")` resolves.
vi.mock("next/headers", () => ({
  cookies: vi.fn(async () => ({
    getAll: () => [{ name: "gitto_session", value: "abc" }],
  })),
}));

import { serverCookieHeader } from "./api";

describe("isCompleteRepoUrl (bug #9 — owner-only URL gate)", () => {
  it("accepts a full owner/repo URL", () => {
    for (const u of [
      "https://github.com/swiftbar/swiftbar",
      "github.com/swiftbar/swiftbar",
      "https://github.com/a/b.git",
      "https://github.com/a/b/",
      "https://github.com/a/b/tree/main/sub",
    ]) {
      expect(isCompleteRepoUrl(u), u).toBe(true);
    }
  });

  it("rejects owner-only / incomplete / non-github input", () => {
    for (const u of [
      "https://github.com/swiftbar", // owner only — the reported bug
      "github.com/swiftbar",
      "https://github.com/",
      "https://gitlab.com/a/b",
      "/local/path",
      "",
    ]) {
      expect(isCompleteRepoUrl(u), u).toBe(false);
    }
  });
});

describe("serverCookieHeader (auth-on cookie forwarding)", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("is a no-op in the browser (window defined)", async () => {
    vi.stubGlobal("window", {});
    expect(await serverCookieHeader()).toEqual({});
  });

  it("forwards the session cookie server-side", async () => {
    // window is undefined under the node test env → server branch
    expect(await serverCookieHeader()).toEqual({ cookie: "gitto_session=abc" });
  });
});

import { NextRequest } from "next/server";

import { API_BASE_URL } from "@/lib/server-config";

async function proxy(req: NextRequest, pathSegments: string[]) {
  const path = pathSegments.join("/");
  const backendUrl = new URL(`/auth/${path}`, API_BASE_URL);
  req.nextUrl.searchParams.forEach((value, key) => {
    backendUrl.searchParams.set(key, value);
  });

  const reqHeaders: Record<string, string> = {};
  const cookie = req.headers.get("cookie");
  if (cookie) reqHeaders["cookie"] = cookie;
  const contentType = req.headers.get("content-type");
  if (contentType) reqHeaders["content-type"] = contentType;

  let body: ArrayBuffer | undefined;
  if (req.method !== "GET" && req.method !== "HEAD") {
    const ab = await req.arrayBuffer();
    if (ab.byteLength > 0) body = ab;
  }

  let backendResp: Response;
  try {
    backendResp = await fetch(backendUrl.toString(), {
      method: req.method,
      headers: reqHeaders,
      body,
      redirect: "manual",
      cache: "no-store",
    });
  } catch (err) {
    return new Response(
      JSON.stringify({ detail: err instanceof Error ? err.message : "Backend unreachable" }),
      { status: 502, headers: { "content-type": "application/json" } },
    );
  }

  const respHeaders = new Headers();

  // Forward Set-Cookie headers (each separately to preserve multiple cookies)
  type HeadersWithSetCookie = Headers & { getSetCookie?: () => string[] };
  const hdrs = backendResp.headers as HeadersWithSetCookie;
  const setCookies =
    typeof hdrs.getSetCookie === "function"
      ? hdrs.getSetCookie()
      : [backendResp.headers.get("set-cookie")].filter((v): v is string => Boolean(v));
  for (const sc of setCookies) {
    respHeaders.append("set-cookie", sc);
  }

  // Redirect: pass through with Location
  if (backendResp.status >= 300 && backendResp.status < 400) {
    const location = backendResp.headers.get("location");
    if (location) respHeaders.set("location", location);
    return new Response(null, { status: backendResp.status, headers: respHeaders });
  }

  const ct = backendResp.headers.get("content-type");
  if (ct) respHeaders.set("content-type", ct);
  const text = await backendResp.text();
  return new Response(text, { status: backendResp.status, headers: respHeaders });
}

export async function GET(
  req: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  const { path } = await params;
  return proxy(req, path);
}

export async function POST(
  req: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  const { path } = await params;
  return proxy(req, path);
}

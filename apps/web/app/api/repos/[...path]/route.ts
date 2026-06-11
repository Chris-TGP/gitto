import type { NextRequest } from "next/server";

import { API_BASE_URL } from "@/lib/server-config";

async function proxy(req: NextRequest, pathSegments: string[]) {
  // Special case: /api/repos/list → backend GET /repos (root list endpoint)
  const backendPath = pathSegments.join("/") === "list"
    ? "/repos"
    : `/repos/${pathSegments.join("/")}`;

  const backendUrl = new URL(backendPath, API_BASE_URL);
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
  type HeadersWithSetCookie = Headers & { getSetCookie?: () => string[] };
  const hdrs = backendResp.headers as HeadersWithSetCookie;
  const setCookies = typeof hdrs.getSetCookie === "function"
    ? hdrs.getSetCookie()
    : [backendResp.headers.get("set-cookie")].filter((v): v is string => Boolean(v));
  for (const sc of setCookies) respHeaders.append("set-cookie", sc);

  if (backendResp.status >= 300 && backendResp.status < 400) {
    const location = backendResp.headers.get("location");
    if (location) respHeaders.set("location", location);
    return new Response(null, { status: backendResp.status, headers: respHeaders });
  }

  const ct = backendResp.headers.get("content-type");
  if (ct) respHeaders.set("content-type", ct);
  return new Response(await backendResp.text(), { status: backendResp.status, headers: respHeaders });
}

export async function GET(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return proxy(req, (await params).path);
}
export async function POST(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return proxy(req, (await params).path);
}
export async function PUT(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return proxy(req, (await params).path);
}
export async function DELETE(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return proxy(req, (await params).path);
}
export async function PATCH(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  return proxy(req, (await params).path);
}

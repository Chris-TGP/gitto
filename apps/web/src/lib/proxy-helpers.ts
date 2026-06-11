import { NextRequest } from "next/server";

export function cookieHeaders(req: NextRequest): HeadersInit {
  const cookie = req.headers.get("cookie");
  return cookie ? { cookie } : {};
}

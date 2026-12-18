// Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with this program.  If not, see <https://www.gnu.org/licenses/>
//
// Remove `cookies` import from next/headers because next.js prohibits mutating cookies() on force-static routes
import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

type ExchangeResult = { token: string; callbackUrl: string } | null;

/**
 * Validate and canonicalize deployment hosts before using request forwarding headers.
 * Uses strict WHATWG URL parsing to reject userinfo credentials, paths, queries,
 * fragments, commas, backslashes, and whitespace.
 *
 * @param hostCandidate - Untrusted host candidate string
 * @returns Canonical host (with port if non-default) if allowed, or null if disallowed
 */
export function sanitizeAllowedHost(hostCandidate: string): string | null {
  if (!hostCandidate) return null;
  const trimmed = hostCandidate.trim();

  // Reject multi-value headers, whitespace, or URL special delimiters
  if (
    trimmed.includes(",") ||
    trimmed.includes(" ") ||
    trimmed.includes("@") ||
    trimmed.includes("/") ||
    trimmed.includes("\\") ||
    trimmed.includes("?") ||
    trimmed.includes("#")
  ) {
    return null;
  }

  try {
    const parsed = new URL(`https://${trimmed}`);
    if (
      parsed.username !== "" ||
      parsed.password !== "" ||
      parsed.pathname !== "/" ||
      parsed.search !== "" ||
      parsed.hash !== ""
    ) {
      return null;
    }

    const hostname = parsed.hostname.toLowerCase();
    let isAllowed =
      hostname === "localhost" ||
      hostname === "127.0.0.1" ||
      hostname === "iqoqo.cc" ||
      hostname.endsWith(".iqoqo.cc") ||
      hostname === "kruk.cc" ||
      hostname.endsWith(".kruk.cc");

    const configuredFrontendUrl = process.env.NEXT_PUBLIC_FRONTEND_URL;
    if (!isAllowed && configuredFrontendUrl) {
      try {
        const configured = new URL(configuredFrontendUrl);
        if (hostname === configured.hostname.toLowerCase()) {
          isAllowed = true;
        }
      } catch {
        // ignore invalid env URL
      }
    }

    return isAllowed ? parsed.host : null;
  } catch {
    return null;
  }
}

/**
 * Determine the absolute origin the browser should be sent back to.
 *
 * Prefers an explicitly configured frontend URL. Otherwise it reconstructs one
 * from the request, and that is where the trust boundary sits: forwarding
 * headers are attacker-controlled unless the Host is allowlisted first, which
 * `sanitizeAllowedHost` does. The allowlist is the security control here, not this
 * function.
 *
 * @param request - The incoming exchange request
 * @returns An absolute origin string, including scheme
 */
function resolveFrontendOrigin(request: Request): string {
  const url = new URL(request.url);
  const rawForwardedHost = request.headers.get("x-forwarded-host");
  const rawHost = request.headers.get("host") || "";
  const trustedHost =
    (rawForwardedHost ? sanitizeAllowedHost(rawForwardedHost) : null) ||
    (rawHost ? sanitizeAllowedHost(rawHost) : null);

  let configuredOrigin: URL | null = null;
  const configuredFrontendUrl = process.env.NEXT_PUBLIC_FRONTEND_URL;
  if (configuredFrontendUrl) {
    try {
      const parsed = new URL(configuredFrontendUrl);
      if (parsed.protocol === "https:" || parsed.protocol === "http:") {
        configuredOrigin = parsed;
      }
    } catch {
      // ignore invalid env URL
    }
  }

  const rawForwardedProto = (request.headers.get("x-forwarded-proto") || "").split(",")[0]?.trim().toLowerCase();
  // Never let a client-spoofed `x-forwarded-proto: http` downgrade an HTTPS
  // request or configured HTTPS origin and strip the cookie's Secure flag.
  const isHttps = url.protocol === "https:" || configuredOrigin?.protocol === "https:" || rawForwardedProto === "https";
  const protocol = isHttps ? "https" : "http";

  if (trustedHost) {
    return `${protocol}://${trustedHost}`;
  }

  if (configuredOrigin) {
    return configuredOrigin.origin;
  }

  return `${protocol}://localhost:3000`;
}

/**
 * Reduce an untrusted callback to a same-origin path.
 *
 * This is an open-redirect guard: the value arrives from the browser, so an
 * absolute or protocol-relative URL would send a freshly-minted session
 * somewhere an attacker chose. Anything that is not a plain leading-slash path
 * collapses to `/` rather than being passed through.
 *
 * @param value - The untrusted callback value from the request body
 * @returns A path guaranteed to resolve against the deployment's own origin
 */
function safeCallbackPath(value: unknown): string {
  if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//") || value.includes("\\")) {
    return "/";
  }
  try {
    const origin = "https://iqoqo.invalid";
    const target = new URL(value, origin);
    if (target.origin !== origin) return "/";
    return `${target.pathname}${target.search}${target.hash}`;
  } catch {
    return "/";
  }
}

/**
 * Apply the no-store headers every response on this route must carry.
 *
 * The route mints a session cookie, so a cached copy of any response could be
 * replayed against a different visitor.
 *
 * @param response - The response to mark
 * @returns The same response, for chaining
 */
function noStore(response: NextResponse): NextResponse {
  response.headers.set("Cache-Control", "no-store");
  response.headers.set("Referrer-Policy", "no-referrer");
  return response;
}

/**
 * Redeem a one-time authorization code for a session token.
 *
 * The code is single-use and short-lived; it is exchanged server-to-server so
 * the provider token never reaches the browser.
 *
 * @param code - The one-time authorization code from the provider redirect
 * @returns The exchange result, or null when the backend rejects or errors
 */
async function exchangeCode(code: string): Promise<ExchangeResult> {
  const apiBase = (process.env.FLASK_API_URL || "http://127.0.0.1:5000/api").replace(/\/+$/, "");
  const response = await fetch(`${apiBase}/auth/exchange`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code }),
    cache: "no-store",
    redirect: "error",
  });
  if (!response.ok) return null;

  const payload = (await response.json().catch(() => null)) as Record<string, unknown> | null;
  if (!payload || typeof payload.token !== "string" || !payload.token) return null;
  return {
    token: payload.token,
    callbackUrl: safeCallbackPath(payload.callbackUrl),
  };
}

/**
 * Send the browser back to the login page with a non-revealing error.
 *
 * @param origin - The validated deployment origin to redirect within
 * @returns A redirect response to `/login`
 */
function redirectToLogin(origin: string): NextResponse {
  return noStore(NextResponse.redirect(new URL("/login?error=oauth_exchange_failed", origin)));
}

/**
 * Write the session cookie for the freshly exchanged token.
 *
 * @param response - The NextResponse object to attach the cookie to
 * @param token - The session token to store
 * @param isHttps - Whether the deployment is served over TLS, which decides
 *   the cookie's `Secure` flag
 * @returns Resolves once the cookie has been written
 */
async function applySessionCookie(response: NextResponse, token: string, isHttps: boolean): Promise<void> {
  response.cookies.set("iqoqo_session", token, {
    httpOnly: true,
    secure: isHttps,
    sameSite: "lax",
    path: "/",
    maxAge: 60 * 60 * 24 * 7,
  });
  try {
    const { cookies } = await import("next/headers");
    const cookieStore = await cookies();
    cookieStore.set("iqoqo_session", token, {
      httpOnly: true,
      secure: isHttps,
      sameSite: "lax",
      path: "/",
      maxAge: 60 * 60 * 24 * 7,
    });
  } catch {
    // In force-static mode or static generation, cookieStore.set throws; response.cookies already sets header
  }
}

/**
 * Google callback lands here with a short-lived, single-use code—not an iQoQo JWT.
 * This server-side handler exchanges it with Flask using POST, then sets the
 * HttpOnly cookie and redirects to a clean URL without the code.
 */
export async function GET(request: Request) {
  const url = new URL(request.url);
  const code = url.searchParams.get("code");
  const origin = resolveFrontendOrigin(request);
  if (!code || code.length > 128) return redirectToLogin(origin);

  try {
    const exchanged = await exchangeCode(code);
    if (!exchanged) return redirectToLogin(origin);

    const response = noStore(NextResponse.redirect(new URL(exchanged.callbackUrl, origin)));
    await applySessionCookie(response, exchanged.token, new URL(origin).protocol === "https:");
    return response;
  } catch {
    return redirectToLogin(origin);
  }
}

/**
 * POST supports local login/registration tokens in the request body, and also
 * permits a client-side code exchange. Query-string tokens/codes are never read.
 */
export async function POST(request: Request) {
  let body: Record<string, unknown>;
  try {
    const value = await request.json();
    if (!value || typeof value !== "object" || Array.isArray(value)) {
      return noStore(NextResponse.json({ success: false, error: "Invalid request" }, { status: 400 }));
    }
    body = value as Record<string, unknown>;
  } catch {
    return noStore(NextResponse.json({ success: false, error: "Invalid request" }, { status: 400 }));
  }

  if (body.token && body.code) {
    return noStore(NextResponse.json({ success: false, error: "Invalid request" }, { status: 400 }));
  }

  let token = typeof body.token === "string" ? body.token : null;
  let callbackUrl = safeCallbackPath(body.callbackUrl);
  if (typeof body.code === "string") {
    try {
      const exchanged = await exchangeCode(body.code);
      if (!exchanged)
        return noStore(NextResponse.json({ success: false, error: "Invalid or expired code" }, { status: 400 }));
      token = exchanged.token;
      callbackUrl = exchanged.callbackUrl;
    } catch {
      return noStore(NextResponse.json({ success: false, error: "OAuth exchange failed" }, { status: 502 }));
    }
  }

  if (!token || token.length > 8192) {
    return noStore(NextResponse.json({ success: false, error: "Missing token or code" }, { status: 400 }));
  }

  const origin = resolveFrontendOrigin(request);
  const redirectUrl = new URL(callbackUrl, origin).toString();
  const response = noStore(NextResponse.json({ success: true, redirectUrl }));
  await applySessionCookie(response, token, new URL(origin).protocol === "https:");
  return response;
}

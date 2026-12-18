/**
 * Zero-buffering edge reverse proxy forwarding /api/* and /v1/* to the active
 * Cloudflare Quick Tunnel backing Colab A100, stored dynamically in KV.
 */

export const ORIGIN_KEY = "backend_url";
export const ORIGIN_UPDATED_KEY = "backend_updated_at";

export const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "Authorization, Content-Type, X-API-Key, x-api-key, x-goog-api-key, anthropic-version, anthropic-beta, openai-beta, X-Shield-Session-Id, X-OpenCode-Session-Id, X-Session-Id, X-Conversation-Id, X-Shield-Bypass",
  "Access-Control-Expose-Headers": "X-Request-Id, X-LuuVan-Model, X-LuuVan-Key-Id, X-LuuVan-Effort-Mode, X-LuuVan-Tool-Rounds, X-Shield-Session-Id, X-Shield-Model-Budget, X-Shield-Tokens, X-Shield-Compacted, X-Shield-Vault-Hits, X-Shield-Overflow-Retries, Retry-After",
  "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
};

export const SECURITY_HEADERS = {
  "X-Frame-Options": "DENY",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
};

const SAFE_REQUEST_HEADERS = [
  "accept",
  "accept-language",
  "authorization",
  "content-type",
  "cookie",
  "origin",
  "x-api-key",
  "x-goog-api-key",
  "anthropic-version",
  "anthropic-beta",
  "openai-beta",
  "x-opencode-session-id",
  "x-session-id",
  "x-shield-session-id",
  "x-conversation-id",
  "x-shield-bypass",
  "user-agent",
];

const HOP_BY_HOP_HEADERS = [
  "connection",
  "keep-alive",
  "transfer-encoding",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailers",
  "upgrade",
];

const TUNNEL_ORIGIN_RE = /^https:\/\/[a-z0-9-]{3,80}\.trycloudflare\.com$/i;

/** Validate that a registered backend URL is strictly a trycloudflare HTTPS origin. */
export function isValidTunnelOrigin(raw) {
  return typeof raw === "string" && TUNNEL_ORIGIN_RE.test(raw.trim());
}

/** Constant-time string comparison using fixed-length SHA-256 digests. */
export async function timingSafeEqualStr(provided, expected) {
  if (typeof provided !== "string" || typeof expected !== "string" || !expected) {
    return false;
  }
  const encoder = new TextEncoder();
  const [providedHash, expectedHash] = await Promise.all([
    crypto.subtle.digest("SHA-256", encoder.encode(provided)),
    crypto.subtle.digest("SHA-256", encoder.encode(expected)),
  ]);
  return crypto.subtle.timingSafeEqual(providedHash, expectedHash);
}

/** Build a JSON response with security headers and no-store caching. */
export function jsonResponse(status, data, extraHeaders = {}) {
  const headers = new Headers({
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    ...SECURITY_HEADERS,
    ...extraHeaders,
  });
  return new Response(JSON.stringify(data), { status, headers });
}

function offlineResponse(pathname, isV1, reason) {
  if (!isV1 && pathname === "/api/health") {
    return jsonResponse(200, {
      ok: false,
      brand: "Roloc AI",
      host_mode: "Self-Hosted Local GPU",
      gpu_label: "NVIDIA A100-SXM4-80GB",
      default_model: "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q8_K_XL",
      models: [],
      running_models: [],
      gpu_telemetry: null,
      available_tools: [],
      error: reason,
    });
  }
  if (!isV1 && pathname === "/api/telemetry") {
    return jsonResponse(200, {
      ok: false,
      gpu_telemetry: null,
      error: reason,
    });
  }
  if (isV1) {
    return jsonResponse(
      503,
      {
        error: {
          message: "Roloc AI GPU backend is offline or not registered.",
          type: "server_error",
          code: "backend_offline",
        },
      },
      CORS_HEADERS
    );
  }
  return jsonResponse(503, {
    error: reason,
    backend_online: false,
  });
}

/** Forward request directly to the active Colab tunnel origin with streaming preserved. */
export async function proxyToColab(request, env, { isV1 }) {
  if (!env.LUUVAN_CONFIG) {
    return jsonResponse(500, { error: "LUUVAN_CONFIG KV binding is missing." });
  }

  const inUrl = new URL(request.url);
  const rawOrigin = await env.LUUVAN_CONFIG.get(ORIGIN_KEY);
  const backendUrl = typeof rawOrigin === "string" ? rawOrigin.trim().replace(/\/+$/, "") : "";

  if (!isValidTunnelOrigin(backendUrl)) {
    return offlineResponse(
      inUrl.pathname,
      isV1,
      "Chưa kết nối Colab A100 backend. Hãy chạy start_luuvan.py trên Colab."
    );
  }

  const targetUrl = `${backendUrl}${inUrl.pathname}${inUrl.search}`;
  const fwdHeaders = new Headers();
  for (const name of SAFE_REQUEST_HEADERS) {
    const val = request.headers.get(name);
    if (val !== null) {
      fwdHeaders.set(name, val);
    }
  }
  fwdHeaders.set("X-Forwarded-Proto", "https");
  const clientIp = request.headers.get("CF-Connecting-IP");
  if (clientIp) {
    fwdHeaders.set("X-Forwarded-For", clientIp);
  }

  const hasBody = request.method !== "GET" && request.method !== "HEAD";
  let upstreamResp;
  try {
    upstreamResp = await fetch(targetUrl, {
      method: request.method,
      headers: fwdHeaders,
      body: hasBody ? request.body : undefined,
      redirect: "manual",
    });
  } catch (_err) {
    return offlineResponse(
      inUrl.pathname,
      isV1,
      "Colab A100 backend đang ngoại tuyến hoặc đang khởi động lại."
    );
  }

  const outHeaders = new Headers(upstreamResp.headers);
  for (const name of HOP_BY_HOP_HEADERS) {
    outHeaders.delete(name);
  }
  const isWorkspaceSandbox = !isV1 && /^\/api\/workspace\/[^/]+\/sandbox$/i.test(inUrl.pathname);
  for (const [k, v] of Object.entries(SECURITY_HEADERS)) {
    if (isWorkspaceSandbox && k === "X-Frame-Options") {
      outHeaders.set("X-Frame-Options", "SAMEORIGIN");
    } else {
      outHeaders.set(k, v);
    }
  }
  if (isV1) {
    for (const [k, v] of Object.entries(CORS_HEADERS)) {
      outHeaders.set(k, v);
    }
  }

  return new Response(upstreamResp.body, {
    status: upstreamResp.status,
    statusText: upstreamResp.statusText,
    headers: outHeaders,
  });
}

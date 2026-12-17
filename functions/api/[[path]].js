import {
  ORIGIN_KEY,
  ORIGIN_UPDATED_KEY,
  isValidTunnelOrigin,
  jsonResponse,
  proxyToColab,
  timingSafeEqualStr,
} from "../../edge/proxy.js";

/** Handle /api/internal/* admin endpoints and proxy all other /api/* traffic. */
export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);

  if (url.pathname === "/api/internal/register-origin") {
    if (request.method !== "POST") {
      return jsonResponse(405, { error: "Method not allowed" });
    }
    if (!env.LUUVAN_ADMIN_TOKEN) {
      return jsonResponse(503, { error: "Admin token not configured" });
    }
    const providedToken = request.headers.get("X-Admin-Token") || "";
    const ok = await timingSafeEqualStr(providedToken, env.LUUVAN_ADMIN_TOKEN);
    if (!ok) {
      return jsonResponse(401, { error: "Unauthorized" });
    }
    if (!env.LUUVAN_CONFIG) {
      return jsonResponse(500, { error: "LUUVAN_CONFIG KV binding is missing." });
    }

    let body;
    try {
      body = await request.json();
    } catch (_err) {
      return jsonResponse(400, { error: "Invalid JSON body" });
    }

    const backendUrl = String(body?.backend_url || "")
      .trim()
      .replace(/\/+$/, "");
    if (!isValidTunnelOrigin(backendUrl)) {
      return jsonResponse(400, {
        error: "backend_url must be a valid https://*.trycloudflare.com origin",
      });
    }

    const updatedAt = new Date().toISOString();
    await Promise.all([
      env.LUUVAN_CONFIG.put(ORIGIN_KEY, backendUrl),
      env.LUUVAN_CONFIG.put(ORIGIN_UPDATED_KEY, updatedAt),
    ]);

    return jsonResponse(200, {
      ok: true,
      backend_url: backendUrl,
      updated_at: updatedAt,
    });
  }

  if (url.pathname === "/api/internal/origin") {
    if (request.method !== "GET") {
      return jsonResponse(405, { error: "Method not allowed" });
    }
    if (!env.LUUVAN_ADMIN_TOKEN) {
      return jsonResponse(503, { error: "Admin token not configured" });
    }
    const providedToken = request.headers.get("X-Admin-Token") || "";
    const ok = await timingSafeEqualStr(providedToken, env.LUUVAN_ADMIN_TOKEN);
    if (!ok) {
      return jsonResponse(401, { error: "Unauthorized" });
    }
    if (!env.LUUVAN_CONFIG) {
      return jsonResponse(500, { error: "LUUVAN_CONFIG KV binding is missing." });
    }

    const [backendUrl, updatedAt] = await Promise.all([
      env.LUUVAN_CONFIG.get(ORIGIN_KEY),
      env.LUUVAN_CONFIG.get(ORIGIN_UPDATED_KEY),
    ]);
    return jsonResponse(200, {
      ok: true,
      backend_url: backendUrl || null,
      updated_at: updatedAt || null,
    });
  }

  return await proxyToColab(request, env, { isV1: false });
}

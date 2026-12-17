import {
  CORS_HEADERS,
  SECURITY_HEADERS,
  proxyToColab,
} from "../../edge/proxy.js";

/** Handle Gemini-compatible /v1beta/* CORS preflight and streaming proxy. */
export async function onRequest(context) {
  const { request, env } = context;

  if (request.method === "OPTIONS") {
    return new Response(null, {
      status: 204,
      headers: {
        ...CORS_HEADERS,
        ...SECURITY_HEADERS,
      },
    });
  }

  return await proxyToColab(request, env, { isV1: true });
}

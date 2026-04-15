import { NextRequest } from "next/server";

/**
 * Zero-Trust: validates x-api-key header against CORE_API_KEY env var.
 * Returns 401 response if invalid, or null if valid.
 */
export function validateApiKey(req: NextRequest): Response | null {
  const key = req.headers.get("x-api-key");
  if (!key || key !== process.env.CORE_API_KEY) {
    return new Response(JSON.stringify({ error: "Unauthorized" }), {
      status: 401,
      headers: { "Content-Type": "application/json" },
    });
  }
  return null;
}

// Runs against the generated upstream setup, with mocked fetch only.
import assert from "node:assert/strict";
import globalSetup from "./e2e/diet-global-setup";

const originalFetch = globalThis.fetch;
const cert = "UNABLE_TO_VERIFY_LEAF_SIGNATURE";
async function check(label: string, failure: unknown, expected: boolean) {
  let authCalls = 0;
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url === (process.env.FAST_RI_URL ?? "https://localhost:5001") + "/.well-known/udap")
      throw failure;
    if (url.endsWith("/auth/login")) {
      authCalls++;
      return new Response(null, { status: 302, headers: {
        Location: "https://localhost:5001/connect/authorize"
      } });
    }
    return new Response(null, { status: 200 });
  }) as typeof fetch;
  if (expected) {
    await globalSetup();
    assert.equal(authCalls, 1);
  } else {
    await assert.rejects(globalSetup(), /FAST Security RI/);
    assert.equal(authCalls, 0);
  }
  console.log("PASS " + label);
}
try {
  await check("direct Bun certificate code", Object.assign(new Error("certificate"), { code: cert }), true);
  await check("nested Node certificate code", new Error("fetch", { cause: { code: cert } }), true);
  await check("connection refused remains failure", Object.assign(new Error("refused"), { code: "ConnectionRefused" }), false);
  await check("unknown TLS code remains failure", new Error("unknown", { cause: { code: "UNKNOWN_TLS_ERROR" } }), false);
} finally {
  globalThis.fetch = originalFetch;
}

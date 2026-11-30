// DIET-owned Playwright baseline test, copied into pinned upstream checkout by CI.
// It does not modify clinical reference behavior and uses synthetic upstream fixtures only.
import { expect, test } from "@playwright/test";
import { createHash } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { login, setBypassPayorCheck, startEncounter, signOxygenOrder } from "./helpers";

const evidenceDir = process.env.DIET_EVIDENCE_DIR ?? "diet-evidence";
const digest = (body: string): string =>
  createHash("sha256").update(body, "utf8").digest("hex");

async function saveEvidence(
  label: string,
  response: import("@playwright/test").Response,
) {
  const request = response.request();
  const rawRequest = request.postData() ?? "";
  const rawResponse = await response.text();
  const payload = JSON.parse(rawResponse);
  const folder = join(evidenceDir, label);
  await mkdir(folder, { recursive: true });
  // Intentionally omit HTTP request/response headers, cookies, and tokens.
  // The upstream fixture records are synthetic. Do not use with real PHI.
  await writeFile(join(folder, "request.json"), rawRequest || "null");
  await writeFile(join(folder, "response.json"), rawResponse);
  const metadata = {
    test: label,
    source: "HL7-DaVinci/br-provider",
    sourceCommit: "b9dcbdc523872a503046930fdae8e159fb68c0f4",
    method: request.method(),
    urlPath: new URL(request.url()).pathname,
    status: response.status(),
    requestSha256: digest(rawRequest),
    responseSha256: digest(rawResponse),
    bodyObserved: rawRequest.length > 0,
    cards: Array.isArray(payload.cards) ? payload.cards.length : null,
    systemActions: Array.isArray(payload.systemActions) ? payload.systemActions.length : null,
    assertion: "Browser-observed synthetic clinical workflow response; not yet proof of independent federation or Da Vinci conformance",
  };
  await writeFile(join(folder, "manifest.json"), JSON.stringify(metadata, null, 2) + "\n");
  return payload;
}

test("DIET D1 — CRD encounter and order-sign return substantive responses", async ({ page }) => {
  test.setTimeout(180_000);
  await login(page, "pra1234");
  await setBypassPayorCheck(page, false);

  const encounter = await startEncounter(page, "pat013");
  expect(encounter.status()).toBe(200);
  const encounterPayload = await saveEvidence("encounter-start", encounter);
  expect(Array.isArray(encounterPayload.cards)).toBe(true);
  expect(encounterPayload.cards.length).toBeGreaterThan(0);

  const order = await signOxygenOrder(page);
  expect(order.status()).toBe(200);
  const orderPayload = await saveEvidence("order-sign", order);
  expect(Array.isArray(orderPayload.systemActions)).toBe(true);
  expect(orderPayload.systemActions.length).toBeGreaterThan(0);
});

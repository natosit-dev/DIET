// D2b: actual reference provider -> separate payer, with recipient access evidence.
import { expect, test, type Page, type Response } from "@playwright/test";
import { createHash, randomUUID } from "node:crypto";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdirSync, writeFileSync, readFileSync, appendFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { login, setBypassPayorCheck, startEncounter } from "./helpers";

const out = process.env.DIET_EVIDENCE_DIR ?? "diet-evidence";
const upstream = resolve("..");
const target = "http://br-payer:8081/cds-services";
const diagnosticImage = process.env.DIET_DIAGNOSTIC_IMAGE_ID;
if (!diagnosticImage || !/^sha256:[a-f0-9]{64}$/.test(diagnosticImage)) {
  throw new Error("Missing built diagnostic image ID; invoke scripts/run-clinical.sh");
}
// Docker joins the target network namespace on the daemon, not on the CLI host.
function namespaceArgs(container: string, ...args: string[]): string[] {
  return ["run", "--rm", "--pull", "never", "--network", "container:" + container,
    "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "65534:65534",
    diagnosticImage!, ...args];
}
const digest = (body: Buffer) => createHash("sha256").update(body).digest("hex");
function cmd(program: string, args: string[]) {
  return execFileSync(program, args, { cwd: upstream, encoding: "utf8", timeout: 30_000 });
}
function compose(...args: string[]) { return cmd("docker", ["compose", "--profile", "e2e", ...args]); }
function inspect(name: string) {
  const c = JSON.parse(cmd("docker", ["inspect", name]))[0];
  const networks = Object.fromEntries(Object.entries(c.NetworkSettings.Networks ?? {}).map(
    ([n, v]: [string, any]) => [n, v.IPAddress]));
  const netns = c.State.Running ? cmd("docker", namespaceArgs(c.Id, "readlink", "/proc/self/ns/net")).trim() : null;
  if (c.State.Running && !/^net:\[\d+\]$/.test(netns ?? "")) {
    throw new Error("Missing actual network namespace observation for " + name);
  }
  return { name, id: c.Id, pid: c.State.Pid, running: c.State.Running, image: c.Image, netns, networks };
}
function peerIP(c: ReturnType<typeof inspect>) {
  const entries = Object.entries(c.networks).filter(([n]) => n.endsWith("_peer"));
  expect(entries).toHaveLength(1);
  expect(entries[0][1]).toBeTruthy();
  return entries[0][1] as string;
}
function accessLog(phase: string): string {
  // Docker filesystem copy does not require cat or a shell in the payer image.
  const destination = resolve(out, "payer-access-" + phase + ".txt");
  try {
    cmd("docker", ["cp", "br-payer:/tmp/diet-access/access.log", destination]);
    return readFileSync(destination, "utf8");
  } catch (err) {
    const failure = err as Error & { stderr?: string | Buffer; status?: number };
    save("payer-access-prerequisite-failure", {
      phase, exitStatus: failure.status ?? null,
      detail: String(failure.stderr ?? failure.message).slice(0, 2000)
    });
    throw err;
  }
}
function matching(log: string, ip: string, path: string) {
  return log.split("\n").filter(line => {
    const [remote, method, uri, status] = line.trim().split(/\s+/);
    return (remote === ip || remote === "::ffff:" + ip) && method === "POST" && uri === path && status === "200";
  });
}
function save(name: string, value: unknown) {
  mkdirSync(out, { recursive: true });
  writeFileSync(join(out, name + ".json"), JSON.stringify(value, null, 2) + "\n");
}
async function observed(response: Response, phase: string) {
  const req = response.request();
  const url = new URL(req.url());
  expect(req.method()).toBe("POST");
  expect(url.searchParams.get("server")?.replace(/\/$/, "")).toBe(target);
  const request = req.postDataBuffer();
  expect(request).not.toBeNull();
  const body = await response.body();
  const payload = JSON.parse(body.toString("utf8"));
  // Save only response bytes and browser-side request digest; never save request
  // headers, cookies or fhirAuthorization. The exact payer request may differ.
  const info = { phase, method: req.method(), path: url.pathname, target, status: response.status(),
    browserRequestSha256: digest(request!), browserResponseSha256: digest(body),
    hookInstance: JSON.parse(request!.toString("utf8")).hookInstance,
    cards: Array.isArray(payload.cards) ? payload.cards.length : null,
    systemActions: Array.isArray(payload.systemActions) ? payload.systemActions.length : null,
    error: typeof payload.error === "string" ? payload.error : null };
  save(phase, info);
  // Only persist synthetic clinical success bodies, no headers or error dumps.
  if (response.status() === 200) writeFileSync(join(out, phase + "-response.json"), body);
  return info;
}
async function freshHook(page: Page, first: Response, phase: string) {
  const req = first.request();
  const payload = JSON.parse(req.postData()!);
  payload.hookInstance = randomUUID();
  const url = new URL(req.url());
  // Execute via the same authenticated browser session, with a fresh hook ID.
  // Capture actual Playwright response, not a fabricated local status.
  const headers = await req.allHeaders();
  const csrf = Object.fromEntries(Object.entries(headers).filter(([k]) =>
    ["x-xsrf-token", "x-csrf-token", "x-csrftoken"].includes(k.toLowerCase())));
  const pending = page.waitForResponse(r => r.url() === req.url() &&
    r.request().method() === "POST" &&
    r.request().postDataJSON()?.hookInstance === payload.hookInstance, { timeout: 45_000 });
  await page.evaluate(async ({ path, payload, csrf }) => {
    const response = await fetch(path, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...csrf }, body: JSON.stringify(payload) });
    await response.arrayBuffer();
  }, { path: url.pathname + url.search, payload, csrf });
  return observed(await pending, phase);
}

// All probes retain outcome metadata rather than reducing all failures to null.
// The initial metadata artifact was ~1.96 MB, beyond Node's default 1 MiB
// execFileSync buffer. Use an explicit bounded buffer, and record the error.
function metadataProbe(phase: string, label: string, program: string, args: string[]) {
  const result = spawnSync(program, args, {
    cwd: upstream, timeout: 12000, maxBuffer: 16 * 1024 * 1024, encoding: "buffer"
  });
  const bytes = result.stdout ?? Buffer.alloc(0);
  let resourceType: string | null = null, parseError: string | null = null;
  if (!result.error && result.status === 0) {
    try { resourceType = JSON.parse(bytes.toString("utf8")).resourceType ?? null; }
    catch (e) { parseError = (e as Error).message.slice(0, 200); }
  }
  const stderr = (result.stderr ?? Buffer.alloc(0)).toString("utf8");
  // Record only HTTP status lines and bounded diagnostic classification.
  const row = {
    phase, label, utc: new Date().toISOString(), exitStatus: result.status,
    signal: result.signal, processError: result.error?.code ?? null,
    responseBytes: bytes.length, responseSha256: bytes.length ? digest(bytes) : null,
    resourceType, parseError,
    httpStatusLines: stderr.split("\n").filter(l => /^\s*HTTP\/\d/.test(l)).map(l => l.trim()),
    connectionRefused: /connection refused/i.test(stderr),
    timedOut: /timed out|timeout/i.test(stderr)
  };
  appendFileSync(join(out, "metadata-probes.jsonl"), JSON.stringify(row) + "\n");
  console.log(JSON.stringify(row));
  return resourceType === "CapabilityStatement" && result.status === 0 && !result.error
    ? resourceType : null;
}
function namedPeerProbe(phase: string) {
  return metadataProbe(phase, "provider-to-payer-dns", "docker", [
    "exec", "fast-security", "wget", "-S", "-T", "8", "-O", "-",
    "http://br-payer:8081/fhir/metadata"
  ]);
}
function restartDiagnostics(phase: string) {
  const payer = inspect("br-payer"), fast = inspect("fast-security");
  save("topology-" + phase, { payer, fast });
  const raw = JSON.parse(cmd("docker", ["inspect", "br-payer"]))[0].State;
  save("payer-state-" + phase, {
    status: raw.Status, running: raw.Running, exitCode: raw.ExitCode,
    oomKilled: raw.OOMKilled, startedAt: raw.StartedAt, finishedAt: raw.FinishedAt,
    health: raw.Health?.Status ?? null
  });
  const curl = ["--noproxy", "*", "--silent", "--show-error", "--fail",
    "--connect-timeout", "3", "--max-time", "8", "-H", "Accept: application/fhir+json"];
  metadataProbe(phase, "host-published-port", "curl", [...curl, "http://127.0.0.1:8081/fhir/metadata"]);
  if (payer.running) {
    metadataProbe(phase, "payer-local-listener", "docker", namespaceArgs(payer.id,
      "curl", ...curl, "http://127.0.0.1:8081/fhir/metadata"));
    const peer = Object.entries(payer.networks).find(([n]) => n.endsWith("_peer"))?.[1];
    if (peer && fast.running) metadataProbe(phase, "provider-to-current-payer-ip", "docker",
      namespaceArgs(fast.id, "curl", ...curl, "http://" + peer + ":8081/fhir/metadata"));
  }
}

test("D2b — isolated recipient CRD path and outage/restoration", async ({ page }) => {
  test.setTimeout(420_000);
  mkdirSync(out, { recursive: true });
  const provider = inspect("br-provider"), payer = inspect("br-payer"), fast = inspect("fast-security");
  save("topology-before", { provider, payer, fast });
  expect(provider.netns).toBe(fast.netns);
  expect(provider.netns).not.toBe(payer.netns);
  expect(provider.id).not.toBe(payer.id);
  const sourceIP = peerIP(fast), destIP = peerIP(payer);
  expect(sourceIP).not.toBe(destIP);
  const shared = Object.keys(fast.networks).filter(n => n in payer.networks);
  expect(shared).toHaveLength(1);
  expect(shared[0]).toMatch(/_peer$/);
  expect(Object.keys(fast.networks).some(n => n.endsWith("_provider-private"))).toBe(true);
  expect(Object.keys(payer.networks).some(n => n.endsWith("_payer-private"))).toBe(true);
  await login(page, "pra1234");
  await setBypassPayorCheck(page, false);
  const path = "/cds-services/encounter-start-crd";
  const before = accessLog("before");
  const first = await startEncounter(page, "pat013");
  const firstInfo = await observed(first, "online");
  expect(firstInfo.status).toBe(200);
  expect(firstInfo.cards).toBeGreaterThan(0);
  const online = accessLog("online");
  writeFileSync(join(out, "payer-online-access.txt"), online);
  expect(matching(online, sourceIP, path).length - matching(before, sourceIP, path).length).toBe(1);
  expect(namedPeerProbe("before-stop")).toBe("CapabilityStatement");
  try {
    compose("stop", "br-payer");
    expect(inspect("br-payer").running).toBe(false);
    const offline = await freshHook(page, first, "offline");
    expect(offline.status).toBe(502);
    expect(offline.cards).toBeNull();
    expect(offline.hookInstance).not.toBe(firstInfo.hookInstance);
  } finally {
    compose("start", "br-payer");
  }
  restartDiagnostics("immediately-after-start");
  try {
    await expect.poll(() => namedPeerProbe("restoring"),
      { timeout: 240_000, intervals: [3000, 5000] }).toBe("CapabilityStatement");
    restartDiagnostics("ready");
  } catch (error) {
    restartDiagnostics("recovery-failed");
    throw error;
  }
  const restoredPayer = inspect("br-payer"), restoredFast = inspect("fast-security");
  save("topology-restored", { payer: restoredPayer, fast: restoredFast });
  expect(restoredPayer.netns).not.toBe(restoredFast.netns);
  const recoveryIP = peerIP(restoredFast);
  const recoveryBefore = accessLog("recovery-before");
  const recovery = await freshHook(page, first, "restored");
  expect(recovery.status).toBe(200);
  expect(recovery.cards).toBeGreaterThan(0);
  expect(recovery.hookInstance).not.toBe(firstInfo.hookInstance);
  const recoveryLog = accessLog("restored");
  writeFileSync(join(out, "payer-restored-access.txt"), recoveryLog);
  expect(matching(recoveryLog, recoveryIP, path).length - matching(recoveryBefore, recoveryIP, path).length).toBe(1);
  save("result", { online: "PASS", outage: "PASS", restoration: "PASS", sourceIP, destIP,
    scope: "Reference provider-to-payer CRD application trace, synthetic HTTP test; no peer authentication, ledger or conformance claim" });
  // P-019 consumes a deliberate, synthetic prefetch-only projection, not
  // the browser request or provider-enriched payer request as exact bytes.
  if (process.env.DIET_P019 === "1") {
    const browser = first.request().postDataJSON();
    expect(browser.hook).toBe("encounter-start");
    expect(browser.context).toBeTruthy();
    expect(browser.prefetch).toBeTruthy();
    const extension: Record<string, unknown> = { "davinci-crd.requestedVersion": "2.2" };
    const configuration = browser.extension?.["davinci-crd.configuration"];
    if (configuration !== undefined) extension["davinci-crd.configuration"] = configuration;
    const projected = Buffer.from(JSON.stringify({
      hook: "encounter-start", hookInstance: randomUUID(), context: browser.context,
      prefetch: browser.prefetch, extension
    }, null, 2) + "\n", "utf8");
    writeFileSync(join(out, "p019-request.json"), projected, { flag: "wx", mode: 0o600 });
    save("p019-projection", { browser_request_sha256: firstInfo.browserRequestSha256,
      projected_body_sha256: digest(projected), transformation: "fresh hook ID, selected context/prefetch/configuration, requested CRD version; no fhirServer, fhirAuthorization, browser headers or cookies" });
  }
});

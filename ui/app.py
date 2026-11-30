"""DIET Runbook UI: optional local operator interface."""
import json
from pathlib import Path
import streamlit as st
import operator_run as ops

# Help is presentation only; commands and evidence rules remain in operator_run.
def whats_this(topic, body):
    with st.expander("What's this? — " + topic, expanded=False):
        st.markdown(body)


COMMAND_HELP = {
    "bootstrap": "Prepares the public clinical reference software, implementation-guide packages and browser tooling. The UI skips privileged operating-system packages. Setup success does not establish clinical exchange or browser readiness.",
    "ledger": "Tests the local SQLite ledger: reserving requests before dispatch, recognizing repeats and collisions, recording results and preserving uncertainty after failures. These are synthetic fixture tests.",
    "clinical": "Runs a synthetic clinical workflow with separate provider and payer network namespaces. Checks that the payer responds, fails when stopped, and responds again after restoration. This tests the clinical path, not authenticated DIET peer exchange or conformance.",
    "peer": "Tests authenticated participant edges with a counting backend rather than a clinical payer. Exercises certificate identity, local policy, replay, failure handling and signed evidence. Backend call counts help detect duplicate dispatch.",
    "verifier": "Tests the independent receipt checker with prepared signed and altered evidence, including matching, conflicting, missing and invalid inputs. It does not verify a particular live exchange.",
    "authenticated": "Runs the isolated control and then sends one projected synthetic CRD (Coverage Requirements Discovery) operation through authenticated DIET edges to the reference payer. Checks direct exchange, local policy denial, replay without another payer POST, and signed receipts. One Docker host; not full browser-to-payer ePA or production qualification.",
}

ARTIFACT_HELP = {
    "operator-run.json": "The UI launch record: exact command, start time, Git revision and uncommitted-change flag.",
    "operator-exit.json": "The UI worker's observed exit code, finish time and any execution error. Zero is command success; a missing record is an unknown outcome.",
    "operator.log": "Combined command output and errors. Useful for diagnosing failures, not an independent verdict.",
    "exit-status.json": "Separate exit codes for experiment execution and evidence collection. Both matter.",
    "result.json": "The isolated clinical runner's reported checks and outcomes. PASS is scoped to this experiment.",
    "effective-config-comparison.json": "Compares effective reference-stack configurations. Matching hashes establish byte equality, not identical runtime behavior.",
    "online.json": "Observed synthetic clinical interaction while the payer was available.",
    "offline.json": "Observed interaction while the payer was stopped. Failure here helps demonstrate dependence on the intended payer.",
    "restored.json": "Observed interaction after the payer restarted, using a fresh hook.",
    "topology-before.json": "Recorded network topology before outage, including component connections and namespaces.",
    "topology-restored.json": "Recorded network topology after restoration.",
    "diet-source-sha.txt": "Exact DIET Git commit recorded by the runner.",
    "provider-source-sha.txt": "Exact upstream provider Git commit recorded by the runner.",
    "readiness-regression.log": "Checks of the compatibility fix used by the clinical reference runner.",
    "packet-capture-status.txt": "Capture collection status, including reported drops. Dropped packets make a capture supplementary rather than a complete wire trace.",
    "p019/result.json": "Authenticated experiment outcomes: first request, replay, denial, payer call counts, cards and receipt verification.",
    "p019/topology.json": "Network isolation observations. Separate namespaces on one host are not separate organizations.",
    "p019/sender-ledger-summary.json": "Selected transaction and observation state from the sending participant's SQLite ledger.",
    "p019/recipient-ledger-summary.json": "Selected transaction and observation state from the receiving participant's SQLite ledger.",
    "p019/independent-verifier.json": "Runner receipt-verification output. Verify receipts lets you repeat the check using independently established inputs.",
    "p019/versions.txt": "Runtime versions recorded in this run, not a general support matrix.",
    "p019/openssl-version.txt": "OpenSSL executable and linked library version recorded during the run.",
    "p019/cryptography-openssl-version.txt": "OpenSSL version used by the Python cryptography library. It may differ from Python TLS or the OpenSSL executable.",
    "p019/python-packages.txt": "Installed Python package versions in the built experiment image, not a complete software inventory.",
}


def artifact_help(name):
    if name in ARTIFACT_HELP:
        return ARTIFACT_HELP[name]
    if name.startswith("p019/public/"):
        filename = Path(name).name
        if filename.startswith("issuer") and filename.endswith(".pem"):
            return "Public directory-issuer key. Trust in this key must come from outside the bundle."
        if filename.startswith("directory-") and filename.endswith(".jws"):
            return "Signed directory snapshot describing participants and their published identities and keys."
        if filename.startswith("receipt-") and filename.endswith(".jws"):
            return "Participant-signed statement binding transaction and content commitments. It does not prove clinical truth."
        if filename == "expected.json":
            return "Recorded experiment expectation. Do not use an untrusted bundle as the sole source of independent expectations."
        if filename == "manifest.json":
            return "Inventory of referenced public evidence and its recorded hashes."
        return "Public experiment evidence, such as policy, commitments or supporting metadata. Inspect its fields against independently retained evidence."
    return "Collected run artifact. A specific description is not yet supplied; inspect its contents and source before drawing conclusions."


st.set_page_config(page_title="DIET Runbook UI", page_icon="🥗", layout="wide")
st.title("DIET Runbook UI")
st.caption("It's What You Eat. | Synthetic local experiments only.")
whats_this("DIET Runbook UI", "DIET means Direct Independent Exchange and Trust. This local interface runs existing scripts, shows evidence, checks signed receipts and packages selected files. It is not a clinical system, transaction relay or trust authority. Synthetic data only.")
try:
    st.caption(f"Checkout: {ops.git('rev-parse', '--short', 'HEAD')} | "
               + ("dirty working tree" if ops.git("status", "--porcelain") else "clean working tree"))
except Exception as exc:
    st.error(str(exc))
    st.stop()

whats_this("Checkout", "A Git revision identifies the source code. A dirty working tree contains local changes not captured by that revision. Keep the checkout unchanged while running experiments.")

with st.sidebar:
    st.header("Machine setup")
    whats_this("Machine setup", "Install prerequisites in the local environment used to launch this UI. The commands below are terminal instructions, not actions taken by displaying them. Docker runs reference services, Python runs DIET tools, and OpenSSL supports cryptography. Never enter privileged credentials here.")
    st.caption("UI bootstrap installs user-space dependencies and Chromium, not OS packages.")
    st.write("If browser system libraries are missing, run this in your DIET terminal:")
    st.code("bash scripts/bootstrap.sh", language="bash")
    whats_this("Terminal bootstrap", "Unlike the UI bootstrap, the default terminal command can install browser operating-system dependencies. Run it separately if needed when no UI job is active.")
    st.caption("Enter any sudo password only in the terminal. Do not run bootstrap concurrently with UI jobs.")
    st.write("Peer and verifier tests require the selected Python dependencies and OpenSSL:")
    st.code("python -m pip install -r deploy/peer/requirements.txt", language="bash")
    whats_this("Peer and verifier dependencies", "Installs Python libraries listed in the requirements file into your current environment. It does not install OpenSSL itself or establish trust in any participant.")

execute, inspect, verify, export = st.tabs(["Execute", "Inspect", "Verify receipts", "Export"])
with execute:
    whats_this("Execute", "Choose an existing runbook command. The UI starts it locally and records the command, source revision, output and observed exit code. It does not accept arbitrary shell commands or change Git branches.")
    st.warning("UI runs are serialized. Do not run CLI/CI stacks against the same local Docker host, "
               "switch branches or edit the checkout during execution. UI bootstrap skips privileged OS package installation.")
    choices = ops.commands()
    key = st.selectbox("Command", list(choices), format_func=lambda k: choices[k]["label"])
    st.code(" ".join(choices[key]["argv"]), language="bash")
    whats_this("Selected command", COMMAND_HELP.get(key, "This command is defined in config/operator-commands.json; specific help is not yet supplied.") + "\n\nThe displayed command is the exact configured argument list.")
    if st.button("Execute selected command", type="primary", disabled=bool(ops.active_run())):
        try:
            name = ops.launch(key)
            st.session_state["selected_run"] = name
            st.rerun()
        except Exception as exc:
            st.error(str(exc))
    st.button("Refresh command availability")
    whats_this("Execute and refresh", "Execute starts a local worker. Only one UI job may hold its lock; manually started CLI or CI jobs are not covered. Refresh rereads choices and current state without running a test.")

    whats_this("Live output and exit status", "The active run holds the UI lock. Combined standard output and errors refresh every two seconds; long logs show only the tail. Exit code zero means command success, nonzero means it did not report success, and a missing record means unknown. Check experiment results too. Closing the browser is not a cancel command.")

    @st.fragment(run_every="2s")
    def live():
        active = ops.active_run()
        st.write("Active UI run: " + (active or "none"))
        name = active or st.session_state.get("selected_run")
        if name and (ops.RUNS / name / "operator.log").is_file():
            run = ops.RUNS / name
            text, truncated = ops.preview(run / "operator.log", tail=True)
            st.caption(name + (" · last 24 KB" if truncated else ""))
            st.code(text or "(no output yet)", language="text")
            status = run / "operator-exit.json"
            if status.is_file():
                st.json(json.loads(status.read_text()))
            elif not active:
                st.warning("No exit record; execution outcome unknown.")
    live()

with inspect:
    whats_this("Inspect", "Choose a local run and examine its original output files (artifacts). The UI previews without changing them. Runner summaries are not substitutes for underlying logs, payloads, topology or independently verified receipts.")
    history = ops.runs()
    if not history:
        st.info("No local runs yet.")
    else:
        names = [p.name for p in history]
        selected = st.selectbox("Run", names, index=names.index(st.session_state["selected_run"])
                                if st.session_state.get("selected_run") in names else 0)
        run = ops.RUNS / selected
        inventory = ops.files(run)
        st.caption(f"{len(inventory)} files · {sum((run / n).stat().st_size for n in inventory):,} bytes")
        whats_this("Run and inventory", "The run name identifies a local evidence folder. Count and size describe files visible to this UI, not everything produced. Known state directories, symlinks and some key/database filenames are excluded; this is not secret detection. Refresh inventory to see newly collected files.")
        for name in ["operator-exit.json", "exit-status.json", "result.json",
                     "effective-config-comparison.json", "p019/result.json", "p019/topology.json",
                     "p019/sender-ledger-summary.json", "p019/recipient-ledger-summary.json",
                     "p019/independent-verifier.json"]:
            if name in inventory:
                with st.expander(name, expanded=True):
                    st.markdown(artifact_help(name))
                    st.code(ops.preview(run / name)[0], language="json")
        st.caption("Runner results are observations at the recorded revision, not independent A01–A12 acceptance.")
        if "p019/result.json" in inventory:
            try:
                raw, size = ops.read_artifact(run, "p019/result.json", 128000)
                if len(raw) != size:
                    raise ValueError("Result summary incomplete")
                result = json.loads(raw)
                st.write("Authenticated experiment — reported observations")
                whats_this("Authenticated observations", "PASS means the runner's scoped assertions passed. HTTP 200 means a request returned successfully; 403 means the recipient refused it. Replay repeats the original transaction. Payer POST counts before/first/final show whether another backend request was observed. Authority removed checks operation without a live issuer. CDS cards are decision-support responses, not proof of correct medical advice. Receipt classification is the runner's result, not final acceptance.")
                st.table([{"Observation": label, "Reported": str(value)} for label, value in [
                    ("Stage status", result.get("status", "unknown")),
                    ("First HTTP status", result.get("first", {}).get("status", "unknown")),
                    ("Replay HTTP status", result.get("replay", {}).get("status", "unknown")),
                    ("Policy denial HTTP status", result.get("denied", {}).get("status", "unknown")),
                    ("Payer POST count (before/first/final)", " / ".join(str(result.get(k, "unknown")) for k in
                        ("backend_posts_before", "backend_posts_after_first", "backend_posts_final"))),
                    ("Authority removed", result.get("authority_removed_before_exchange", "unknown")),
                    ("CDS cards", result.get("cards", "unknown")),
                    ("Runner-reported receipt classification", result.get("verification", "not recorded"))]])
            except (ValueError, OSError, AttributeError) as exc:
                st.warning("Cannot read reported stage summary: " + str(exc))
        if inventory:
            name = st.selectbox("Inspect artifact", inventory)
            whats_this("Selected artifact", artifact_help(name) + " The preview shows at most the first 24 KB; original bytes are unchanged.")
            text, truncated = ops.preview(run / name)
            if truncated:
                st.caption("Preview truncated to first 24 KB; original file unchanged.")
            st.code(text, language="json" if name.endswith(".json") else "text")
        st.button("Refresh inventory")

with verify:
    whats_this("Verify receipts", "An off-path verifier checks signed sender and recipient statements against a signed directory and your independent expectation. It does not contact the clinical backend, approve transactions or need private keys. It checks copied public artifacts.")
    st.caption("Offline verification of public artifacts only. MATCH means agreement of signed commitments, not clinical truth, authorization or conformance.")
    if not history:
        st.info("No local run artifacts yet.")
    else:
        vname = st.selectbox("Evidence run", [p.name for p in history], key="verify_run")
        whats_this("Evidence run", "Choose an authenticated run with public issuer, directory and receipt files under p019/public/. Earlier experiments may lack them. Missing evidence is not permission to use private participant state.")
        vrun = ops.RUNS / vname
        inventory = ops.files(vrun)
        public = [n for n in inventory if n.startswith("p019/public/")]
        pems = [n for n in public if n.endswith(".pem") and Path(n).name.startswith("issuer")]
        directories = [n for n in public if Path(n).name.startswith("directory-") and n.endswith(".jws")]
        receipts_available = [n for n in public if Path(n).name.startswith("receipt-") and n.endswith(".jws")]
        if not pems or not directories or not receipts_available:
            st.info("This run does not yet contain selectable public issuer and signed receipt artifacts. Use an authenticated run with P-023 public evidence export; do not browse participant state or private keys.")
        else:
            st.caption("Supply the issuer PEM SHA-256 from independent trusted provisioning evidence, not from the bundle being verified. For this controlled local experiment compare the public pin retained by the participant at provisioning; this does not establish an external issuer identity.")
            with st.form("verify_artifacts"):
                issuer = st.selectbox("Issuer public PEM", pems, index=None)
                whats_this("Issuer public PEM", "PEM is a text encoding for the public key that verifies the directory signature. It is not a private signing key. Possession of the public key alone does not establish who should be trusted.")
                pin = st.text_input("Independently established issuer PEM SHA-256")
                whats_this("Issuer SHA-256 pin", "A SHA-256 hash is a 64-character hexadecimal fingerprint of exact file bytes. Enter the lowercase fingerprint retained through trusted provisioning independently of the bundle. The UI rejects a PEM whose bytes do not match. Copying the pin from the same untrusted bundle does not establish independent trust.")
                directory = st.selectbox("Signed directory JWS", directories, index=None)
                whats_this("Signed directory JWS", "JSON Web Signature (JWS) is a standard signed-statement format. The directory identifies participants and published keys for a particular snapshot. The verifier checks the signature using the pinned issuer key and evaluates the snapshot; it is not a live membership lookup.")
                receipts = st.multiselect("Signed receipt JWS files", receipts_available)
                whats_this("Signed receipts", "Select the sender's observation and recipient's result for the transaction. Each is signed by its own participant key and binds transaction and content commitments. Copies of one receipt are not a second signer. Include relevant conflicting statements; do not cherry-pick a matching pair.")
                st.caption("Supply the expected transaction from an independent transaction record; do not infer it from the receipts being checked.")
                tx = st.text_input("Expected transaction ID")
                whats_this("Expected transaction ID", "Unique identifier for the transaction you intend to verify. Obtain it from an independently retained transaction record, not the receipts being checked.")
                sender = st.text_input("Expected sender ID")
                whats_this("Expected sender ID", "Participant expected to initiate the transaction. Use the exact independently recorded participant identifier, not a display name or patient identity.")
                recipient = st.text_input("Expected recipient ID")
                whats_this("Expected recipient ID", "Participant expected to receive the transaction. Use its exact independently recorded identifier, not a network address or patient identifier.")
                operation = st.text_input("Expected operation")
                whats_this("Expected operation", "Exact operation identifier from the independent transaction record, such as crd-encounter-start-v1 in the current experiment. It describes the kind of exchange, not its clinical correctness.")
                confirmed = st.checkbox("I have independently established the issuer pin and transaction expectation; selected artifacts are public synthetic evidence.")
                whats_this("Confirm and verify", "Confirm that the pin and expectation came from independent evidence and selected files are public synthetic evidence. Verify copies the bytes, checks the pin and invokes the independent command-line verifier. It does not repair receipts, repeat the clinical transaction or alter source evidence.")
                submitted = st.form_submit_button("Verify selected receipts", disabled=bool(ops.active_run()))
            if submitted:
                st.session_state.pop("verification_report", None)
                try:
                    if not confirmed or not issuer or not directory:
                        raise ValueError("Confirm independent inputs and select the public evidence files")
                    expected = dict(tx_id=tx, sender_id=sender, recipient_id=recipient, operation=operation)
                    report = ops.verify_run(vrun, issuer, directory, receipts, expected, pin.strip())
                    st.session_state["verification_report"] = report
                except Exception as exc:
                    st.error(str(exc))
            report = st.session_state.get("verification_report")
            if report and report["run"] == vname:
                st.caption("Last verification of copied bytes; verify again after any input or artifact change.")
                result = report["report"]
                st.write("Classification: " + result["classification"])
                advertised = result.get("expected_operation_advertised_by_both")
                snapshot_current = result.get("snapshot_valid_at_evaluation")
                st.write("Expected operation advertised by both participants: " +
                         ("Yes" if advertised is True else "No" if advertised is False else "Not established"))
                st.write("Directory snapshot valid at evaluation: " +
                         ("Yes" if snapshot_current is True else "No" if snapshot_current is False else "Not established"))
                if advertised is False:
                    st.warning("The supplied directory does not advertise the expected operation for both participants. Signed agreement does not establish authorization.")
                if snapshot_current is False:
                    st.info("The snapshot is not valid at evaluation time. Historical verification can still succeed when the claimed observation times fall within its validity interval. This does not establish current trust.")
                whats_this("Directory and operation checks", "These are separate checks reported by the verifier, not additional signatures or changes to its classification. The operation flag describes what both participants advertised in the supplied snapshot, not whether a local policy allowed a particular request. The snapshot validity flag describes its validity at evaluation, not at the claimed observation times. Historical MATCH can coexist with a snapshot that is no longer current. A missing flag means not established, not No.")
                whats_this("Verification classification", "**MATCH:** valid signed commitments agree for the expected transaction and required phases are present. **MISMATCH:** valid statements conflict. **INVALID:** evidence failed validation. **INCOMPLETE:** a required observation is missing. **UNVERIFIED:** required verification material or checks were unavailable. Read per-record reasons. MATCH is not proof of clinical truth, consent, policy enforcement or conformance.")
                st.json(report)
                whats_this("Verification report", "Downloadable JSON records exact input hashes, supplied expectation and issuer pin, verifier revision, evaluation time, exit code and classification. It describes the copied bytes at that evaluation; verify again after changes. Keep original evidence too.")
                st.download_button("Download verification report", json.dumps(report, indent=2) + "\n",
                                   vname + "-verification.json", "application/json")


with export:
    whats_this("Export", "Package selected local evidence into a ZIP for review elsewhere. The UI preserves original bytes and relative paths and creates an inventory with SHA-256 hashes. It does not upload, redact or certify completeness.")
    if not history:
        st.info("No local runs to export.")
    else:
        active = ops.active_run()
        name = st.selectbox("Export run", [p.name for p in history], key="export_run")
        run = ops.RUNS / name
        inventory = ops.files(run)
        defaults = [n for n in inventory if n in {
            "operator-run.json", "operator-exit.json", "exit-status.json", "result.json",
            "online.json", "offline.json", "restored.json", "effective-config-comparison.json",
            "topology-before.json", "topology-restored.json", "diet-source-sha.txt",
            "provider-source-sha.txt", "readiness-regression.log", "packet-capture-status.txt",
            "p019/result.json", "p019/topology.json", "p019/sender-ledger-summary.json",
            "p019/recipient-ledger-summary.json", "p019/versions.txt", "p019/openssl-version.txt",
            "p019/cryptography-openssl-version.txt", "p019/python-packages.txt",
            "p019/independent-verifier.json"} or n.startswith("p019/public/")]
        selected_files = st.multiselect("Files", inventory, default=defaults, key="files_" + name)
        whats_this("Run and selected files", "Choose a run and review its files. Defaults favor result summaries, topology and public receipt evidence; add relevant files after inspection. Default selection is not a completeness or privacy guarantee. Limit: 32 MiB of selected source data; use the CLI archive process for larger sets.")
        confirmed = st.checkbox("I have reviewed the selected files; synthetic data only, no credentials or sensitive content.")
        whats_this("Review and prepare ZIP", "Confirm every selected file is safe to share. Filename filtering cannot detect every secret or sensitive payload. Prepare takes a snapshot and creates a manifest; it is disabled while a UI job is active. It does not send the archive anywhere.")
        if active == name:
            st.warning("Wait for the active execution before exporting.")
        if st.button("Prepare evidence ZIP", disabled=not confirmed or not selected_files or bool(active)):
            st.session_state.pop("archive", None)
            try:
                data, digest = ops.export(run, selected_files)
                st.session_state["archive"] = (name, tuple(selected_files), data, digest)
            except Exception as exc:
                st.error(str(exc))
        archive = st.session_state.get("archive")
        if confirmed and archive and archive[:2] == (name, tuple(selected_files)) and not active:
            st.code("SHA-256: " + archive[3])
            whats_this("ZIP fingerprint and download", "The displayed SHA-256 fingerprints the complete prepared ZIP. Compare it with an independently retained fingerprint after transfer. The manifest provides separate file hashes. Download saves the snapshot; a matching hash does not establish completeness.")
            st.download_button("Download evidence ZIP", archive[2], name + ".zip", "application/zip")
        st.caption("Export hashes selected original bytes, including nested experiment artifacts. This is a prepared snapshot, not completeness, conformance or acceptance. Never export participant state or private keys; filename filtering is not redaction.")

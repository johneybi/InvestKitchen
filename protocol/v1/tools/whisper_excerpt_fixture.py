"""One entirely synthetic Whisper broadcast with a corrected utterance and a viewer."""

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import secrets
import subprocess

from protocol.v1.adapters.whisper_excerpt import WhisperExcerptReader
from protocol.v1.runtime.market_edition_store import MarketEditionStore
from protocol.v1.runtime.whisper_reference import TranscriptPin
from protocol.v1.tools.analysis_method_fixture import SyntheticMentorExcerpts


RUN = "synthetic-stage3"
SUBJECT = "synthetic:whisper-coverage"
ORIGINAL_AT = "2026-02-01T00:00:00+00:00"
CORRECTION_AT = "2026-02-03T00:00:00+00:00"
ORIGINAL = "Compare new orders with the existing backlog."
CORRECTION = "Compare new signed orders with the existing backlog."
VIEWER = "Viewer question: count the whole backlog?"
HOST_SENTENCE = "🎙 " + ORIGINAL


def _sentence(text, start, end, *, status="confirmed", role="mentor", name="mentor-a"):
    return {"text": text, "start_ms": start, "end_ms": end,
            "speaker": {"status": status, "role": role, "name": name}}


def _export(root, utterance, revision, available, before, focus, after, start=0):
    packet = {
        "run_id": RUN, "utterance_id": utterance, "revision_id": revision, "available_at": available,
        "status": "interrupted", "before": before, "focus": focus, "after": after,
        "start_char": start, "end_char": len(focus["text"]), "last_confirmed": {"start_ms": 17000, "end_ms": 19400},
    }
    raw = json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode()
    digest = sha256(raw).hexdigest()
    directory = root / RUN / utterance
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{digest}.json").write_bytes(raw)
    return f"https://whisper-studio.invalid/{RUN}/{utterance}/{digest}"


class StageThreeMentorExcerpts(SyntheticMentorExcerpts):
    def __init__(self, archive):
        super().__init__()
        viewer = _sentence(VIEWER, 4000, 6500, role="viewer", name="synthetic-viewer")
        host = _sentence(HOST_SENTENCE, 7000, 12000)
        following = _sentence("The recording briefly drops here.", 14000, 16200, status="uncertain", role=None, name=None)
        self.original_ref = _export(archive, "host", "original", ORIGINAL_AT, viewer, host, following, start=2)
        self.corrected_ref = _export(archive, "host", "correction-1", CORRECTION_AT, viewer,
                                     {**host, "text": "🎙 " + CORRECTION}, following, start=2)
        self.viewer_ref = _export(archive, "viewer", "original", ORIGINAL_AT, None, viewer, host)
        self._pinned("whisper-original", ORIGINAL, self.original_ref, ORIGINAL_AT)
        self._pinned("whisper-correction", CORRECTION, self.corrected_ref, CORRECTION_AT)
        # Deliberately erroneous intake label to exercise the read-side attribution boundary.
        self._pinned("whisper-viewer", VIEWER, self.viewer_ref, ORIGINAL_AT)
        self.claims[0]["mentor_history"] = {"source_role": "citation", "origin_claim_id": "claim:pasted:whisper-original"}
        correction = next(row for row in self.claims if row["claim_id"] == "claim:pasted:whisper-correction")
        correction["supersedes_claim_id"] = "claim:pasted:whisper-original"
        correction["mentor_history"]["reason"] = "Whisper owner corrected the word signed."

    def _pinned(self, key, text, reference, at):
        self.add(key, "whisper-coverage", "mentor-a", text, at=at)
        self.evidence[-1]["source"]["url_or_external_id"] = reference
        self.evidence[-1]["source"]["provider_or_publisher"] = "Whisper Studio"

    def overlay(self, *, as_of):
        overlay = super().overlay(as_of=as_of)
        if overlay is None:
            return None
        rows = [deepcopy(row) for row in overlay["claims"]
                if datetime.fromisoformat(row["effective_at"]["value"]) <= as_of]
        if as_of >= datetime.fromisoformat(CORRECTION_AT):
            next(row for row in rows if row["claim_id"] == "claim:pasted:whisper-original")[
                "registration_state"] = "superseded"
        return {"claims": rows, "evidence": overlay["evidence"]}


def seed_t07(database, reference):
    filename = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "intraday-edition-ingest"
    preopen = json.loads((filename / "preopen.json").read_text(encoding="utf-8"))
    intraday = json.loads((filename / "intraday.json").read_text(encoding="utf-8"))
    source = {**intraday["snapshot"]["sources"][0], "excerpt": ORIGINAL,
              "document_ref": TranscriptPin.parse(reference).edition_ref}
    intraday["snapshot"]["sources"] = [source, {**source, "source_id": "same-words-unpinned", "document_ref": "other-report"}]
    intraday["report"]["candidates"][0]["evidence"][0]["source_ids"].append("same-words-unpinned")
    store = MarketEditionStore(database)
    store.initialize()
    for edition in (preopen, intraday):
        raw = json.dumps(edition, ensure_ascii=False).encode()
        store.accept_scoped(edition["edition_id"], sha256(raw).hexdigest(), raw,
                     lambda kind: {"scope_id": "fixture-t07", "publisher_id": "synthetic", "kind": kind})
    return intraday["edition_id"], (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat()


@contextmanager
def launch_whisper(service_dir, root):
    service = (service_dir / "server.js").resolve(strict=True)
    script = """
const { createTranscriptServer } = await import(process.argv[1]);
const [stateDir, accessKey, root, run] = process.argv.slice(2);
const engine = { async run() { throw Error("Live engine is outside the synthetic test."); } };
const bridge = await createTranscriptServer({ engine, stateDir, accessKey, excerptArchive: { root, allowedRunIds: [run] } });
console.log(await bridge.listen(0));
process.stdin.resume();
process.stdin.once("end", () => bridge.close());
"""
    with subprocess.Popen(
        ["node", "--input-type=module", "--eval", script, service.as_uri(), str(root / "whisper-state"),
         secrets.token_urlsafe(32), str(root / "excerpt-archive"), RUN],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as process:
        try:
            reader = WhisperExcerptReader(process.stdout.readline().strip())
            yield reader
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

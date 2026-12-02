"""Exercise the complete synthetic edition uploads through the v1 intake and read tools."""

from base64 import b64encode
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl
from threading import Thread

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import pytest

from protocol.v1.runtime.market_edition_store import IngestError, RECEIPT_FIELDS
from protocol.v1.session_authority import SessionAuthorityProducer
from protocol.v1.tests.test_market_edition_ingest import certificates, encode, grant, read_database, store  # noqa: F401
from protocol.v1.tests.test_session_authority import _brief
from protocol.v1.transport.market_edition_https import MarketEditionHTTPS, PublishApproval


@pytest.fixture
def uploads():
    directory = Path(__file__).with_name("fixtures") / "intraday-edition-ingest"
    return tuple((directory / name).read_bytes() for name in ("preopen.json", "intraday.json", "intraday-correction.json"))


def _accept(store, raw, *, scope="research"):
    return store.accept_scoped(json.loads(raw)["edition_id"], sha256(raw).hexdigest(), raw,
                               lambda kind: {**grant(), "kind": kind, "scope_id": scope})


@pytest.fixture(params=["shared", "separate"])
def signed_intake(tmp_path, store, request):
    publisher = certificates(tmp_path)
    key = Ed25519PrivateKey.generate()
    public_key = tmp_path / "operator.pem"
    public_key.write_bytes(key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
    intraday_key = key
    intraday_public = tmp_path / "intraday-operator.pem"
    if request.param == "separate":
        intraday_key = Ed25519PrivateKey.generate()
        intraday_public.write_bytes(
            intraday_key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
        )
    paths = {kind: tmp_path / f"{kind}.json" for kind in ("preopen", "intraday")}
    signers = {"preopen": key, "intraday": intraday_key}

    def approve(file_kind, *, signer=None, **updates):
        now = datetime.now(timezone.utc)
        policy = {
            **grant(), "kind": file_kind, "policy_id": f"fixture-{file_kind}", "version": 1, "active": True,
            "instance_id": "fixture", "action": "market_edition.publish", "market": "KR",
            "certificate_sha256": sha256(publisher.public_bytes(Encoding.DER)).hexdigest(),
            "not_before": (now - timedelta(minutes=1)).isoformat(),
            "expires_at": (now + timedelta(minutes=5)).isoformat(),
        }
        raw = encode({**policy, **updates})
        signer_key = signers[signer or file_kind]
        paths[file_kind].write_bytes(encode({
            "policy": b64encode(raw).decode(), "signature": b64encode(signer_key.sign(raw)).decode(),
        }))

    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_tls.load_cert_chain(tmp_path / "nas.pem", tmp_path / "nas-key.pem")
    server_tls.load_verify_locations(cafile=str(tmp_path / "ca.pem"))
    server_tls.verify_mode = ssl.CERT_REQUIRED
    client_tls = ssl.create_default_context(cafile=str(tmp_path / "ca.pem"))
    client_tls.load_cert_chain(tmp_path / "publisher.pem", tmp_path / "publisher-key.pem")
    approval = PublishApproval(paths["preopen"], public_key, "fixture", intraday_policy=paths["intraday"],
                               intraday_operator_key=intraday_public)
    with MarketEditionHTTPS(("127.0.0.1", 0), server_tls, store, approval) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def put(raw):
            edition_id = json.loads(raw)["edition_id"]
            with closing(HTTPSConnection("127.0.0.1", server.server_port, context=client_tls, timeout=5)) as conn:
                conn.request("PUT", f"/internal/v1/market-editions/{edition_id}", raw, {
                    "Content-Type": "application/json", "X-Payload-SHA256": sha256(raw).hexdigest(),
                })
                response = conn.getresponse()
                return response.status, json.loads(response.read())

        try:
            yield put, approve, paths, request.param == "separate"
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_signed_kinds_preserve_exact_intraday_bytes_and_receipts(signed_intake, uploads, store):
    put, approve, paths, separate_keys = signed_intake
    correction = json.loads(uploads[2])
    denied = (403, {"error": "publish_not_authorized"})
    approve("preopen")
    assert put(uploads[0])[0] == 201
    assert put(uploads[1]) == denied
    paths["intraday"].write_bytes(paths["preopen"].read_bytes())
    assert put(uploads[1]) == denied

    if separate_keys:
        approve("intraday", signer="preopen")
        assert put(uploads[1]) == denied
        approve("preopen", signer="intraday")
        assert put(uploads[0]) == denied
        approve("preopen")
        assert put(uploads[0])[0] == 200

    approve("intraday")
    paths["preopen"].unlink()
    assert put(uploads[0]) == denied
    receipts = []
    for raw, revision in zip(uploads[1:], (1, 2), strict=True):
        status, receipt = put(raw)
        assert status == 201 and receipt["revision"] == revision
        assert set(receipt) == set(RECEIPT_FIELDS) and receipt["payload_sha256"] == sha256(raw).hexdigest()
        assert put(raw) == (200, receipt)
        receipts.append(receipt)
    assert put(uploads[1]) == (200, receipts[0])
    same_id = {**correction, "report": {**correction["report"], "summary": "Different bytes"}}
    assert put(encode(same_id)) == (409, {"error": "edition_id_conflict"})
    counts, stored = read_database(store)
    assert counts == [3, 3, 6]
    assert {(raw, digest) for raw, digest, _, _ in stored} == {(raw, sha256(raw).hexdigest()) for raw in uploads}


@pytest.mark.parametrize("mismatch", ["missing", "scope", "trade_date", "market", "preopen_parent"])
def test_rejects_invalid_baseline_selection(uploads, store, mismatch):
    preopen, first, _ = map(json.loads, uploads)
    if mismatch != "missing":
        _accept(store, uploads[0], scope="other" if mismatch == "scope" else "research")
    if mismatch == "trade_date":
        first["trade_date"] = "2026-11-21"
    elif mismatch == "market":
        first["market"] = "US"
    elif mismatch == "preopen_parent":
        first["parent_edition_id"] = preopen["edition_id"]
    expected = {"market": "invalid_schema", "preopen_parent": "head_conflict"}
    before = read_database(store)
    with pytest.raises(IngestError, match=expected.get(mismatch, "invalid_baseline")):
        _accept(store, encode(first))
    assert read_database(store) == before


def test_correction_keeps_its_original_baseline(uploads, store):
    preopen, first, correction = map(json.loads, uploads)
    _accept(store, uploads[0])
    _accept(store, uploads[1])
    preopen_revision = {**preopen, "edition_id": "11000000-0000-4000-8000-000000000002",
                        "parent_edition_id": preopen["edition_id"]}
    _accept(store, encode(preopen_revision))
    before = read_database(store)
    with pytest.raises(IngestError, match="baseline_conflict"):
        _accept(store, encode({**correction, "baseline_edition_id": preopen_revision["edition_id"]}))
    with pytest.raises(IngestError, match="head_conflict"):
        _accept(store, encode({**correction, "parent_edition_id": None}))
    assert read_database(store) == before
    assert _accept(store, uploads[2])[1]["revision"] == 2
    assert correction["baseline_edition_id"] == first["baseline_edition_id"] == preopen["edition_id"]
    assert any(row[0] == uploads[2] and row[2] == 2 for row in read_database(store)[1])


def test_legacy_publish_cannot_accept_intraday_and_kind_revocation_rolls_back(uploads, store):
    preopen, intraday, _ = uploads

    def legacy(raw):
        return store.accept(json.loads(raw)["edition_id"], sha256(raw).hexdigest(), raw, grant)

    _, baseline = legacy(preopen)
    before = read_database(store)
    with pytest.raises(IngestError, match="publish_not_authorized"):
        legacy(intraday)
    revoked = iter([{**grant(), "kind": "intraday"}, None])
    with pytest.raises(IngestError, match="grant_changed"):
        store.accept_scoped(json.loads(intraday)["edition_id"], sha256(intraday).hexdigest(), intraday,
                            lambda _: next(revoked))
    assert read_database(store) == before
    assert legacy(preopen) == (200, baseline)


def test_market_editions_do_not_publish_trading_authority(uploads, store, tmp_path):
    preopen, first, _ = map(json.loads, uploads)
    trade_date = preopen["trade_date"]
    brief = _brief()
    brief["applicable_session_date"] = trade_date
    brief["source_documents"][0]["applicable_session_date"] = trade_date
    producer = SessionAuthorityProducer(trade_date)
    published_utc = datetime.fromisoformat(preopen["published_at"]).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    event = producer.append_brief(brief, occurred_at=published_utc)
    exchange = tmp_path / "session-exchange"
    producer.publish_exchange(exchange, published_at=published_utc)
    before = {path: path.read_bytes() for path in exchange.rglob("*") if path.is_file()}
    assert before and event.manifest["producer_id"] == "investkitchen"

    for raw in uploads:
        assert _accept(store, raw)[0] == 201
    with pytest.raises(IngestError, match="invalid_schema"):
        _accept(store, encode({**first, "producer_id": "investkitchen", "event_id": event.manifest["event_id"]}))
    assert {path: path.read_bytes() for path in exchange.rglob("*") if path.is_file()} == before

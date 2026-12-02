"""Smoke-test the exact published receiver archive in a disposable Compose project."""

from base64 import b64encode
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import time
import uuid

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import pytest

from protocol.v1.tests.test_market_edition_ingest import certificates, edition, encode  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from release_common import COMPOSE_FILES, digest, synology_archive_identity  # noqa: E402


@pytest.mark.skipif(not os.environ.get("IK_TEST_MARKET_BUNDLE"), reason="requires a packaged receiver and Docker")
def test_packaged_receiver_replays_signed_receipts_after_recreate(tmp_path, edition):
    bundle = Path(os.environ["IK_TEST_MARKET_BUNDLE"]).resolve()
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    archive = bundle / "image.tar"
    assert manifest["target"] == "market-edition"
    assert digest(archive) == manifest["image_sha256"]
    project = "ik-package-test-" + uuid.uuid4().hex[:12]
    state, trust, client = (tmp_path / name for name in ("state", "trust", "client"))
    for directory in (state, trust, client):
        directory.mkdir()
    publisher = certificates(client)
    (trust / "publisher-ca.pem").write_bytes((client / "ca.pem").read_bytes())
    for filename in ("nas.pem", "nas-key.pem"):
        (client / filename).replace(trust / filename)
    operator = Ed25519PrivateKey.generate()
    (trust / "operator-public.pem").write_bytes(operator.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
    intraday_operator = Ed25519PrivateKey.generate()
    (trust / "intraday-operator-public.pem").write_bytes(
        intraday_operator.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    )
    now = datetime.now(timezone.utc)

    def approve(kind, filename, signer):
        payload = encode({
            "policy_id": f"fixture-{kind}", "version": 1, "active": True, "instance_id": "fixture",
            "action": "market_edition.publish", "market": "KR", "kind": kind,
            "publisher_id": "fixture", "scope_id": "fixture",
            "certificate_sha256": sha256(publisher.public_bytes(Encoding.DER)).hexdigest(),
            "not_before": (now - timedelta(minutes=1)).isoformat(), "expires_at": (now + timedelta(hours=1)).isoformat(),
        })
        (trust / filename).write_bytes(encode({"policy": b64encode(payload).decode(),
                                               "signature": b64encode(signer.sign(payload)).decode()}))

    approve("preopen", "publish-approval.json", operator)
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    uid = getattr(os, "getuid", lambda: 1000)()
    gid = getattr(os, "getgid", lambda: 1000)()
    envfile = tmp_path / "receiver.env"
    envfile.write_text(
        f"MARKET_EDITION_IMAGE={manifest['image']}\nMARKET_EDITION_UID={uid}\nMARKET_EDITION_GID={gid}\n"
        f"MARKET_EDITION_LAN_IP=127.0.0.1\nMARKET_EDITION_PORT={port}\n"
        f"MARKET_EDITION_STATE='{state.as_posix()}'\nMARKET_EDITION_TRUST='{trust.as_posix()}'\n"
        "MARKET_EDITION_INSTANCE=fixture\n", encoding="utf-8",
    )
    compose_file, = COMPOSE_FILES["market-edition"]
    cli = ["compose", "--project-name", project, "--env-file", str(envfile), "-f", str(bundle / compose_file)]
    env = {key: value for key, value in os.environ.items() if not key.startswith(("COMPOSE_", "MARKET_EDITION_"))}

    def docker(*args):
        return subprocess.check_output(["docker", *args], timeout=90, encoding="utf-8", env=env).strip()

    def start(*args):
        docker(*cli, "up", "-d", "--no-build", "--pull", "never", *args, "market-edition")
        container = docker(*cli, "ps", "--quiet", "market-edition")
        image = docker("inspect", "--format", "{{.Image}}", container)
        assert synology_archive_identity(archive, image, manifest["source_sha"]) == manifest["image_id"]
        return container

    tls = ssl.create_default_context(cafile=str(client / "ca.pem"))
    tls.load_cert_chain(client / "publisher.pem", client / "publisher-key.pem")

    def publish(payload):
        raw = encode(payload)
        cutoff = time.monotonic() + 20
        while True:
            try:
                with closing(HTTPSConnection("127.0.0.1", port, timeout=4, context=tls)) as connection:
                    connection.request("PUT", f"/internal/v1/market-editions/{payload['edition_id']}", raw,
                                       {"Content-Type": "application/json", "X-Payload-SHA256": sha256(raw).hexdigest()})
                    response = connection.getresponse()
                    return response.status, json.loads(response.read())
            except (ConnectionError, TimeoutError):
                if time.monotonic() >= cutoff:
                    raise
                time.sleep(0.2)

    config = json.loads(docker(*cli, "config", "--format", "json"))
    assert set(config["services"]) == {"market-edition"}
    command = config["services"]["market-edition"]["command"]
    intraday_enabled = "--intraday-policy" in command
    separate_operator = "--intraday-operator-key" in command
    docker("load", "-i", str(archive))
    try:
        initial = start()
        status, preopen = publish(edition)
        assert status == 201 and preopen["payload_sha256"] == sha256(encode(edition)).hexdigest()
        known_receipts = [(edition, preopen)]
        if intraday_enabled:
            intraday = deepcopy(edition)
            intraday.update(edition_id="30000000-0000-4000-8000-000000000001", kind="intraday",
                            baseline_edition_id=edition["edition_id"])
            assert publish(intraday) == (403, {"error": "publish_not_authorized"})
            if separate_operator:
                assert command[command.index("--intraday-operator-key") + 1] == "/trust/intraday-operator-public.pem"
                approve("intraday", "publish-intraday-approval.json", operator)
                assert publish(intraday) == (403, {"error": "publish_not_authorized"})
            approve("intraday", "publish-intraday-approval.json", intraday_operator if separate_operator else operator)
            status, receipt = publish(intraday)
            assert status == 201 and receipt["payload_sha256"] == sha256(encode(intraday)).hexdigest()
            known_receipts.append((intraday, receipt))
        previous = digest(state / "editions.sqlite")
        assert start("--force-recreate") != initial
        for payload, receipt in known_receipts:
            assert publish(payload) == (200, receipt)
        assert digest(state / "editions.sqlite") == previous
    finally:
        docker(*cli, "down", "--timeout", "3")

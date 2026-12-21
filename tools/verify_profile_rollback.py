"""Rehearse stopped synthetic web-profile recovery in two Windows product checkouts."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile


SCRIPT = r'''
import json, sys
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from starlette.testclient import TestClient
from protocol.v1.deployment.local_web import SCOPE, init_profile, register_publisher, running_lock, web_app
from protocol.v1.runtime.web_market_import import signed_file

profile = Path(sys.argv[1]); seed = sys.argv[2] == "seed"; password = sys.stdin.read()
origin = "http://127.0.0.1:8765"; account = "/api/v1/manual-portfolios/manual-local/first-account"
raw = Path("protocol/v1/fixtures/local-web-edition.example.json").read_bytes()
edition_id = json.loads(raw)["edition_id"]
if seed:
    init_profile(profile, password)
    key = Ed25519PrivateKey.generate()
    register_publisher(profile, {"scope_id": SCOPE, "publisher_id": "synthetic-recovery",
        "public_key": key.public_key().public_bytes_raw().hex(), "kinds": ["preopen"]})

with running_lock(profile / "web.lock"), TestClient(web_app(profile, 8765, Path("apps/web/dist")),
        base_url=origin, client=("127.0.0.1", 50000)) as client:
    login = client.post("/api/v1/local-session", headers={"Origin": origin}, json={"subject": "local", "password": password})
    assert login.status_code == 201
    headers = {"Origin": origin, "X-CSRF-Token": login.json()["csrf"]}
    def approve(domain, target, values):
        review = client.post(f"/api/v1/{domain}/previews", headers=headers, json={"target": target, "values": values})
        assert review.status_code == 201
        item = review.json()
        applied = client.post(f"/api/v1/reviews/{item['request_id']}/decisions", headers=headers,
            json={"request_id": item["request_id"], "content_hash": item["content_hash"], "action": "approve"})
        assert applied.status_code == 200 and applied.json()["status"] == "applied"
    if seed:
        envelope = signed_file(raw, scope_id=SCOPE, publisher_id="synthetic-recovery", key=key)
        approve("market-import", "", {"file": json.dumps(envelope)})
        approve("manual-portfolio", "manual-local/first-account", {"mode": "initial", "display_name": "Synthetic recovery",
            "observed_at": {"precision": "date_only", "value": "2026-11-18"}, "rows": [
                {"symbol": "100001", "venue": "KRX", "name": "Synthetic holding", "quantity": 3, "selected": True},
                {"currency": "KRW", "amount": 105, "selected": True}]})
    snapshot = client.get(account)
    original = client.get(f"/api/v1/market-editions/{edition_id}/original")
    assert snapshot.status_code == original.status_code == 200
    data = snapshot.json()
    assert data["positions"][0]["quantity"] == 3 and data["cash"][0]["amount"] == 105
    print(json.dumps({"checkpoint": data["checkpoint_id"], "market_payload": original.json()["payload_sha256"]}))
'''


def fingerprint(folder):
    return {path.relative_to(folder).as_posix(): sha256(path.read_bytes()).hexdigest()
            for path in folder.rglob("*") if path.is_file()}


def run(checkout, profile, mode, password):
    interpreter = checkout / ".venv/Scripts/python.exe"
    result = subprocess.run([str(interpreter), "-B", "-c", SCRIPT, str(profile), mode],
                            cwd=checkout, input=password, encoding="utf-8", capture_output=True, check=True)
    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--previous", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ik-mono-recovery-") as scratch:
        workspace = Path(scratch)
        profile, backup, restored = (workspace / name for name in ("profile", "backup", "restored"))
        password = secrets.token_urlsafe(24)
        expected = run(args.current.resolve(), profile, "seed", password)
        initial_hashes = fingerprint(profile)
        # The seed process has exited and released the lock. Both destinations are new.
        shutil.copytree(profile, backup)
        shutil.copytree(backup, restored)
        assert initial_hashes == fingerprint(backup) == fingerprint(restored)
        assert run(args.previous.resolve(), restored, "read", password) == expected
        assert run(args.current.resolve(), restored, "read", password) == expected
        assert fingerprint(profile) == fingerprint(backup) == initial_hashes
    print("PASS stopped synthetic profile copy, previous/current readback and unchanged source backup")


if __name__ == "__main__":
    main()

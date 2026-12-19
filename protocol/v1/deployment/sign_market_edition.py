"""Sign an existing market edition JSON file for local web import."""
import argparse
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from protocol.v1.runtime.market_edition_store import IngestError, MarketEditionStore, MAX_PAYLOAD, decode_object
from protocol.v1.runtime.web_market_import import signed_file


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", required=True)
    parser.add_argument("--publisher", required=True)
    parser.add_argument("--private-key", required=True, type=Path, help="Ed25519 PEM kept in the publisher's store")
    parser.add_argument("--edition", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        with args.private_key.open("rb") as handle:
            key = load_pem_private_key(handle.read(4096), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError
        with args.edition.open("rb") as handle:
            raw = handle.read(MAX_PAYLOAD + 1)
        file = signed_file(raw, scope_id=args.scope, publisher_id=args.publisher, key=key)
        MarketEditionStore(None)._validate(decode_object(raw).get("edition_id"), file["payload_sha256"], raw)
        with args.out.open("x", encoding="ascii") as handle:
            json.dump(file, handle, separators=(",", ":"))
    except (OSError, ValueError, TypeError, RecursionError, IngestError):
        parser.exit(1, "Could not sign the market edition. Check the key, edition, and unused output path.\n")


if __name__ == "__main__":
    main()

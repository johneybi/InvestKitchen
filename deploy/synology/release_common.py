"""Shared Synology release artifact format. Uses only the Python standard library."""

from hashlib import sha256
import json
import re
import tarfile

SHA = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
COMPOSE_FILES = {
    "core": tuple("deploy/synology/" + name for name in (
        "compose.yml", "control-plane-api-key.example", "toss-market-readonly.example.json",
        "account-bindings.example.json", "toss-account-readonly.example.json",
        "nhplug-account-readonly.example.json",
    )),
    "market-edition": ("deploy/synology/market-edition.compose.yml",),
}
CLIENTS = "clients"
RELEASE_TARGETS = frozenset((*COMPOSE_FILES, CLIENTS))
INITIAL_TARGETS = frozenset(("market-edition", CLIENTS))
MAX_CLIENT_SOURCE = 16 << 20


class ReleaseError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise ReleaseError(message)


def digest(path):
    checksum = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            checksum.update(block)
    return checksum.hexdigest()


def synology_archive_identity(archive, loaded_id, source):
    """Use the config digest reported by the supported DSM Docker engine."""
    with tarfile.open(archive) as bundle:
        rows = json.load(bundle.extractfile("manifest.json"))
        index = json.load(bundle.extractfile("index.json"))
        require(len(rows) == 1 and len(index["manifests"]) == 1, "expected a single Synology image archive")
        data = bundle.extractfile(rows[0]["Config"]).read()
        config_id = "sha256:" + sha256(data).hexdigest()
        config = json.loads(data)
        require(config["config"]["Labels"]["org.opencontainers.image.revision"] == source
                and config["os"] == "linux" and config["architecture"] == "amd64",
                "Synology archive config has unexpected platform or revision")
        manifest_id = index["manifests"][0]["digest"]
        require(IMAGE_ID.fullmatch(manifest_id), "invalid Synology image manifest digest")
        require(loaded_id in (config_id, manifest_id), "builder loaded a different Synology image")
        return config_id


def image_ref(target, source, run_id):
    if target == "core":
        return f"trademind-runtime:synology-{source}-{run_id}"
    return f"investkitchen-market-edition:{source}-{run_id}"

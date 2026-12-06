"""Logical, content-addressed references to Whisper Studio observations."""

from dataclasses import dataclass
import re


REF = re.compile(r"https://whisper-studio\.invalid/([A-Za-z0-9_-]{1,64})/([A-Za-z0-9_-]{1,64})/([0-9a-f]{64})")


@dataclass(frozen=True)
class TranscriptPin:
    run_id: str
    utterance_id: str
    snapshot_sha256: str

    @classmethod
    def parse(cls, value):
        match = REF.fullmatch(value) if isinstance(value, str) else None
        return cls(*match.groups()) if match else None

    @property
    def origin_id(self):
        return f"whisper:{self.run_id}:{self.utterance_id}"

    @property
    def edition_ref(self):
        return f"whisper:sha256:{self.snapshot_sha256}"

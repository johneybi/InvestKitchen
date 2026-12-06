"""Read one approved, pinned observation from the local Whisper Studio MCP."""

import http.client
import json
import re
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

TOOL = "read_pinned_transcript_excerpt"
WIRE = "2026-07-28"


class ExcerptUnavailable(RuntimeError):
    pass


class Speaker(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    status: Literal["confirmed", "uncertain", "unknown"]
    role: Literal["mentor", "viewer", "other"] | None
    name: str | None = Field(max_length=128)


class MediaRange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    start_ms: int = Field(ge=0, le=2**53-1)
    end_ms: int = Field(ge=1, le=2**53-1)


class Sentence(MediaRange):
    text: str = Field(min_length=1, max_length=2500)
    speaker: Speaker


class Edition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str
    utterance_id: str
    revision_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    available_at: str
    status: Literal["running", "completed", "failed", "stopped", "interrupted"]
    before: Sentence | None
    focus: Sentence
    after: Sentence | None
    start_char: int = Field(ge=0)
    end_char: int = Field(ge=1)
    last_confirmed: MediaRange

    def quote(self):
        return self.focus.text[self.start_char:self.end_char]

    def validate_pin(self, pin):
        if (self.run_id, self.utterance_id) != (pin.run_id, pin.utterance_id):
            raise ValueError("Invalid transcript identity")
        spans = [row for row in (self.before, self.focus, self.after) if row is not None]
        if (not 0 <= self.start_char < self.end_char <= len(self.focus.text)
                or any(row.start_ms >= row.end_ms for row in (*spans, self.last_confirmed))
                or any(left.end_ms > right.start_ms for left, right in zip(spans, spans[1:]))
                or self.last_confirmed.end_ms < spans[-1].end_ms):
            raise ValueError("Invalid transcript range")
        for row in spans:
            speaker = row.speaker
            if speaker.status == "confirmed":
                if not speaker.role or not speaker.name or not speaker.name.strip():
                    raise ValueError("Invalid speaker attribution")
            elif speaker.role is not None or speaker.name is not None:
                raise ValueError("Unconfirmed speaker has attribution")
        if "T" not in self.available_at or datetime.fromisoformat(self.available_at).tzinfo is None:
            raise ValueError("Invalid transcript clock")


class WhisperExcerptReader:
    def __init__(self, endpoint):
        url = urlsplit(endpoint)
        if (url.scheme != "http" or url.hostname != "127.0.0.1" or url.netloc != f"127.0.0.1:{url.port}"
                or not url.port or url.query or url.fragment
                or re.fullmatch(r"/[A-Za-z0-9_-]{32,128}/mcp", url.path) is None):
            raise ValueError("Whisper excerpts require a local MCP endpoint")
        self._port = url.port
        self._path = url.path

    def read(self, pin):
        args = {
            "run_id": pin.run_id, "utterance_id": pin.utterance_id, "snapshot_sha256": pin.snapshot_sha256,
        }
        request = {"id": 1, "jsonrpc": "2.0", "method": "tools/call", "params": {
            "name": TOOL, "arguments": args, "_meta": {
                "io.modelcontextprotocol/protocolVersion": WIRE,
                "io.modelcontextprotocol/clientCapabilities": {},
            },
        }}
        headers = {"Accept": "application/json", "Content-Type": "application/json",
                   "MCP-Protocol-Version": WIRE, "Mcp-Method": "tools/call", "Mcp-Name": TOOL}
        connection = http.client.HTTPConnection("127.0.0.1", self._port, timeout=4)
        try:
            connection.request("POST", self._path, json.dumps(request), headers)
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError("Whisper MCP request rejected")
            raw = response.read(196_609)
            if len(raw) > 196_608:
                raise ValueError("Whisper MCP response too large")
            reply = json.loads(raw)
            if reply["id"] != 1 or reply["jsonrpc"] != "2.0" or reply["result"].get("isError"):
                raise ValueError("Invalid Whisper MCP response")
            data = reply["result"]["structuredContent"]
            if data["status"] == "not_found":
                return None
            if data["status"] != "ok" or data["snapshot_sha256"] != pin.snapshot_sha256:
                raise ValueError("Invalid Whisper pin")
            edition = Edition.model_validate(data["edition"])
            edition.validate_pin(pin)
            return edition
        except (OSError, ValueError, KeyError, AttributeError, TypeError, http.client.HTTPException):
            raise ExcerptUnavailable("Whisper excerpt unavailable") from None
        finally:
            connection.close()

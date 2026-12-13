"""Newline-delimited JSON framing shared by the helper daemon and its client."""

from __future__ import annotations

import json

#: Refuse absurdly large frames to avoid memory abuse.
MAX_FRAME = 1 << 20  # 1 MiB


class ProtocolError(Exception):
    """Raised when a frame cannot be encoded or decoded."""


class DaemonError(Exception):
    """An error reported by the helper daemon."""

    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def encode_frame(payload: dict) -> bytes:
    """Encode a JSON object as one newline-terminated frame."""
    try:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:  # pragma: no cover - defensive
        raise ProtocolError(f"cannot encode frame: {exc}") from exc
    if len(body) > MAX_FRAME:
        raise ProtocolError("frame too large")
    return body + b"\n"


def decode_frame(raw: bytes) -> dict:
    """Decode one frame, validating that it is a JSON object."""
    if len(raw) > MAX_FRAME + 1:
        raise ProtocolError("frame too large")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"invalid frame: {exc}") from exc
    if not isinstance(payload, dict):
        raise ProtocolError("frame must be a JSON object")
    return payload


def error_response(request_id, message: str, code: int = -32000) -> dict:
    return {"id": request_id, "error": {"code": code, "message": message}}


def result_response(request_id, result) -> dict:
    return {"id": request_id, "result": result}

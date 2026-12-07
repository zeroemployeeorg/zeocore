"""In-process fake for YouTube's resumable upload server.

The fake server keeps real byte offsets, so tests can drop a connection mid-chunk
(with part of the chunk stored), lose an answer after the bytes landed, expire a
session, or refuse an unauthenticated link, and then check that the device resumes
at the right byte and never creates a second video.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

PREFIX = "https://www.googleapis.com/upload/youtube/v3/"


@dataclass
class Response:
    status_code: int
    headers: Mapping[str, str] = field(default_factory=dict)
    text: str = ""


@dataclass
class Session:
    kind: str
    size: int
    meta: dict[str, Any]
    data: bytearray = field(default_factory=bytearray)
    expired: bool = False
    resource: dict[str, Any] | None = None


@dataclass
class Video:
    video_id: str
    title: str
    size: int
    privacy: str
    publish_at: str | None
    published_at: str
    content_sha256: str
    processing: str = "succeeded"
    upload: str = "processed"


class FakeYouTube:
    """Upload sessions plus the channel's videos, captions and playlists."""

    def __init__(self) -> None:
        self.sessions: dict[str, Session] = {}
        self.videos: dict[str, Video] = {}
        self.thumbnails: dict[str, str] = {}
        self.captions: dict[str, list[dict[str, str]]] = {}
        self.playlists: dict[str, list[str]] = {}
        self.puts: list[tuple[str, str]] = []
        #: Hooks a test sets to break the next request(s).
        self.drop_after: int | None = None  # store this many bytes, then drop
        self.lose_final_answer = False
        self.fail_statuses: list[int] = []
        self.require_token = False
        self.force_privacy: str | None = None

    # The device side -------------------------------------------------

    def open(self, kind: str, size: int, meta: dict[str, Any]) -> str:
        url = f"{PREFIX}{kind}?upload_id=u{len(self.sessions) + 1}"
        self.sessions[url] = Session(kind, size, meta)
        return url

    def put(
        self, url: str, *, headers: Mapping[str, str], content: bytes, timeout: float
    ) -> Response:
        del timeout
        content_range = headers["Content-Range"]
        self.puts.append((url, content_range))
        if self.require_token and "Authorization" not in headers:
            return Response(401, text=_error("authError"))
        if self.fail_statuses:
            return Response(self.fail_statuses.pop(0))
        session = self.sessions.get(url)
        if session is None or session.expired:
            return Response(404, text=_error("notFound"))
        if session.resource is not None:
            return Response(200, text=json.dumps(session.resource))
        spec = content_range.removeprefix("bytes ")
        if spec.startswith("*/"):
            return self._incomplete(session)
        return self._accept(session, spec, content)

    def _accept(self, session: Session, spec: str, content: bytes) -> Response:
        span, _, total = spec.partition("/")
        start, _, end = span.partition("-")
        start_i, end_i = int(start), int(end)
        assert int(total) == session.size
        assert end_i - start_i + 1 == len(content)
        if start_i > len(session.data):
            return Response(400, text=_error("badRange"))
        # Bytes YouTube already has are accepted again harmlessly.
        fresh = content[len(session.data) - start_i :]
        if self.drop_after is not None:
            session.data.extend(fresh[: self.drop_after])
            self.drop_after = None
            raise httpx.ReadError("connection reset by peer")
        session.data.extend(fresh)
        if len(session.data) < session.size:
            return self._incomplete(session)
        session.resource = self._complete(session)
        if self.lose_final_answer:
            self.lose_final_answer = False
            raise httpx.ReadTimeout("answer lost")
        return Response(200, text=json.dumps(session.resource))

    def _incomplete(self, session: Session) -> Response:
        if not session.data:
            return Response(308)
        return Response(308, {"Range": f"bytes=0-{len(session.data) - 1}"})

    def _complete(self, session: Session) -> dict[str, Any]:
        digest = hashlib.sha256(bytes(session.data)).hexdigest()
        if session.kind == "videos":
            video_id = f"vid{len(self.videos) + 1:08d}"
            status = session.meta["status"]
            self.videos[video_id] = Video(
                video_id=video_id,
                title=session.meta["metadata"]["title"],
                size=session.size,
                privacy=self.force_privacy or status["privacy"],
                publish_at=status.get("publish_at"),
                published_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                content_sha256=digest,
            )
            return {"id": video_id, "status": {"privacyStatus": status["privacy"]}}
        if session.kind == "thumbnails/set":
            self.thumbnails[session.meta["video_id"]] = digest
            return {"items": [{"default": {"url": "https://i.ytimg.com/x.jpg"}}]}
        track = {
            "caption_id": f"cap{sum(len(v) for v in self.captions.values()) + 1}",
            "language": session.meta["language"],
            "name": session.meta["name"],
        }
        self.captions.setdefault(session.meta["video_id"], []).append(track)
        return {"id": track["caption_id"]}

    def expire_all(self) -> None:
        for session in self.sessions.values():
            session.expired = True


def _error(reason: str) -> str:
    return json.dumps({"error": {"errors": [{"reason": reason}]}})

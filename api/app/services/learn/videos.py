"""Video: converting, captions, and watching with one stream for each person."""

from __future__ import annotations

import tempfile
import uuid
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

from app import parsing
from app.adapters.storage import content_storage, private_storage
from app.core import audit
from app.core.db import TenantSession
from app.core.errors import Conflict, NotFound
from app.core.principal import Principal
from app.core.security import utcnow
from app.jobs.queue import enqueue
from app.models import CourseStep, Enrolment, PlaySession, StepAttempt, UsageDay, Video
from app.repositories import learn as repo
from app.repositories import ops
from app.schemas import learn as s
from app.schemas.knowledge import fields
from app.services import limits, uploads
from app.services.knowledge.people import check_language
from app.services.learn import captions as caption_files
from app.services.learn import progress, questions
from app.services.learn.courseware import Job

#: A segment's address works this long. The player asks for the playlist again before that.
SEGMENT_SECONDS = 300
#: A viewer who stops reporting has gone, and the session cannot be used again.
IDLE = timedelta(minutes=15)
METER = "video_minutes"


def _event(db: TenantSession, action: str, row: Video, ref: str | None, **d: Any) -> None:
    audit.record(db, action, entity_type="video", entity_id=str(row.id), actor_ref=ref, **d)


def get(db: TenantSession, video_id: uuid.UUID, *, lock: bool = False) -> Video:
    row = repo.one(db, Video, video_id, lock=lock)
    if row is None:
        raise NotFound("Video not found")
    return row


def _key(tenant_id: str, video_id: uuid.UUID, name: str) -> str:
    return f"{tenant_id}/hls/{video_id}/{name}"


def _thumbnail(row: Video) -> str | None:
    if row.status != "ready":
        return None
    key = _key(row.tenant_id, row.id, "thumbnail.jpg")
    return content_storage().presign_view(key, "image/jpeg")


def out(db: TenantSession, rows: Sequence[Video]) -> list[s.VideoOut]:
    languages: dict[uuid.UUID, list[str]] = {}
    for c in repo.captions(db, [r.id for r in rows]):
        languages.setdefault(c.video_id, []).append(c.language)
    return [
        s.VideoOut.model_validate(
            {
                **fields(s.VideoOut, r),
                "renditions": [x["name"] for x in r.renditions],
                "captions": languages.get(r.id, []),
                "thumbnail": _thumbnail(r),
            }
        )
        for r in rows
    ]


def listing(db: TenantSession) -> list[s.VideoOut]:
    return out(db, repo.every(db, Video))


def add(
    db: TenantSession, actor: Principal, *, upload_id: uuid.UUID, title: str, watermark: bool
) -> Video:
    upload = uploads.get(db, actor, upload_id)
    if upload.kind != "video" or upload.status != "ready":
        raise Conflict("The upload is not ready", code="upload_not_ready")
    row = Video(
        id=uuid.uuid4(), tenant_id=db.tenant_id, upload_id=upload.id, title=title,
        watermark=watermark, created_by_ref=actor.actor_ref,
    )  # fmt: skip
    db.add(row)
    db.flush()
    _event(db, "video.added", row, actor.actor_ref, sha256=upload.sha256, watermark=watermark)
    enqueue(db, "video.convert", video_id=str(row.id))
    return row


def job(db: TenantSession, video_id: uuid.UUID) -> tuple[Job, str] | None:
    row = get(db, video_id)
    upload = ops.upload(db, row.upload_id)
    if row.status != "processing" or upload is None or upload.object_key is None:
        return None
    return Job(db.tenant_id, row.id, upload.object_key), upload.media_type or "video/mp4"


def convert(work: Job, media_type: str) -> dict[str, Any]:
    """Outside any transaction. Raises ``ParseError`` for a file that can never work."""
    with tempfile.TemporaryDirectory(prefix="swift-video-") as folder:
        source = Path(folder) / "video"
        private_storage().save(work.object_key, source)
        with parsing.run("video", source, timeout=11 * 3600, kind=media_type) as done:
            files = [
                (f"{r['name']}/{i:05d}.ts", done.path(f"{r['name']}_{i:05d}.ts"), "video/mp2t")
                for r in done.reply["renditions"]
                for i in range(len(r["segments"]))
            ]
            files.append(("thumbnail.jpg", done.path("thumbnail.jpg"), "image/jpeg"))
            content_storage().put_files(
                (_key(work.tenant_id, work.courseware_id, name), path, kind)
                for name, path, kind in files
            )
            return done.reply


def finish(
    db: TenantSession, video_id: uuid.UUID, found: dict[str, Any] | None, error: str = ""
) -> None:
    row = get(db, video_id, lock=True)
    if row.status != "processing":
        return
    if found is None:
        row.status, row.reason = "failed", error
        _event(db, "video.failed", row, None, reason=error)
        return
    row.status, row.seconds = "ready", found["seconds"]
    row.width, row.height, row.renditions = found["width"], found["height"], found["renditions"]
    _event(
        db, "video.ready", row, None, seconds=int(row.seconds),
        renditions=[r["name"] for r in row.renditions],
    )  # fmt: skip


def save_captions(
    db: TenantSession, actor: Principal, video_id: uuid.UUID, *, language: str, text: str
) -> s.CaptionsSaved:
    check_language(language)
    row = get(db, video_id)
    if row.status != "ready":
        raise Conflict("The video is not ready", code="video_not_ready")
    cues, problems = caption_files.read(text, row.seconds)
    if problems:
        return s.CaptionsSaved(saved=False, problems=problems)
    store_captions(db, actor, row.id, language=language, cues=cues)
    return s.CaptionsSaved(saved=True, problems=[])


def cues(db: TenantSession, video_id: uuid.UUID, language: str) -> list[dict[str, Any]]:
    found = next((c for c in repo.captions(db, [video_id]) if c.language == language), None)
    if found is None:
        raise NotFound("The video has no captions in this language")
    return found.cues


def store_captions(
    db: TenantSession, actor: Principal, video_id: uuid.UUID, *, language: str,
    cues: list[dict[str, Any]],
) -> None:  # fmt: skip
    row = get(db, video_id)
    repo.save_captions(
        db,
        {
            "video_id": row.id,
            "language": language,
            "cues": cues,
            "added_by_ref": actor.actor_ref,
            "updated_at": utcnow(),
        },
    )
    _event(db, "video.captioned", row, actor.actor_ref, language=language, cues=len(cues))


# ---------------------------------------------------------------------------- watching


def play(
    db: TenantSession,
    who: Principal,
    video: Video,
    *,
    attempt: StepAttempt | None = None,
    step: CourseStep | None = None,
) -> s.PlayOut:
    """Starting a video ends whatever this person was watching, on any device."""
    limits.hit(limits.LAUNCHES, str(who.user_id))
    if video.status != "ready":
        raise Conflict("The video is not ready", code="video_not_ready")
    now = utcnow()
    repo.end_plays(db, who.actor_ref, now)
    db.flush()
    row = PlaySession(
        id=uuid.uuid4(), tenant_id=db.tenant_id, viewer_ref=who.actor_ref, video_id=video.id,
        attempt_id=attempt.id if attempt else None, started_at=now, last_beat_at=now,
    )  # fmt: skip
    db.add(row)
    db.flush()
    state = attempt.state if attempt else {}
    return s.PlayOut(
        id=row.id,
        title=step.title if step else video.title,
        seconds=video.seconds,
        width=video.width,
        height=video.height,
        playlist=f"/api/play/{row.id}/index.m3u8",
        thumbnail=_thumbnail(video),
        watermark=who.display_name if video.watermark else None,
        captions=[
            s.CaptionTrack.model_validate(c, from_attributes=True)
            for c in repo.captions(db, [video.id])
        ],
        questions=[
            s.AskedAt(**questions.ask(q).model_dump(), at=q["at"])
            for q in (step.frozen if step else [])
        ],
        answered=list(state.get("answers", {})),
        position=state.get("position", 0),
    )


def _live(
    db: TenantSession, who: Principal, play_id: uuid.UUID, *, lock: bool = False
) -> PlaySession:
    row = repo.one(db, PlaySession, play_id, lock=lock)
    if row is None or row.viewer_ref != who.actor_ref:
        raise NotFound("Video not found")
    if row.ended_at or row.last_beat_at < utcnow() - IDLE:
        raise Conflict("The video was started somewhere else", code="playing_elsewhere")
    return row


def index(db: TenantSession, who: Principal, play_id: uuid.UUID) -> str:
    video = get(db, _live(db, who, play_id).video_id)
    lines = ["#EXTM3U", "#EXT-X-VERSION:3"]
    for r in video.renditions:
        lines += [
            f"#EXT-X-STREAM-INF:BANDWIDTH={r['bandwidth']},RESOLUTION={r['width']}x{r['height']}",
            f"{r['name']}.m3u8",
        ]
    return "\n".join(lines) + "\n"


def playlist(db: TenantSession, who: Principal, play_id: uuid.UUID, name: str) -> str:
    video = get(db, _live(db, who, play_id).video_id)
    rendition = next((r for r in video.renditions if r["name"] == name), None)
    if rendition is None:
        raise NotFound("Video not found")
    lengths = rendition["segments"]
    lines = [
        "#EXTM3U", "#EXT-X-VERSION:3", "#EXT-X-PLAYLIST-TYPE:VOD", "#EXT-X-MEDIA-SEQUENCE:0",
        f"#EXT-X-TARGETDURATION:{int(max(lengths)) + 1}",
    ]  # fmt: skip
    storage = content_storage()
    for i, length in enumerate(lengths):
        key = _key(db.tenant_id, video.id, f"{name}/{i:05d}.ts")
        lines += [
            f"#EXTINF:{length:.6f},",
            storage.presign_view(key, "video/mp2t", SEGMENT_SECONDS),
        ]
    return "\n".join([*lines, "#EXT-X-ENDLIST"]) + "\n"


def merge(ranges: Sequence[Sequence[float]]) -> list[list[float]]:
    out: list[list[float]] = []
    for start, end in sorted((a, b) for a, b in ranges):
        if out and start <= out[-1][1] + 0.5:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def beat(db: TenantSession, who: Principal, play_id: uuid.UUID, body: s.Beat) -> s.BeatOut:
    row = _live(db, who, play_id, lock=True)
    video, now = get(db, row.video_id), utcnow()
    elapsed = (now - row.last_beat_at).total_seconds()
    row.last_beat_at = now
    new = [[a, min(b, video.seconds)] for a, b in body.watched if a < min(b, video.seconds)]
    played = sum(b - a for a, b in new)
    if new:
        # Real time, not video time, and never more than the pause between two reports.
        repo.meter(db, now.date(), METER, min(elapsed, played, 60) / 60)
    if row.attempt_id is None:
        return s.BeatOut(done=False, watched_percent=0)
    enrolment, attempt, step = _attempt(db, row)
    if played > elapsed * 2.5 + 15:
        repo.add_flag(db, attempt.id, "time_exceeds_clock", now)
    ranges = merge([*attempt.state.get("watched", []), *new])
    attempt.state = {**attempt.state, "watched": ranges, "position": body.position}
    attempt.seconds += int(min(elapsed, 60)) if new else 0
    attempt.changed_at = now
    return _settle(db, enrolment, attempt, step, video)


def _attempt(db: TenantSession, row: PlaySession) -> tuple[Enrolment, StepAttempt, CourseStep]:
    assert row.attempt_id
    attempt = repo.one(db, StepAttempt, row.attempt_id)
    enrolment = repo.one(db, Enrolment, attempt.enrolment_id, lock=True) if attempt else None
    step = repo.one(db, CourseStep, attempt.step_id) if attempt else None
    if attempt is None or enrolment is None or step is None:
        raise NotFound("Video not found")
    return enrolment, attempt, step


def _settle(
    db: TenantSession, enrolment: Enrolment, attempt: StepAttempt, step: CourseStep, video: Video
) -> s.BeatOut:
    """Done when enough was watched and every question has an answer."""
    seen = sum(b - a for a, b in attempt.state.get("watched", []))
    percent = min(100, round(100 * seen / video.seconds)) if video.seconds else 100
    answers = attempt.state.get("answers", {})
    if (
        not attempt.completed
        and percent >= step.body.get("watch_percent", 90)
        and all(q["id"] in answers for q in step.frozen)
    ):
        score = (
            sum(answers[q["id"]] for q in step.frozen) / len(step.frozen) if step.frozen else None
        )
        progress.finish(db, enrolment, attempt, passed=None, score=score)
    return s.BeatOut(done=attempt.completed, watched_percent=percent)


def answer(db: TenantSession, who: Principal, play_id: uuid.UUID, body: s.AnswerIn) -> s.Answered:
    row = _live(db, who, play_id, lock=True)
    if row.attempt_id is None:
        raise Conflict("A preview takes no answers", code="preview")
    enrolment, attempt, step = _attempt(db, row)
    q = questions.by_id(step.frozen, body.question_id)
    right = questions.is_right(q, body)
    # The first answer is the one that counts. Trying again is for learning.
    answers = {q["id"]: right, **attempt.state.get("answers", {})}
    attempt.state = {**attempt.state, "answers": answers}
    _settle(db, enrolment, attempt, step, get(db, row.video_id))
    return s.Answered(right=right, explanation=q["explanation"])


def usage(db: TenantSession) -> Sequence[UsageDay]:
    return repo.usage(db, utcnow().date() - timedelta(days=90))

"""Turns an uploaded video into HLS renditions with ffmpeg, which reads only the given file."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from app.parsing import ParseError

LADDER = {360: 800, 480: 1400, 720: 2800, 1080: 5000}  # short side in pixels: kbit/s
MAX_SECONDS = 4 * 3600
SEGMENT = 6
#: Naming the format stops ffmpeg from guessing one that opens other files or addresses.
FORMATS = {"video/mp4": "mov", "video/quicktime": "mov", "video/webm": "matroska"}


def _run(*args: str) -> str:
    done = subprocess.run(args, capture_output=True, text=True, check=False)  # noqa: S603
    if done.returncode != 0:
        raise ParseError("video_unreadable")
    return done.stdout


def _source(kind: str) -> list[str]:
    return ["-protocol_whitelist", "file", "-f", FORMATS[kind], "-i", "input"]


def size_of(width: int, height: int, short: int) -> tuple[int, int]:
    """Scale the short side to ``short`` and keep the shape. Encoders need even numbers."""
    scale = short / min(width, height)
    return round(width * scale / 2) * 2, round(height * scale / 2) * 2


def build(kind: str) -> dict[str, Any]:
    probe = json.loads(
        _run("ffprobe", "-v", "error", *_source(kind), "-print_format", "json", "-show_streams",
             "-show_format")
    )  # fmt: skip
    streams = probe.get("streams", [])
    picture = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if picture is None:
        raise ParseError("no_picture")
    seconds = float(probe.get("format", {}).get("duration") or picture.get("duration") or 0)
    if not 0 < seconds <= MAX_SECONDS:
        raise ParseError("video_too_long" if seconds else "video_unreadable")
    width, height = int(picture["width"]), int(picture["height"])
    turned = next((x["rotation"] for x in picture.get("side_data_list", []) if "rotation" in x), 0)
    if int(turned) % 180:
        width, height = height, width
    if not 16 <= min(width, height) or max(width, height) > 8192:
        raise ParseError("video_unreadable")

    shortest = min(width, height)
    steps = [s for s in LADDER if s <= shortest] or [shortest // 2 * 2]
    renditions = [_rendition(kind, s, size_of(width, height, s)) for s in steps]
    _run(
        "ffmpeg", "-v", "error", "-y", "-ss", str(round(min(seconds / 10, 10), 2)), *_source(kind),
        "-frames:v", "1", "-vf", "scale='min(640,iw)':-2", "-f", "image2", "thumbnail.jpg",
    )  # fmt: skip
    return {
        "seconds": round(seconds, 2),
        "width": width,
        "height": height,
        "sound": any(s.get("codec_type") == "audio" for s in streams),
        "renditions": renditions,
    }


def _rendition(kind: str, short: int, size: tuple[int, int]) -> dict[str, Any]:
    name = f"{short}p"
    rate = LADDER.get(short, 500)
    _run(
        "ffmpeg", "-v", "error", "-y", *_source(kind), "-map", "0:v:0", "-map", "0:a:0?",
        "-sn", "-dn", "-map_metadata", "-1", "-vf", f"scale={size[0]}:{size[1]},setsar=1",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-maxrate", f"{rate}k", "-bufsize", f"{rate * 2}k",
        "-force_key_frames", f"expr:gte(t,n_forced*{SEGMENT})",
        "-c:a", "aac", "-b:a", "128k", "-ac", "2",
        "-f", "hls", "-hls_time", str(SEGMENT), "-hls_playlist_type", "vod",
        "-hls_segment_filename", f"{name}_%05d.ts", f"{name}.m3u8",
    )  # fmt: skip
    listed = Path(f"{name}.m3u8").read_text(encoding="utf-8")
    lengths = [float(x) for x in re.findall(r"#EXTINF:([\d.]+)", listed)]
    if not lengths:
        raise ParseError("video_unreadable")
    peak = max(
        Path(f"{name}_{i:05d}.ts").stat().st_size * 8 / max(length, 0.5)
        for i, length in enumerate(lengths)
    )
    return {
        "name": name,
        "width": size[0],
        "height": size[1],
        "bandwidth": int(peak),
        "segments": lengths,
    }

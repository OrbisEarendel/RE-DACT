"""Short silent MP4 export via Linux anonymous, seekable memory descriptors.

Only FFmpeg's fd: transport is enabled, and external track references are off.
Transcode from raw pixels so auxiliary streams and source metadata cannot pass
through. Every frame is scanned again after the final encode.
"""

from __future__ import annotations

import json
import os
import subprocess
from fractions import Fraction
from functools import lru_cache
from typing import BinaryIO

import numpy as np

from redact.entity import Entity
from redact.gate import GateConfig, InputTooLarge
from redact.policy.policy import select

_MAX_FRAMES = 200
_MAX_PIXELS = 100_000_000
_INPUT = ["-f", "mov", "-enable_drefs", "0", "-protocol_whitelist", "fd", "-i", "fd:"]


def _run(args: list[str], *, source=None, destination=subprocess.PIPE):
    try:
        result = subprocess.run(
            args, stdin=source or subprocess.DEVNULL, stdout=destination,
            stderr=subprocess.DEVNULL, timeout=60, check=True,
        )
    except (subprocess.SubprocessError, OSError):
        raise ValueError("Video processing failed") from None
    return result.stdout


@lru_cache(maxsize=1)
def video_available() -> bool:
    if not hasattr(os, "memfd_create"):
        return False
    try:
        for program in ["ffmpeg", "ffprobe"]:
            if b"fd" not in _run([program, "-hide_banner", "-protocols"]).split():
                return False
        return b"libx264" in _run(["ffmpeg", "-hide_banner", "-encoders"]).split()
    except ValueError:
        return False


def _memory_file() -> BinaryIO:
    return os.fdopen(os.memfd_create("media"), "w+b")


def _probe(source: BinaryIO):
    source.seek(0)
    info = _run([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-of", "json",
        "-show_entries", "stream=width,height,nb_frames,avg_frame_rate:stream_side_data=rotation",
        *_INPUT,
    ], source=source)
    try:
        stream = json.loads(info)["streams"][0]
        width, height = int(stream["width"]), int(stream["height"])
        count = int(stream["nb_frames"])
        rate = Fraction(stream["avg_frame_rate"])
        rotation = sum(int(s.get("rotation", 0)) for s in stream.get("side_data_list", []))
    except (IndexError, KeyError, ValueError, TypeError, ZeroDivisionError):
        raise ValueError("A standard MP4 with a known frame count is required") from None
    if (rotation % 90 or width % 2 or height % 2 or not 0 < rate <= 60
            or not 0 < min(width, height) <= 1080 or max(width, height) > 1920
            or not 0 < count <= _MAX_FRAMES or width * height * count > _MAX_PIXELS):
        raise InputTooLarge("Video exceeds frame, rate, rotation or dimension limits")
    if rotation % 180:
        width, height = height, width
    return width, height, count, rate


def _decode(source: BinaryIO, target: BinaryIO, spec):
    width, height, count, _ = spec
    expected = width * height * count * 3
    source.seek(0)
    _run([
        "ffmpeg", "-v", "error", "-xerror", "-nostdin", "-threads", "1",
        "-max_pixels", str(1920 * 1080), *_INPUT,
        "-map", "0:v:0", "-fps_mode", "passthrough", "-frames:v", str(count + 1),
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-threads", "1",
        "-fs", str(expected + 1), "fd:",
    ], source=source, destination=target)
    if target.seek(0, os.SEEK_END) != expected:
        raise ValueError("Decoded frame count does not match the video header")


def _encode(source: BinaryIO, target: BinaryIO, spec):
    width, height, count, rate = spec
    source.seek(0)
    _run([
        "ffmpeg", "-v", "error", "-xerror", "-nostdin", "-protocol_whitelist", "fd",
        "-f", "rawvideo", "-s", f"{width}x{height}", "-pix_fmt", "bgr24",
        "-framerate", str(rate), "-i", "fd:", "-frames:v", str(count),
        "-an", "-map_metadata", "-1", "-c:v", "libx264", "-threads", "1",
        "-pix_fmt", "yuv420p", "-f", "mp4", "fd:",
    ], source=source, destination=target)
    if target.seek(0, os.SEEK_END) > GateConfig.from_env().max_input_bytes:
        raise InputTooLarge("Encoded video exceeds the output size limit")
    if _probe(target) != spec:
        raise ValueError("Output video shape or duration changed")


def process_video(data: bytes, level: int, enabled_types: set[str] | None, annotate: bool):
    from redact.media import _entities, _image_document, _render

    if not video_available():
        raise ValueError("Video support unavailable")
    chosen: list[Entity] = []
    residual: list[Entity] = []
    with _memory_file() as clip, _memory_file() as frames:
        clip.write(data)
        spec = _probe(clip)
        width, height, count, _ = spec
        stride = width * height * 3
        for verify in (False, True):
            frames.truncate(0)
            frames.seek(0)
            _decode(clip, frames, spec)
            for index in range(count):
                frames.seek(stride * index)
                image = np.frombuffer(frames.read(stride), dtype=np.uint8).reshape(height, width, 3)
                doc = _image_document(image)
                hits = _entities(doc)
                if verify:
                    residual.extend(hits)
                else:
                    selected = select(hits, level, enabled_types)
                    chosen.extend(selected)
                    result = _render(image, doc, selected, "label" if annotate else "box")
                    frames.seek(stride * index)
                    frames.write(result.tobytes())
            if not verify:
                clip.truncate(0)
                clip.seek(0)
                _encode(frames, clip, spec)
        clip.seek(0)
        return clip.read(), chosen, residual

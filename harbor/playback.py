"""Plan a rendition from probed streams and browser capabilities."""

import hashlib
import json
import shutil
import subprocess

from flask import abort

from harbor.background import HIDDEN

FORMATS = "mov,matroska,webm,avi,mpegts,mpeg"
INPUT = ["-protocol_whitelist", "file", "-format_whitelist", FORMATS]
TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".ts": "video/mp2t",
}
CODECS = {
    "h264": "avc1.42E01E",
    "hevc": "hvc1.1.6.L93.B0",
    "av1": "av01.0.05M.08",
    "vp9": "vp9",
    "vp8": "vp8",
    "aac": "mp4a.40.2",
    "opus": "opus",
    "vorbis": "vorbis",
    "mp3": "mp3",
}


def signature(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_ino]


def probe(path):
    if not path.is_file() or path.suffix.lower() not in TYPES:
        abort(400, "Unsupported media file.")
    if not shutil.which("ffprobe"):
        abort(503, "Install ffprobe on the server for adaptive playback.")
    try:
        raw = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                *INPUT,
                "-show_entries",
                "format=bit_rate,duration:stream=codec_type,codec_name,width,height,level,profile,pix_fmt",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            timeout=12,
            check=True,
            **HIDDEN,
        )
        obj = json.loads(raw.stdout)
        video = next(s for s in obj["streams"] if s["codec_type"] == "video")
        audio = next(
            (s["codec_name"] for s in obj["streams"] if s["codec_type"] == "audio"),
            None,
        )
        duration = float(obj["format"]["duration"])
        if not 0 < duration <= 86400:
            raise ValueError
        return dict(
            video=video["codec_name"],
            audio=audio,
            width=int(video["width"]),
            height=int(video["height"]),
            kbps=max(1, int(path.stat().st_size * 8 / duration / 1000)),
            duration=duration,
            mime=TYPES[path.suffix.lower()],
            pixel=video.get("pix_fmt", ""),
            level=video.get("level", 0),
            profile=video.get("profile", ""),
        )
    except (
        OSError,
        subprocess.SubprocessError,
        StopIteration,
        KeyError,
        TypeError,
        ValueError,
    ):
        abort(422, "Could not read this video. Check the file and server media tools.")


def plan(source, client):
    if not isinstance(client, dict):
        abort(400)
    supported = client.get("codecs", [])
    if not isinstance(supported, list) or not isinstance(client.get("types"), list):
        abort(400)
    height = client.get("height", 1080)
    width = client.get("width", 1920)
    kbps = client.get("kbps", 8000)
    if not all(
        type(n) is int and low <= n <= high
        for n, low, high in [
            (height, 144, 8640),
            (width, 144, 15360),
            (kbps, 300, 1000000),
        ]
    ):
        abort(400, "Invalid playback limits.")
    reasons = []
    if (
        source["video"] not in supported
        or source["audio"]
        and source["audio"] not in supported
    ):
        reasons.append("unsupported codec")
    if source["video"] == "h264" and (
        source.get("pixel", "yuv420p") not in ("yuv420p", "yuvj420p")
        or source.get("level", 0) > 51
    ):
        reasons.append("video profile")
    if source["width"] > width or source["height"] > height:
        reasons.append("screen resolution")
    if source["kbps"] > kbps:
        reasons.append("network budget")
    if not reasons and source["mime"] in client.get("types", []):
        return dict(
            mode="direct",
            reason="This device supports the original file.",
            mime=source["mime"],
        )
    if (
        "h264" not in supported
        or source["audio"]
        and "aac" not in supported
        or "video/mp4" not in client.get("types", [])
    ):
        abort(422, "This device needs MP4/H.264 support for adapted playback.")
    if not reasons and source["video"] == "h264" and source["audio"] in ("aac", None):
        return dict(
            mode="remux",
            reason="Keep the original streams and change the container to MP4.",
            mime="video/mp4",
        )
    return dict(
        mode="transcode",
        reason="Adapt for " + ", ".join(reasons or ["container compatibility"]) + ".",
        mime="video/mp4",
        width=min(source["width"], width, 1920),
        height=min(source["height"], height, 1080),
        kbps=min(12000, int(kbps * 0.85) - 96),
    )


def key(rel, stamp, recipe):
    return hashlib.sha256(
        json.dumps([rel, stamp, recipe], sort_keys=True).encode()
    ).hexdigest()


def command(path, recipe, dest, threads=2):
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-y",
        *INPUT,
        "-threads",
        str(threads),
        "-filter_threads",
        str(threads),
        "-i",
        str(path),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
    ]
    if recipe["mode"] == "remux":
        args += ["-c", "copy"]
    else:
        rate = recipe["kbps"]
        args += [
            "-vf",
            f"scale={recipe['width']}:{recipe['height']}:force_original_aspect_ratio=decrease,scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-threads",
            str(threads),
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "22",
            "-maxrate",
            f"{rate}k",
            "-bufsize",
            f"{rate * 2}k",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            "-ac",
            "2",
        ]
    return args + ["-movflags", "+faststart", str(dest)]

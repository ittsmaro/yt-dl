#!/usr/bin/env python3
"""Download a YouTube video without exposing a signed media URL in logs."""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

quality = os.environ.get("QUALITY", "480")
if quality not in {"480", "360"}:
    raise SystemExit("Quality must be 480 or 360.")

output = Path("output/lesson-01.mp4")
output.parent.mkdir(parents=True, exist_ok=True)
output.unlink(missing_ok=True)

def sanitize(text, secret=""):
    if secret:
        text = text.replace(secret, "[direct URL redacted]")
    return re.sub(r"https?://[^\s]+", "[URL redacted]", text)

direct_url = os.environ.get("DIRECT_URL", "")
if direct_url:
    parsed = urlparse(direct_url)
    if parsed.scheme != "https" or not (parsed.hostname or "").endswith(".googlevideo.com"):
        raise SystemExit("DIRECT_URL must be an HTTPS googlevideo stream URL.")
    user_agent = os.environ.get("USER_AGENT", "")
    if not user_agent:
        raise SystemExit("USER_AGENT is missing for the direct stream download.")

    def curl_quote(value):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", "") + '"'

    config_text = "\n".join([
        f"url = {curl_quote(direct_url)}",
        "location",
        "fail",
        "silent",
        "show-error",
        'header = "Referer: https://www.youtube.com/"',
        f"user-agent = {curl_quote(user_agent)}",
        "max-time = 900",
        f"output = {curl_quote(str(output))}",
        'write-out = "%{http_code}"',
        "",
    ])
    fd, config_path = tempfile.mkstemp(prefix="curl-", suffix=".conf", dir=tempfile.gettempdir())
    os.chmod(config_path, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as config_file:
            config_file.write(config_text)
        result = subprocess.run(["curl", "--config", config_path], capture_output=True, text=True)
    finally:
        Path(config_path).unlink(missing_ok=True)

    if result.returncode:
        output.unlink(missing_ok=True)
        status = (result.stdout or "").strip()[-3:] or "unknown"
        detail = sanitize(result.stderr or result.stdout or "", direct_url)
        print(f"curl failed (exit {result.returncode}, HTTP {status}): {detail[:400]}")
        sys.exit(result.returncode)
else:
    video_url = os.environ.get("VIDEO_URL_INPUT", "")
    parsed = urlparse(video_url)
    if parsed.scheme != "https" or parsed.hostname not in {
        "youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"
    }:
        raise SystemExit("Provide an HTTPS YouTube URL or set the DIRECT_URL secret.")

    if quality == "480":
        format_selector = (
            "bv*[height=480][vcodec^=avc1]+ba[acodec^=mp4a]/"
            "b[height=480][vcodec^=avc1][acodec^=mp4a]/"
            "bv*[height=360][vcodec^=avc1]+ba[acodec^=mp4a]/"
            "b[height=360][vcodec^=avc1][acodec^=mp4a]"
        )
    else:
        format_selector = (
            "bv*[height=360][vcodec^=avc1]+ba[acodec^=mp4a]/"
            "b[height=360][vcodec^=avc1][acodec^=mp4a]"
        )
    command = [
        "yt-dlp", "--quiet", "--no-warnings", "--no-progress", "--js-runtimes", "node",
        "--format", format_selector, "--format-sort-force", "--format-sort", "+filesize",
        "--merge-output-format", "mp4", "--output", "output/lesson-01.%(ext)s", video_url,
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        detail = sanitize(result.stderr or result.stdout or "", video_url)
        print(f"yt-dlp failed (exit {result.returncode}): {detail[:400]}")
        sys.exit(result.returncode)

if not output.is_file() or output.stat().st_size == 0:
    raise SystemExit("Download completed without a non-empty MP4 file.")
probe = subprocess.run([
    "ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height",
    "-show_entries", "format=duration", "-of", "json", str(output)
], capture_output=True, text=True)
if probe.returncode:
    raise SystemExit("ffprobe could not read the downloaded file.")
metadata = json.loads(probe.stdout)
streams = metadata.get("streams", [])
video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
audio = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
if not video or video.get("codec_name") != "h264":
    raise SystemExit("Downloaded MP4 does not contain H.264 video.")
if not audio or audio.get("codec_name") != "aac":
    raise SystemExit("Downloaded MP4 does not contain AAC audio.")
height = int(video.get("height", 0))
if height < 360 or height > int(quality):
    raise SystemExit("Downloaded resolution is outside the requested range.")
duration = float(metadata.get("format", {}).get("duration", 0))
print(f"Verified MP4: {video.get('width')}x{height}, {duration:.3f}s, H.264 + AAC, {output.stat().st_size} bytes")

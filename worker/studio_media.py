"""Private, bounded media processing for stock compositions and Drive imports."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

import artifact_storage
from accounts import access_token
from captions import captions
from drive_download import download
from providers import ProviderError, stock_download


SUBTITLE_STYLES = {
    "classic": "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=3",
    "yellow": "PrimaryColour=&H0000DFFF,OutlineColour=&H00000000,Outline=4",
    "boxed": "PrimaryColour=&H00FFFFFF,BackColour=&H80000000,BorderStyle=3,Outline=4",
}
MEDIA_INPUT = ["-protocol_whitelist", "file,pipe", "-format_whitelist", "mov,matroska,webm,avi,mpegts,mpeg,wav"]
AUDIO_INPUT = ["-protocol_whitelist", "file,pipe", "-format_whitelist", "mov,wav,mp3,flac,ogg"]
VIDEO_FILTER = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30"
VIDEO_CODEC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
               "-pix_fmt", "yuv420p", "-threads", "2"]


def voice_catalog():
    destination = Path(os.environ.get("STUDIO_MODELS", "/models"))
    config = destination / "voices.json"
    voices = {}
    if shutil.which("espeak-ng"):
        for language, label in (("en", "English"), ("hi", "Hindi")):
            for variant, gender in (("m3", "male"), ("f3", "female")):
                voice_id = f"espeak-{language}-{variant}"
                voices[voice_id] = {"id": voice_id, "label": f"{label} · eSpeak {gender}",
                                    "language": language, "license": "eSpeak NG synthesized speech",
                                    "espeak": f"{language}+{variant}"}
    entries = json.loads(config.read_text()) if config.is_file() else []
    for entry in entries:
        model = entry["file"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+\.onnx", model):
            raise ValueError("Invalid voice model filename")
        filename = destination / model
        if filename.is_file() and filename.with_suffix(".onnx.json").is_file():
            voices[entry["id"]] = {**entry, "path": filename.resolve()}
    return voices


def music_catalog():
    root = Path(os.environ.get("STUDIO_MODELS", "/models")) / "music"
    config = root / "catalog.json"
    if not config.is_file():
        return {}
    tracks = {}
    for entry in json.loads(config.read_text()):
        filename = entry["file"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+\.(?:wav|mp3|m4a|ogg|flac)", filename):
            raise ValueError("Invalid soundtrack filename")
        path = root / filename
        if path.is_file() and entry.get("license") and entry.get("creator"):
            tracks[entry["id"]] = {**entry, "path": path.resolve()}
    return tracks


def synthesize(text, voice, speed, output):
    model = voice_catalog().get(voice)
    if model is None:
        raise ValueError("Selected voice model is unavailable")
    if "espeak" in model:
        command = ["espeak-ng", "--stdin", "-v", model["espeak"], "-s", str(round(175 * speed)),
                   "-w", str(output)]
    else:
        command = [os.environ.get("PIPER_BIN", "piper"), "--model", str(model["path"]),
                   "--length-scale", str(1 / speed), "--output_file", str(output)]
    subprocess.run(command, input=text, text=True, check=True, timeout=90,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def ffmpeg(*args, cwd=None):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-n", "-filter_threads", "2", *map(str, args)], check=True,
                   timeout=360, cwd=cwd, stderr=subprocess.DEVNULL)


def probe(path):
    result = subprocess.run(["ffprobe", "-v", "error", *MEDIA_INPUT, "-show_streams",
                             "-show_format", "-of", "json", str(path)], check=True,
                            timeout=15, capture_output=True)
    return json.loads(result.stdout)


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def subtitle_filter(style, language):
    font = "Noto Sans Devanagari" if language == "hi" else "DejaVu Sans"
    return (",subtitles=captions.srt:force_style='Alignment=2,MarginV=104,FontSize=18,"
            f"FontName={font},Bold=-1,{SUBTITLE_STYLES[style]}'")


def transcribe(audio, output, spec, *, narration=None):
    style = spec["subtitles"]
    if style == "off":
        return False
    model = os.environ.get("STUDIO_WHISPER_MODEL")
    if not model:
        raise ProviderError("Configure a local Whisper model or select subtitles off")
    return bool(captions(audio, output, model, word_timed=True, language=spec["language"],
                         local_only=True, narration=narration))


def compose(audio, clips, duration, result, filter_suffix, directory):
    duration_per_clip = duration / len(clips)
    segments = []
    for index, clip in enumerate(clips):
        target = directory / f"segment{index}.mp4"
        ffmpeg("-stream_loop", "-1", *MEDIA_INPUT, "-i", clip, "-map", "0:v:0",
               "-an", "-vf", VIDEO_FILTER + filter_suffix, "-t", f"{duration_per_clip:.4f}",
               *VIDEO_CODEC, target, cwd=directory)
        segments.append(f"file {target.name}")
    manifest = directory / "segments.txt"
    manifest.write_text("\n".join(segments) + "\n")
    ffmpeg("-f", "concat", "-safe", 1, "-i", manifest, *MEDIA_INPUT, "-i", audio,
           "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
           "-b:a", "128k", "-shortest", "-t", "60", "-movflags", "+faststart", result)


def render_job(db, draft, spec, data_dir):
    if shutil.disk_usage(data_dir).free < 650 * 1024 * 1024:
        raise ProviderError("Free at least 650 MiB before rendering a video")
    destination = data_dir / "media" / str(draft["id"])
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".render-", dir=destination) as temporary:
        tmp = Path(temporary)
        audio = tmp / "voice.wav"
        srt = tmp / "captions.srt"
        output = tmp / "video.mp4"
        sources = []
        if draft["source"] == "drive":
            connected, file_id = draft["source_key"].split(":", 1)
            token = access_token(db, "drive", connected)
            clip = download(file_id, tmp / "drive.mp4", access_token=token)
            identity = digest(clip)
            media = probe(clip)
            if not any(stream["codec_type"] == "video" for stream in media["streams"]):
                raise ProviderError("Drive clip has no supported video stream")
            has_audio = any(stream["codec_type"] == "audio" for stream in media["streams"])
            start, length = spec.get("trim_start", 0), spec.get("trim_length", 60)
            if start >= float(media["format"].get("duration", 0)):
                raise ProviderError("Trim starts after the end of the clip")
            clip_input = [*MEDIA_INPUT, "-ss", start, "-i", clip]
            suffix = ""
            if has_audio and spec["subtitles"] != "off":
                ffmpeg(*clip_input, "-t", length, "-map", "0:a:0",
                       "-ac", "1", "-ar", "16000", audio)
                if transcribe(audio, srt, spec):
                    suffix = subtitle_filter(spec["subtitles"], spec["language"])
            if not has_audio:
                clip_input.extend(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"])
            ffmpeg(*clip_input, "-t", length, "-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0",
                   "-vf", VIDEO_FILTER + suffix, *VIDEO_CODEC, "-c:a", "aac", "-shortest",
                   "-movflags", "+faststart", output, cwd=tmp)
        else:
            synthesize(spec["narration"], spec["voice"], spec["speed"], audio)
            duration = float(probe(audio)["format"]["duration"])
            if not 0.5 <= duration <= 60:
                raise ProviderError("Narration must run between 0.5 and 60 seconds")
            clips, seen = [], set()
            selected = spec.get("stock_ids", [None] * len(spec["shots"]))
            reserved = {clip_id for clip_id in selected if clip_id is not None}
            for index, (shot, clip_id) in enumerate(zip(spec["shots"], selected, strict=True)):
                clip = tmp / f"stock{index}.mp4"
                excluded = seen | reserved if clip_id is None else seen
                source = stock_download(shot, clip, excluded, db, selected=clip_id)
                seen.add(source["id"])
                sources.append(source)
                clips.append(clip)
            compose(audio, clips, duration, output, "", tmp)
            if transcribe(audio, srt, spec, narration=spec["narration"]):
                # Captions use the full narration timeline across every scene.
                captioned = tmp / "captioned.mp4"
                ffmpeg(*MEDIA_INPUT, "-i", output, "-vf",
                       subtitle_filter(spec["subtitles"], spec["language"])[1:],
                       *VIDEO_CODEC, "-c:a", "copy", "-movflags", "+faststart", captioned, cwd=tmp)
                output = captioned
        if spec.get("music"):
            track = music_catalog().get(spec["music"])
            if not track:
                raise ProviderError("The selected soundtrack is no longer available")
            mixed = tmp / "mixed.mp4"
            ffmpeg(*MEDIA_INPUT, "-i", output, "-stream_loop", "-1", *AUDIO_INPUT, "-i", track["path"],
                   "-filter_complex", "[1:a]volume=0.15[bed];[0:a][bed]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]",
                   "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
                   "-shortest", "-movflags", "+faststart", mixed)
            output = mixed
            spec["music_credit"] = {name: track[name] for name in ("label", "creator", "license")}
        if draft["source"] != "drive":
            identity = digest(output)
        if output.stat().st_size > 100 * 1024 * 1024:
            raise ProviderError("Rendered media exceeds the storage limit")
        spec["captions_available"] = srt.exists() and bool(srt.stat().st_size)
        artifact_storage.put(draft["id"], "video.mp4", output, "video/mp4")
        if spec["captions_available"]:
            artifact_storage.put(draft["id"], "captions.srt", srt, "application/x-subrip")
            shutil.move(srt, destination / "captions.srt")
        shutil.move(output, destination / "video.mp4")
    return identity, sources

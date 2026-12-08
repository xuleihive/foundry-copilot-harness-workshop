"""Render and verify a narrated public-speech explainer inside Harness."""

from __future__ import annotations

import argparse
from array import array
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import subprocess
import wave
from zipfile import ZIP_DEFLATED, ZipFile

from runtime import SKILL_ROOT, prepare_dependencies, sha256, verify_bundle, write_receipt

WIDTH, HEIGHT, FPS, RATE = 1280, 720, 25, 24000
SECTIONS = {
    "opening": ("近期官方演講解讀", ("AI 能力", "組織設計", "實際成果")),
    "ambition": ("HUMAN AMBITION", ("人的目標", "清楚任務", "Agent 邊界")),
    "intelligence": ("ORGANIZATIONAL INTELLIGENCE", ("企業知識", "證據與脈絡", "持續學習")),
    "trust": ("TRUST BY DESIGN", ("身分與權限", "獨立驗證", "可追溯紀錄")),
    "takeaway": ("本片整理", ("人的目標", "組織知識", "可信執行")),
    "sources": ("來源與製作說明", ("官方講稿", "原創解讀", "合成旁白")),
}


def wrap(text, font, width):
    lines, line = [], ""
    for token in re.findall(r"[A-Za-z0-9]+|[^A-Za-z0-9]", text):
        if line and font.getlength(line + token) > width:
            lines.append(line)
            line = ""
        line += token
    if line:
        lines.append(line)
    return lines


def srt_time(seconds):
    milliseconds = round(float(seconds) * 1000)
    hours, milliseconds = divmod(milliseconds, 3600000)
    minutes, milliseconds = divmod(milliseconds, 60000)
    seconds, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}"


def verify_assets(root, payload):
    manifest_path = root / "asset_manifest.json"
    if sha256(manifest_path) != payload["asset_manifest_sha256"]:
        raise ValueError("Input asset manifest checksum mismatch")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for relative, expected in manifest.items():
        path = (root / relative).resolve()
        if not path.is_relative_to(root.resolve()) or sha256(path) != expected:
            raise ValueError(f"Input asset checksum mismatch: {relative}")


def build_frame(segment, fonts, sources):
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (WIDTH, HEIGHT), "#091321")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((36, 36, 1244, 540), radius=26, fill="#122238")
    draw.rectangle((36, 36, 45, 540), fill="#55DED0")
    draw.text((70, 60), "SATYA × IGNITE 2026", font=fonts["label"], fill="#55DED0")
    draw.text((925, 62), "2026.11.17", font=fonts["label"], fill="#B2C4DB")
    eyebrow, labels = SECTIONS[segment["section"]]
    draw.text((70, 105), eyebrow, font=fonts["small"], fill="#ABC0DE")
    title_lines = wrap(segment["headline"], fonts["title"], 1110)
    if len(title_lines) > 2:
        raise ValueError("Headline exceeds the frame layout")
    for index, text in enumerate(title_lines):
        draw.text((70, 160 + index * 64), text, font=fonts["title"], fill="white")
    badge = {"source": "官方觀點", "analysis": "本片延伸", "disclosure": "製作揭露"}[segment["kind"]]
    draw.rounded_rectangle((1050, 117, 1206, 153), radius=10, fill="#263D59")
    draw.text((1067, 119), badge, font=fonts["small"], fill="#D9E7F7")
    if segment["section"] == "sources":
        rows = [
            "Microsoft 官方演講整理稿與官方報導",
            "blogs.microsoft.com  ·  news.microsoft.com",
            "實務例子為本片原創歸納，非講者原話或特定指示",
            "Azure Speech 合成旁白，非 Satya 原聲",
        ]
        for index, text in enumerate(rows):
            draw.text((80, 320 + index * 45), text, font=fonts["body"], fill="#C5D5E9")
    else:
        for index, text in enumerate(labels):
            x = 70 + index * 420
            draw.rounded_rectangle((x, 345, x + 300, 455), radius=18, fill="#1C344D", outline="#385A7B", width=2)
            width = fonts["body"].getlength(text)
            draw.text((x + (300 - width) / 2, 377), text, font=fonts["body"], fill="#E8F7FF")
            if index < 2:
                draw.line((x + 320, 400, x + 390, 400), fill="#55DED0", width=4)
                draw.polygon(((x + 390, 400), (x + 377, 391), (x + 377, 409)), fill="#55DED0")
        draw.text((80, 485), "三個方向一起設計，將 AI 能力轉為可靠流程", font=fonts["small"], fill="#9AB0CA")
    caption_lines = wrap(segment["text"], fonts["caption"], 1130)
    if len(caption_lines) > 3:
        raise ValueError("Narration segment is too long for readable subtitles")
    draw.rounded_rectangle((36, 560, 1244, 683), radius=16, fill="#030912")
    y = 566 + (112 - len(caption_lines) * 36) // 2
    for line in caption_lines:
        x = (WIDTH - fonts["caption"].getlength(line)) / 2
        draw.text((x, y), line, font=fonts["caption"], fill="white")
        y += 36
    draw.text((44, 688), "原創中文解讀  ·  AI 合成旁白  ·  非本人原聲", font=fonts["footer"], fill="#A4B5CB")
    return image, caption_lines


def render(payload, assets, output, receipt):
    verify_bundle()
    verify_assets(assets, payload)
    sources_path = SKILL_ROOT / "assets/sources.json"
    if sha256(sources_path) != payload["sources_sha256"]:
        raise ValueError("Sources checksum mismatch")
    sources = json.loads(sources_path.read_text(encoding="utf-8"))
    known_claims = {claim["id"] for claim in sources["claims"]}
    if payload["event_date"] != sources["event_date"] or payload.get("impersonation") is not False:
        raise ValueError("Event date or non-impersonation disclosure is invalid")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{8,128}", payload.get("run_nonce", "")):
        raise ValueError("Invalid run nonce")
    segments = payload["segments"]
    if not 4 <= len(segments) <= 16:
        raise ValueError("Expected 4–16 narration segments")
    ids = set()
    for segment in segments:
        if not re.fullmatch(r"[a-z0-9_]{1,40}", segment["id"]) or segment["id"] in ids:
            raise ValueError("Invalid or duplicate narration segment ID")
        ids.add(segment["id"])
        if segment["section"] not in SECTIONS or segment["kind"] not in {"source", "analysis", "disclosure"}:
            raise ValueError("Unknown segment section or evidence kind")
        if not segment["claim_ids"] or not set(segment["claim_ids"]).issubset(known_claims):
            raise ValueError("Unknown source claim")
    prepare_dependencies()
    import imageio_ffmpeg
    from PIL import Image, ImageDraw, ImageFont

    font = assets / "fonts/NotoSansCJKtc-Regular.otf"
    fonts = {key: ImageFont.truetype(str(font), size) for key, size in
             {"title": 50, "body": 30, "caption": 30, "label": 25, "small": 23, "footer": 17}.items()}
    output.parent.mkdir(parents=True, exist_ok=True)
    audio_path, subtitle_path = output.with_suffix(".wav"), output.with_suffix(".srt")
    counts, blocks, cursor = [], [], 0
    with wave.open(str(audio_path), "wb") as target:
        target.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        for index, segment in enumerate(segments, 1):
            with wave.open(str(assets / f"audio/{segment['id']}.wav"), "rb") as source:
                if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, RATE):
                    raise ValueError("Expected Azure Speech 24-kHz mono PCM WAV")
                samples = source.getnframes()
                audio = source.readframes(samples)
            frames = math.ceil(samples / (RATE // FPS)) + 8
            counts.append(frames)
            target.writeframes(audio + b"\x00\x00" * (frames * (RATE // FPS) - samples))
            _, caption_lines = build_frame(segment, fonts, sources)
            end = cursor + frames
            blocks.append(f"{index}\n{srt_time(Fraction(cursor, FPS))} --> {srt_time(Fraction(end, FPS))}\n"
                          + "\n".join(caption_lines) + "\n")
            cursor = end
    total_frames = sum(counts)
    duration = Fraction(total_frames, FPS)
    if not 30 <= duration <= 180:
        raise ValueError("Explainer duration must be between 30 and 180 seconds")
    subtitle_path.write_text("\n".join(blocks), encoding="utf-8")
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "pipe:0",
            "-i", str(audio_path), "-i", str(subtitle_path),
            "-map", "0:v:0", "-map", "1:a:0", "-map", "2:s:0",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", "-threads", "2",
            "-c:a", "aac", "-b:a", "128k", "-c:s", "mov_text", "-movflags", "+faststart", "-shortest", str(output)]
    process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if process.stdin is None or process.stderr is None:
        raise RuntimeError("Cloud FFmpeg pipes were not created")
    broken = False
    written = 0
    try:
        for segment, frames in zip(segments, counts):
            base, _ = build_frame(segment, fonts, sources)
            if written == 0:
                base.save(output.parent / "cover.png")
            for frame_index in range(frames):
                frame = base.copy()
                draw = ImageDraw.Draw(frame)
                draw.rectangle((0, HEIGHT - 6, int(WIDTH * (written + 1) / total_frames), HEIGHT), fill="#55DED0")
                if frame_index < 6:
                    frame = Image.blend(Image.new("RGB", frame.size, "#091321"), frame, (frame_index + 1) / 6)
                process.stdin.write(frame.tobytes())
                written += 1
            print(json.dumps({"rendered_frames": written, "total_frames": total_frames}), flush=True)
    except BrokenPipeError:
        broken = True
    finally:
        try:
            process.stdin.close()
        except BrokenPipeError:
            broken = True
    error = process.stderr.read().decode("utf-8", errors="replace")
    status = process.wait()
    if status or broken:
        raise RuntimeError(f"Cloud FFmpeg rendering failed ({status}): {error}")
    decoded = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(output), "-map", "0:v:0", "-f", "framemd5", "-"],
        check=True, capture_output=True, text=True,
    ).stdout
    actual_frames = [line for line in decoded.splitlines() if line and not line.startswith("#")]
    tb = re.search(r"^#tb 0:\s*(\d+)/(\d+)", decoded, re.MULTILINE)
    if not tb:
        raise ValueError("Decoded video timebase missing")
    decoded_duration = sum(int(line.split(",")[3]) for line in actual_frames) * Fraction(int(tb[1]), int(tb[2]))
    if len(actual_frames) != total_frames or decoded_duration != duration:
        raise ValueError("Video frame count or duration does not match narration")
    if not re.search(r"#dimensions 0:\s*1280x720", decoded):
        raise ValueError("Video resolution mismatch")
    pcm = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(output), "-map", "0:a:0", "-f", "s16le",
         "-acodec", "pcm_s16le", "-ac", "1", "-ar", str(RATE), "-"],
        check=True, capture_output=True,
    ).stdout
    values = array("h")
    values.frombytes(pcm)
    audio_duration = len(values) / RATE
    rms = math.sqrt(sum(value * value for value in values) / len(values)) if values else 0
    if abs(audio_duration - float(duration)) > 0.15 or rms < 50:
        raise ValueError("Narration audio is missing, silent, or not aligned")
    subtitles = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(output), "-map", "0:s:0", "-f", "srt", "-"],
        check=True, capture_output=True, text=True,
    ).stdout
    if [block.strip() for block in subtitles.strip().split("\n\n")] != [block.strip() for block in blocks]:
        raise ValueError("Embedded subtitles differ from narration")
    source_copy = output.parent / "sources.json"
    source_copy.write_bytes(sources_path.read_bytes())
    write_receipt(
        receipt, job="keynote", run_nonce=payload["run_nonce"], script=Path(__file__), artifact=output,
        details={"duration": float(duration), "frame_count": total_frames, "fps": FPS,
                 "resolution": [WIDTH, HEIGHT], "audio_duration": audio_duration, "audio_rms": round(rms, 2),
                 "audio_verified": True, "subtitles_verified": True, "voice": payload["voice"],
                 "voice_provider": "Azure Speech", "impersonation": False, "event_date": payload["event_date"],
                 "sources_sha256": sha256(sources_path), "asset_manifest_sha256": payload["asset_manifest_sha256"]},
    )
    archive_path = output.with_suffix(".zip")
    with ZipFile(archive_path, "w", compression=ZIP_DEFLATED) as archive:
        for path in (output, subtitle_path, source_copy, output.parent / "cover.png"):
            archive.write(path, arcname=path.name)
    print(json.dumps({"transport_archive": str(archive_path)}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    payload = json.loads(args.input.read_text(encoding="utf-8"))
    render(payload, args.assets.resolve(), args.output, args.receipt)


if __name__ == "__main__":
    main()

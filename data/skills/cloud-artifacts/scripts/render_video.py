"""Render approved synthetic frames and verify the MP4 inside Harness."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from runtime import SKILL_ROOT, prepare_dependencies, verify_bundle, write_receipt

sys.path.insert(0, str(SKILL_ROOT / "lib"))
import workshop_cases


def command(args: list[str]) -> str:
    result = subprocess.run(args, check=True, capture_output=True, text=True)
    return result.stdout


def storyboard_hash(storyboard: dict) -> str:
    return hashlib.sha256(json.dumps(storyboard, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def validate_request(payload: dict) -> tuple[list[dict], dict]:
    verify_bundle()
    policy = json.loads((SKILL_ROOT / "assets/video_policy.json").read_text(encoding="utf-8"))
    scenes = workshop_cases.validate_storyboard(payload["storyboard"], policy=policy)
    nonce = payload.get("run_nonce")
    if not isinstance(nonce, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", nonce):
        raise ValueError("Missing or invalid run_nonce")
    return scenes, policy


def render(payload: dict, output: Path, receipt: Path) -> dict:
    scenes, policy = validate_request(payload)
    approval = payload.get("approval", {})
    if approval.get("approved") is not True:
        raise PermissionError("Human approval is required; rendering was not submitted")
    if approval.get("storyboard_sha256") != storyboard_hash(payload["storyboard"]):
        raise PermissionError("Approved storyboard checksum does not match")
    prepare_dependencies()
    import imageio_ffmpeg
    from PIL import Image, ImageDraw, ImageFont

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    output.parent.mkdir(parents=True, exist_ok=True)
    captions = output.with_suffix(".srt")
    args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    blocks, cursor = [], 0.0
    for index, scene in enumerate(scenes):
        image = Image.new("RGB", (640, 360), workshop_cases.ASSETS[scene["asset"]].replace("0x", "#"))
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default(size=22)
        bounds = draw.textbbox((0, 0), scene["caption"], font=font)
        x = (640 - bounds[2] + bounds[0]) // 2
        draw.rectangle((x - 8, 278, 640 - x + 8, 324), fill="black")
        draw.text((x, 286), scene["caption"], font=font, fill="white")
        frame_path = output.parent / f"scene-{index + 1}.png"
        image.save(frame_path)
        args += ["-loop", "1", "-framerate", "25", "-t", str(scene["duration"]), "-i", str(frame_path)]
        end = cursor + scene["duration"]
        blocks.append(
            f'{index + 1}\n{workshop_cases._srt_time(cursor)} --> {workshop_cases._srt_time(end)}\n'
            f'{scene["caption"]}\n'
        )
        cursor = end
    captions.write_text("\n".join(blocks), encoding="utf-8")
    args += ["-i", str(captions), "-filter_complex",
             "".join(f"[{i}:v]" for i in range(len(scenes))) + f"concat=n={len(scenes)}:v=1:a=0[v]",
             "-map", "[v]", "-map", f"{len(scenes)}:s:0", "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-threads", "1", "-c:s", "mov_text", "-movflags", "+faststart", str(output)]
    command(args)
    frame_log = command([ffmpeg, "-v", "error", "-i", str(output), "-map", "0:v:0", "-f", "framemd5", "-"])
    frames = [line for line in frame_log.splitlines() if line and not line.startswith("#")]
    timebase_match = re.search(r"^#tb 0:\s*(\d+)/(\d+)", frame_log, re.MULTILINE)
    if not timebase_match:
        raise ValueError("Decoded video did not report a timebase")
    timebase = Fraction(int(timebase_match[1]), int(timebase_match[2]))
    decoded_duration = sum(int(line.split(",")[3]) for line in frames) * timebase
    if len(frames) != round(policy["expected_duration"] * 25) or float(decoded_duration) != cursor:
        raise ValueError("Decoded frames or duration do not match the approved storyboard")
    subtitles = command([ffmpeg, "-v", "error", "-i", str(output), "-map", "0:s:0", "-f", "srt", "-"])
    if [block.strip() for block in subtitles.strip().split("\n\n")] != [block.strip() for block in blocks]:
        raise ValueError("MP4 subtitles differ from the approved storyboard")
    result = write_receipt(
        receipt, job="video", run_nonce=payload["run_nonce"], script=Path(__file__), artifact=output,
        details={"storyboard_sha256": storyboard_hash(payload["storyboard"]), "fps": 25,
                 "frame_count": len(frames), "duration": float(decoded_duration),
                 "subtitles_verified": True},
    )
    archive_path = output.with_suffix(".zip")
    with ZipFile(archive_path, "w", compression=ZIP_DEFLATED) as archive:
        archive.write(output, arcname=output.name)
        archive.write(captions, arcname=captions.name)
    print(json.dumps({"transport_archive": str(archive_path)}, ensure_ascii=False))
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    payload = json.loads(args.input.read_text(encoding="utf-8"))
    try:
        scenes, policy = validate_request(payload)
        if args.validate_only:
            print(json.dumps({"validated": True, "run_nonce": payload["run_nonce"],
                              "frames": round(sum(scene["duration"] for scene in scenes) * 25)}))
        else:
            if args.output is None or args.receipt is None:
                parser.error("--output and --receipt are required for rendering")
            render(payload, args.output, args.receipt)
    except (ValueError, KeyError, TypeError, PermissionError) as exc:
        print(json.dumps({"validation_failed": True, "reason": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()

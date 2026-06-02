#!/usr/bin/env python3
import argparse
import json
import math
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont


DIRECTION_ANCHORS = [
    (0.0, [0.0, 0.0]),
    (0.7, [0.0, 0.0]),
    (2.0, [-1.0, 0.0]),
    (4.0, [1.0, 0.0]),
    (5.0, [0.707, 0.707]),
    (6.5, [0.0, 0.0]),
    (7.5, [0.0, -1.0]),
    (8.5, [-0.707, 0.707]),
    (9.3, [0.0, 1.0]),
    (10.5, [0.0, 0.0]),
    (11.5, [-0.707, -0.707]),
    (12.0, [0.0, -1.0]),
    (12.6, [0.707, -0.707]),
    (13.8, [0.0, 0.0]),
]

CANVAS_SIZE = (512, 684)
SOURCE_SIZE = (834, 1112)
HEAD_CENTER_SOURCE = (417, 335)
DEFAULT_FRAME_COUNT = 337
DEFAULT_MODE = "full-frame"
DEFAULT_FORMAT = "webp"


def run(cmd):
    subprocess.run(cmd, check=True)


def output_text(cmd):
    return subprocess.check_output(cmd, text=True).strip()


def video_duration(video_path):
    raw = output_text(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ]
    )
    return float(raw)


def extract_frame(video_path, time_seconds, output_path):
    run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{time_seconds:.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            str(output_path),
        ]
    )
    if not output_path.exists() and time_seconds > 0.05:
        extract_frame(video_path, time_seconds - 0.05, output_path)


def clean_directory(path, pattern):
    for file_path in path.glob(pattern):
        file_path.unlink()


def normalize(vector):
    x, y = vector
    length = math.hypot(x, y)
    if length < 0.001:
        return [0.0, 0.0], 0.0
    return [x / length, y / length], min(length, 1.0)


def interpolated_direction(time_seconds):
    anchors = DIRECTION_ANCHORS
    if time_seconds <= anchors[0][0]:
        direction, strength = normalize(anchors[0][1])
        return direction, strength

    for (start_t, start_dir), (end_t, end_dir) in zip(anchors, anchors[1:]):
        if start_t <= time_seconds <= end_t:
            span = max(end_t - start_t, 0.001)
            progress = (time_seconds - start_t) / span
            x = start_dir[0] + (end_dir[0] - start_dir[0]) * progress
            y = start_dir[1] + (end_dir[1] - start_dir[1]) * progress
            return normalize([x, y])

    direction, strength = normalize(anchors[-1][1])
    return direction, strength


def angle_degrees(direction):
    x, y = direction
    if abs(x) < 0.001 and abs(y) < 0.001:
        return None
    return round(math.degrees(math.atan2(y, x)), 2)


def is_background_pixel(r, g, b):
    mx = max(r, g, b)
    mn = min(r, g, b)
    chroma = mx - mn
    # Pale wall/background.
    if r > 145 and g > 135 and b > 115 and chroma < 58:
        return True
    # Wood floor. Keep this conservative so tabby fur is not eaten.
    if r > 125 and g > 95 and b > 65 and chroma < 72:
        return True
    return False


def background_mask_from_edges(rgb):
    w, h = rgb.size
    px = rgb.load()
    bg = Image.new("L", (w, h), 0)
    bg_px = bg.load()
    stack = []

    for x in range(w):
        stack.append((x, 0))
        stack.append((x, h - 1))
    for y in range(h):
        stack.append((0, y))
        stack.append((w - 1, y))

    while stack:
        x, y = stack.pop()
        if x < 0 or y < 0 or x >= w or y >= h or bg_px[x, y]:
            continue
        if not is_background_pixel(*px[x, y]):
            continue
        bg_px[x, y] = 255
        stack.append((x + 1, y))
        stack.append((x - 1, y))
        stack.append((x, y + 1))
        stack.append((x, y - 1))

    return bg


def soften_alpha(alpha):
    alpha = alpha.filter(ImageFilter.MaxFilter(5))
    alpha = alpha.filter(ImageFilter.MinFilter(3))
    alpha = alpha.filter(ImageFilter.GaussianBlur(1.0))
    return alpha


def broad_pet_region():
    region = Image.new("L", CANVAS_SIZE, 0)
    draw = ImageDraw.Draw(region)
    draw.ellipse((104, 26, 420, 344), fill=255)
    draw.ellipse((92, 184, 420, 690), fill=255)
    draw.polygon([(120, 112), (174, 4), (226, 132)], fill=255)
    draw.polygon([(292, 132), (354, 4), (404, 118)], fill=255)
    return region.filter(ImageFilter.GaussianBlur(2))


def make_transparent_pose(frame_path, pose_path):
    src = Image.open(frame_path).convert("RGB")
    src = src.resize(CANVAS_SIZE, Image.Resampling.LANCZOS)
    bg = background_mask_from_edges(src)
    raw_alpha = ImageChops.invert(bg)
    # Fill light muzzle/chest holes that are visually part of the cat but look wall-colored.
    closed_alpha = raw_alpha.filter(ImageFilter.MaxFilter(81)).filter(ImageFilter.MinFilter(81))
    alpha = ImageChops.lighter(raw_alpha, closed_alpha)
    alpha = ImageChops.multiply(alpha, broad_pet_region())
    alpha = soften_alpha(alpha)

    rgba = src.convert("RGBA")
    rgba.putalpha(alpha)
    rgba.save(pose_path)


def make_full_frame_pose(frame_path, pose_path, image_format):
    src = Image.open(frame_path).convert("RGB")
    save_kwargs = {}
    if image_format == "webp":
        save_kwargs = {"quality": 86, "method": 6}
    src.save(pose_path, **save_kwargs)


def make_contact_sheet(poses, pose_dir, output_path, transparent=False):
    thumb_w, thumb_h = 128, 171
    margin = 12
    label_h = 30
    cols = 8
    rows = math.ceil(len(poses) / cols)
    sheet = Image.new(
        "RGB",
        (
            cols * thumb_w + (cols + 1) * margin,
            rows * (thumb_h + label_h) + (rows + 1) * margin,
        ),
        "white",
    )
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 14)
    except OSError:
        font = ImageFont.load_default()

    checker = Image.new("RGBA", (thumb_w, thumb_h), "white")
    cdraw = ImageDraw.Draw(checker)
    for y in range(0, thumb_h, 16):
        for x in range(0, thumb_w, 16):
            if (x // 16 + y // 16) % 2 == 0:
                cdraw.rectangle((x, y, x + 15, y + 15), fill=(232, 232, 232))

    for idx, pose_meta in enumerate(poses):
        name = pose_meta["id"]
        col = idx % cols
        row = idx // cols
        x = margin + col * (thumb_w + margin)
        y = margin + row * (thumb_h + label_h + margin)
        pose = Image.open(pose_dir / pose_meta["file"].split("/", 1)[1]).convert("RGBA")
        pose.thumbnail((thumb_w, thumb_h), Image.Resampling.LANCZOS)
        tile = checker.copy() if transparent else Image.new("RGBA", (thumb_w, thumb_h), "white")
        tile.alpha_composite(pose, ((thumb_w - pose.width) // 2, (thumb_h - pose.height) // 2))
        sheet.paste(tile.convert("RGB"), (x, y))
        label = f"{idx:02d} {pose_meta['sourceTimeSeconds']:.1f}s"
        draw.text((x, y + thumb_h + 4), label, fill=(20, 20, 20), font=font)

    sheet.save(output_path)


def build_pose_metadata(frame_count, duration, extension):
    poses = []
    for idx in range(frame_count):
        time_seconds = duration * idx / max(frame_count - 1, 1)
        time_seconds = min(time_seconds, max(duration - 0.001, 0))
        direction, strength = interpolated_direction(time_seconds)
        pose_id = f"pose_{idx:03d}"
        poses.append(
            {
                "id": pose_id,
                "file": f"poses/{pose_id}.{extension}",
                "trackIndex": idx,
                "direction": {"x": round(direction[0], 4), "y": round(direction[1], 4)},
                "angleDeg": angle_degrees(direction),
                "strength": round(strength, 4),
                "sourceTimeSeconds": round(time_seconds, 3),
                "isCenter": strength < 0.18,
            }
        )
    return poses


def write_config(asset_dir, video_path, poses, duration, mode, image_format):
    output_size = SOURCE_SIZE if mode == "full-frame" else CANVAS_SIZE
    sx = output_size[0] / SOURCE_SIZE[0]
    sy = output_size[1] / SOURCE_SIZE[1]
    center_pose = min(poses, key=lambda pose: pose["sourceTimeSeconds"])
    config = {
        "assetMode": mode,
        "imageFormat": image_format,
        "canvasSize": {"width": output_size[0], "height": output_size[1]},
        "headCenter": {
            "x": round(HEAD_CENTER_SOURCE[0] * sx, 1),
            "y": round(HEAD_CENTER_SOURCE[1] * sy, 1),
        },
        "defaultPose": center_pose["id"],
        "frameCount": len(poses),
        "videoDurationSeconds": round(duration, 3),
        "maxInfluenceDistance": 760,
        "smoothing": 0.14,
        "timeSmoothing": 0.11,
        "transitionDurationMs": 130,
        "directionTrack": [
            {
                "time": time_seconds,
                "direction": {
                    "x": direction[0],
                    "y": direction[1],
                },
            }
            for time_seconds, direction in DIRECTION_ANCHORS
        ],
        "poses": poses,
        "sourceVideo": str(video_path),
    }
    (asset_dir / "cat_pose_config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(description="Prepare CatWand pose assets from a generated cat video.")
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--asset-dir", default=Path("Assets/Cat"), type=Path)
    parser.add_argument("--frame-count", default=DEFAULT_FRAME_COUNT, type=int)
    parser.add_argument("--mode", choices=["full-frame", "transparent"], default=DEFAULT_MODE)
    parser.add_argument("--format", choices=["webp", "png"], default=DEFAULT_FORMAT)
    parser.add_argument("--force", action="store_true", help="Regenerate all extracted frames and pose assets.")
    args = parser.parse_args()

    video_path = args.video.expanduser().resolve()
    if not video_path.exists():
        raise FileNotFoundError(video_path)

    asset_dir = args.asset_dir.resolve()
    frames_dir = asset_dir / "frames"
    pose_dir = asset_dir / "poses"
    qa_dir = asset_dir / "qa"
    for path in (frames_dir, pose_dir, qa_dir):
        path.mkdir(parents=True, exist_ok=True)

    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise RuntimeError("ffmpeg and ffprobe are required but one was not found on PATH")

    duration = video_duration(video_path)
    extension = "png" if args.mode == "transparent" else args.format
    poses = build_pose_metadata(args.frame_count, duration, extension)
    if args.force:
        clean_directory(frames_dir, "*.png")
        clean_directory(pose_dir, "pose_*.*")
    expected_pose_names = {Path(pose["file"]).name for pose in poses}
    expected_frame_names = {f"{pose['id']}.png" for pose in poses}
    for pose_file in pose_dir.glob("*.png"):
        if pose_file.name not in expected_pose_names:
            pose_file.unlink()
    for frame_file in frames_dir.glob("*.png"):
        if frame_file.name not in expected_frame_names:
            frame_file.unlink()

    for pose in poses:
        frame_path = frames_dir / f"{pose['id']}.png"
        pose_path = pose_dir / Path(pose["file"]).name
        if pose_path.exists():
            continue
        time_seconds = pose["sourceTimeSeconds"]
        extract_frame(video_path, time_seconds, frame_path)
        if args.mode == "transparent":
            make_transparent_pose(frame_path, pose_path)
        else:
            make_full_frame_pose(frame_path, pose_path, extension)

    make_contact_sheet(poses, pose_dir, qa_dir / "pose-contact-sheet.png", transparent=args.mode == "transparent")
    write_config(asset_dir, video_path, poses, duration, args.mode, extension)
    print(f"Wrote poses to {pose_dir}")
    print(f"Wrote config to {asset_dir / 'cat_pose_config.json'}")
    print(f"Wrote QA contact sheet to {qa_dir / 'pose-contact-sheet.png'}")


if __name__ == "__main__":
    main()

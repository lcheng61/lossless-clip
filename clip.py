#!/usr/bin/env python3
"""
clip.py — lossless video export from a cuts.json cut list.

Usage:
    python3 clip.py input.mp4 cuts.json [--out output.mp4] [--keep-segments] [--smart-cut]

Reads cuts.json produced by the browser UI, snaps each start to the nearest
prior keyframe, cuts losslessly with ffmpeg -c copy, then concatenates segments.
Writes output.mp4 and output.edl (CMX3600 EDL for Resolve/Premiere).
"""

from fractions import Fraction
import math
import argparse
import json
import os
import subprocess
import sys
import tempfile
import shutil
from pathlib import Path


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def run(cmd, check=True, capture=False):
    """Run a shell command, optionally capturing output."""
    kwargs = {"check": check}
    if capture:
        kwargs["stdout"] = subprocess.PIPE
        kwargs["stderr"] = subprocess.PIPE
    result = subprocess.run(cmd, **kwargs)
    return result


def require_tool(name):
    if shutil.which(name) is None:
        print(f"ERROR: '{name}' not found in PATH. Please install it.", file=sys.stderr)
        sys.exit(1)


def parse_args():
    p = argparse.ArgumentParser(
        description="Losslessly cut a video using a cuts.json from the browser UI."
    )
    p.add_argument("input", help="Input video file (e.g. input.mp4)")
    p.add_argument("cuts", help="cuts.json file from the browser UI")
    p.add_argument("--out", default=None, help="Output file (default: input_cut.mp4)")
    p.add_argument(
        "--keep-segments",
        action="store_true",
        help="Keep the intermediate per-segment files next to the output",
    )
    p.add_argument("--smart-cut", action="store_true", help="Encode partial GOPs and copy whole GOPs")
    return p.parse_args()


# ---------------------------------------------------------------------------
# Keyframe discovery
# ---------------------------------------------------------------------------

def probe_video(input_path):
    """Read packet timestamps relative to the same origin as input -ss."""
    result = run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "format=start_time:stream=avg_frame_rate,r_frame_rate:packet=pts_time,flags",
        "-of", "json", str(input_path),
    ], capture=True)
    data = json.loads(result.stdout)
    origin = float(data.get("format", {}).get("start_time", 0))
    times = sorted(round(float(p["pts_time"]) - origin, 6)
                   for p in data.get("packets", [])
                   if "K" in p.get("flags", "") and "pts_time" in p)
    if not times:
        sys.exit("ERROR: No timestamped video keyframes found.")
    stream = data["streams"][0]
    for field in ("avg_frame_rate", "r_frame_rate"):
        try:
            rate = Fraction(stream.get(field, "0"))
        except (ValueError, ZeroDivisionError):
            continue
        if rate > 0:
            return times, rate
    sys.exit("ERROR: Cannot determine video frame rate.")


def snap_to_keyframe(t, keyframes):
    """Return the latest keyframe at or before time t."""
    if not keyframes:
        return t
    best = keyframes[0]
    for kf in keyframes:
        if kf <= t:
            best = kf
        else:
            break
    return best


# ---------------------------------------------------------------------------
# Range utilities
# ---------------------------------------------------------------------------

def merge_overlapping(ranges):
    """Merge overlapping or adjacent [start, end] pairs."""
    if not ranges:
        return []
    ranges = sorted(ranges, key=lambda r: r[0])
    merged = [list(ranges[0])]
    for start, end in ranges[1:]:
        if start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


# ---------------------------------------------------------------------------
# EDL export (CMX3600)
# ---------------------------------------------------------------------------

def frame_timecode(total_frames, fps):
    """Format a frame index at the nominal non-drop timecode rate."""
    ff = total_frames % fps
    total_secs = total_frames // fps
    ss = total_secs % 60
    mm = (total_secs // 60) % 60
    hh = total_secs // 3600
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def write_edl(output_path, segments, fps=25):
    """Write a CMX3600 EDL file for the cut list."""
    edl_path = Path(output_path).with_suffix(".edl")
    lines = ["TITLE: lossless-clip export", "FCM: NON-DROP FRAME", ""]
    nominal = max(1, round(fps))
    record_frame = 0
    for i, (start, end) in enumerate(segments, 1):
        first, last = round(start * fps), round(end * fps)
        src_in = frame_timecode(first, nominal)
        src_out = frame_timecode(last, nominal)
        rec_in = frame_timecode(record_frame, nominal)
        record_frame += last - first
        rec_out = frame_timecode(record_frame, nominal)
        lines.append(f"{i:03d}  AX       V     C        {src_in} {src_out} {rec_in} {rec_out}")
    lines.append("")
    edl_path.write_text("\n".join(lines))
    return edl_path


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def smart_export(source, output, ranges):
    """Cut on the nearest frame grid, copying complete independent GOPs."""
    def fail(message):
        sys.exit("Smart Cut: " + message)

    def ffmpeg(*args):
        run(["ffmpeg", "-v", "error", "-y", *map(str, args)])

    if output.suffix.lower() != ".mp4":
        fail("use --out output.mp4")
    info = json.loads(run(["ffprobe", "-v", "error", "-show_streams",
                           "-of", "json", str(source)], capture=True).stdout)
    videos = [s for s in info["streams"] if s["codec_type"] == "video"]
    audio = [s for s in info["streams"] if s["codec_type"] == "audio"]
    if len(videos) != 1 or len(audio) > 1:
        fail("requires one video track and at most one audio track")
    video = videos[0]
    codec = video["codec_name"]
    if codec not in ("h264", "hevc") or video["pix_fmt"] not in ("yuv420p", "yuv420p10le"):
        fail("requires H.264 or HEVC with 4:2:0 pixels")
    if any(s.get("rotation") for s in video.get("side_data_list", [])):
        fail("rotated sources are not supported")
    if any(abs(float(s.get("start_time", 0))) > .001 for s in videos + audio):
        fail("requires tracks starting at zero")
    try:
        rate = Fraction(video["avg_frame_rate"])
    except (KeyError, ValueError, ZeroDivisionError):
        fail("unknown frame rate")
    fps = float(rate)
    if fps <= 0:
        fail("unknown frame rate")

    # Validate presentation timing and reject open GOP boundaries where
    # pictures following the key packet present before the keyframe.
    packets = json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "packet=pts_time,flags", "-of", "json", str(source)],
        capture=True).stdout)["packets"]
    if any("pts_time" not in p for p in packets):
        fail("missing video timestamps")
    pts = [float(p["pts_time"]) * fps for p in packets]
    if any(abs(t - i) > .05 for i, t in enumerate(sorted(pts))):
        fail("variable frame rate or nonzero video origin")
    keys = [i for i, p in enumerate(packets) if "K" in p["flags"]]
    if not keys or keys[0] != 0 or any(round(pts[i]) != i for i in keys):
        fail("requires closed GOPs with independent keyframes")
    keys.append(len(pts))
    frames = merge_overlapping([[round(a*fps), round(b*fps)] for a, b in ranges])
    if any(a >= b or b > len(pts) for a, b in frames):
        fail("empty or out-of-bounds selection after frame rounding")
    expected = sum(b-a for a, b in frames)
    copied = 0
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".smart-") as tmp:
        folder = Path(tmp)
        manifest = []
        for a, b in frames:
            inside = [k for k in keys if a <= k <= b]
            bounds = sorted({a, b, *inside[:1], *inside[-1:]})
            for start, end in zip(bounds, bounds[1:]):
                count = end - start
                piece = folder / f"piece{len(manifest)}.ts"
                if start in inside and end in inside:
                    copied += count
                    options = ["-c:v", "copy"]
                else:
                    options = ["-c:v", "libx264" if codec == "h264" else "libx265",
                               "-crf", "16", "-pix_fmt", video["pix_fmt"]]
                    if codec == "hevc":
                        options += ["-x265-params", "open-gop=0:log-level=error"]
                    for field, opt in (("color_space", "-colorspace"),
                                       ("color_transfer", "-color_trc"),
                                       ("color_primaries", "-color_primaries"),
                                       ("color_range", "-color_range")):
                        if video.get(field):
                            options += [opt, video[field]]
                # Transport streams carry parameter sets at each join.
                ffmpeg("-ss", f"{start/fps:.9f}", "-i", source, "-map", "0:v:0",
                       "-frames:v", count, *options, "-muxdelay", 0, piece)
                manifest.append(f"file '{piece.name}'\nduration {count/fps:.9f}\n")
        listing = folder / "concat.txt"
        listing.write_text("".join(manifest))
        sound = []
        if audio:
            filters = []
            for i, (a, b) in enumerate(frames):
                filters.append(f"[1:a:0]atrim=start={a/fps:.9f}:end={b/fps:.9f},"
                               f"asetpts=PTS-STARTPTS[a{i}]")
            inputs = "".join(f"[a{i}]" for i in range(len(frames)))
            filters.append(f"{inputs}concat=n={len(frames)}:v=0:a=1[out]")
            sound = ["-filter_complex", ";".join(filters),
                     "-map", "[out]", "-c:a", "aac", "-b:a", "192k"]
        result = folder / "result.mp4"
        ffmpeg("-f", "concat", "-i", listing, *(["-i", source] if audio else []), "-map", "0:v:0",
               *sound, "-c:v", "copy", "-tag:v", "avc3" if codec == "h264" else "hev1",
               "-movflags", "+faststart", result)
        check = run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                     "-show_entries", "frame=pts_time", "-of", "json", str(result)], capture=True)
        decoded = json.loads(check.stdout)["frames"]
        if check.stderr or len(decoded) != expected or any(
                abs(float(frame["pts_time"])*fps - i) > .05 for i, frame in enumerate(decoded)):
            fail("output failed frame count or timestamp verification. Output left unchanged.")
        result.replace(output)
    write_edl(output, [(a/fps, b/fps) for a, b in frames], rate)
    print(f"Smart Cut: {expected} frames, {copied} copied, {expected-copied} encoded.")


def main():
    args = parse_args()

    require_tool("ffmpeg")
    require_tool("ffprobe")

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"ERROR: input file not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    cuts_path = Path(args.cuts)
    if not cuts_path.exists():
        print(f"ERROR: cuts file not found: {cuts_path}", file=sys.stderr)
        sys.exit(1)

    with open(cuts_path) as f:
        cuts = json.load(f)

    keep_ranges = [[r["start"], r["end"]] for r in cuts.get("keep", [])]
    if not keep_ranges:
        print("ERROR: cuts.json contains no 'keep' segments.", file=sys.stderr)
        sys.exit(1)

    if any(not (math.isfinite(a) and math.isfinite(b) and 0 <= a < b)
           for a, b in keep_ranges):
        sys.exit("ERROR: Invalid keep range.")

    # Merge overlapping ranges
    keep_ranges = merge_overlapping(keep_ranges)

    out_path = Path(args.out) if args.out else input_path.with_name(
        input_path.stem + "_cut" + input_path.suffix
    )

    def protect_inputs(target):
        for source in (input_path, cuts_path):
            if target.resolve() == source.resolve() or (target.exists() and target.samefile(source)):
                sys.exit(f"ERROR: Refusing to overwrite input: {target}")

    protect_inputs(out_path)
    protect_inputs(out_path.with_suffix(".edl"))

    print(f"Input:   {input_path}")
    print(f"Cuts:    {cuts_path}  ({len(keep_ranges)} keep segment(s))")
    print(f"Output:  {out_path}")
    print()

    if args.smart_cut or cuts.get("export_mode") == "smart":
        if args.keep_segments:
            sys.exit("Smart Cut does not support --keep-segments")
        try:
            return smart_export(input_path, out_path, keep_ranges)
        except subprocess.CalledProcessError as exc:
            sys.exit(f"Smart Cut: {exc.cmd[0]} failed during export")

    # Discover keyframes
    print("Discovering keyframes (this may take a moment)...")
    keyframes, fps = probe_video(input_path)
    print(f"Found {len(keyframes)} keyframes.")
    print()

    # Snap boundaries and warn about short GOPs
    snapped_ranges = []
    for i, (start, end) in enumerate(keep_ranges):
        snapped_start = snap_to_keyframe(start, keyframes)
        if snapped_start != start:
            print(f"  Segment {i+1}: snapped start {start:.3f}s → {snapped_start:.3f}s (keyframe alignment)")
        # End does not need snapping for -c copy (ffmpeg handles it)
        duration = end - snapped_start
        if duration < 0.5:
            print(f"  WARNING: Segment {i+1} is very short ({duration:.3f}s, may be less than 1 GOP)")
        snapped_ranges.append((snapped_start, end))

    snapped_ranges = merge_overlapping(snapped_ranges)

    # Create temp directory for segment files
    tmp_dir = tempfile.mkdtemp(prefix="lossless_clip_")
    try:
        segment_files = []
        concat_list_path = os.path.join(tmp_dir, "concat_list.txt")

        print(f"Cutting {len(snapped_ranges)} segment(s)...")
        for i, (start, end) in enumerate(snapped_ranges):
            seg_file = os.path.join(tmp_dir, f"seg{i:04d}{input_path.suffix}")
            print(f"  Segment {i+1}/{len(snapped_ranges)}: {start:.3f}s – {end:.3f}s")
            # -to compares decode timestamps. Reordered video can leak
            # packets from the next GOP even at an exact keyframe cut.
            filters = []
            if end in keyframes:
                limit = end - start - 0.000001
                filters = ["-bsf:v", rf"noise=drop=gte(pts*tb\,{limit:.9f})"]
            run([
                "ffmpeg", "-y",
                "-ss", str(start),
                "-to", str(end),
                "-i", str(input_path),
                "-c", "copy",
                *filters, seg_file,
            ])
            segment_files.append(seg_file)

        # Write concat list
        with open(concat_list_path, "w") as f:
            for sf in segment_files:
                f.write(f"file '{sf}'\n")

        # Concatenate
        print()
        print("Concatenating segments...")
        run([
            "ffmpeg", "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", concat_list_path,
            "-c", "copy",
            str(out_path),
        ])

        # Write EDL
        edl_path = write_edl(out_path, snapped_ranges, fps)
        print(f"EDL written: {edl_path}")

        # Keep segments if requested
        if args.keep_segments:
            keep_dir = out_path.parent / (out_path.stem + "_segments")
            keep_dir.mkdir(exist_ok=True)
            for sf in segment_files:
                target = keep_dir / os.path.basename(sf)
                protect_inputs(target)
                shutil.copy(sf, target)
            print(f"Segments kept in: {keep_dir}")

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # Summary
    total_kept = sum(e - s for s, e in snapped_ranges)
    out_size = out_path.stat().st_size if out_path.exists() else 0
    out_size_mb = out_size / (1024 * 1024)
    print()
    print("=" * 50)
    print(f"Done!")
    print(f"  Segments kept : {len(snapped_ranges)}")
    print(f"  Duration kept : {total_kept:.2f}s")
    print(f"  Output size   : {out_size_mb:.1f} MB")
    print(f"  Output file   : {out_path}")
    print("=" * 50)


if __name__ == "__main__":
    main()

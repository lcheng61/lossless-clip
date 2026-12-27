#!/usr/bin/env python3
"""
clip.py — lossless video export from a cuts.json cut list.

Usage:
    python3 clip.py input.mp4 cuts.json [--out output.mp4] [--keep-segments]

Reads cuts.json produced by the browser UI, snaps each boundary to the nearest
prior keyframe, cuts losslessly with ffmpeg -c copy, then concatenates segments.
Writes output.mp4 and output.edl (CMX3600 EDL for Resolve/Premiere).
"""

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
        help="Keep the intermediate per-segment files in a temp directory",
    )
    return p.parse_args()


# ---------------------------------------------------------------------------
# Keyframe discovery
# ---------------------------------------------------------------------------

def get_keyframe_times(input_path):
    """Return a sorted list of keyframe PTS times (in seconds) for the first video stream."""
    cmd = [
        "ffprobe",
        "-select_streams", "v:0",
        "-skip_frame", "noref",
        "-show_frames",
        "-show_entries", "frame=pkt_pts_time,key_frame",
        "-of", "csv=print_section=0",
        str(input_path),
    ]
    result = run(cmd, capture=True)
    keyframes = []
    for line in result.stdout.decode().splitlines():
        parts = line.strip().split(",")
        if len(parts) == 2:
            key_frame, pts_time = parts
            if key_frame == "1":
                try:
                    keyframes.append(float(pts_time))
                except ValueError:
                    pass
    return sorted(keyframes)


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
    merged = [ranges[0][:]]
    for start, end in ranges[1:]:
        if start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


# ---------------------------------------------------------------------------
# EDL export (CMX3600)
# ---------------------------------------------------------------------------

def seconds_to_timecode(secs, fps=25):
    """Convert fractional seconds to CMX3600 HH:MM:SS:FF timecode."""
    total_frames = round(secs * fps)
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
    record_time = 0.0
    for i, (start, end) in enumerate(segments, 1):
        duration = end - start
        src_in = seconds_to_timecode(start, fps)
        src_out = seconds_to_timecode(end, fps)
        rec_in = seconds_to_timecode(record_time, fps)
        rec_out = seconds_to_timecode(record_time + duration, fps)
        lines.append(f"{i:03d}  AX       V     C        {src_in} {src_out} {rec_in} {rec_out}")
        record_time += duration
    lines.append("")
    edl_path.write_text("\n".join(lines))
    return edl_path


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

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

    # Merge overlapping ranges
    keep_ranges = merge_overlapping(keep_ranges)

    out_path = Path(args.out) if args.out else input_path.with_name(
        input_path.stem + "_cut" + input_path.suffix
    )

    print(f"Input:   {input_path}")
    print(f"Cuts:    {cuts_path}  ({len(keep_ranges)} keep segment(s))")
    print(f"Output:  {out_path}")
    print()

    # Discover keyframes
    print("Discovering keyframes (this may take a moment)...")
    keyframes = get_keyframe_times(input_path)
    print(f"Found {len(keyframes)} keyframes.")
    print()

    # Snap boundaries and warn about short GOPs
    snapped_ranges = []
    for i, (start, end) in enumerate(keep_ranges):
        snapped_start = snap_to_keyframe(start, keyframes)
        if abs(snapped_start - start) > 0.1:
            print(f"  Segment {i+1}: snapped start {start:.3f}s → {snapped_start:.3f}s (keyframe alignment)")
        # End does not need snapping for -c copy (ffmpeg handles it)
        duration = end - snapped_start
        if duration < 0.5:
            print(f"  WARNING: Segment {i+1} is very short ({duration:.3f}s, may be less than 1 GOP)")
        snapped_ranges.append((snapped_start, end))

    # Create temp directory for segment files
    tmp_dir = tempfile.mkdtemp(prefix="lossless_clip_")
    try:
        segment_files = []
        concat_list_path = os.path.join(tmp_dir, "concat_list.txt")

        print(f"Cutting {len(snapped_ranges)} segment(s)...")
        for i, (start, end) in enumerate(snapped_ranges):
            seg_file = os.path.join(tmp_dir, f"seg{i:04d}{input_path.suffix}")
            print(f"  Segment {i+1}/{len(snapped_ranges)}: {start:.3f}s – {end:.3f}s")
            run([
                "ffmpeg", "-y",
                "-ss", str(start),
                "-to", str(end),
                "-i", str(input_path),
                "-c", "copy",
                seg_file,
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
        edl_path = write_edl(out_path, snapped_ranges)
        print(f"EDL written: {edl_path}")

        # Keep segments if requested
        if args.keep_segments:
            keep_dir = out_path.parent / (out_path.stem + "_segments")
            keep_dir.mkdir(exist_ok=True)
            for sf in segment_files:
                shutil.copy(sf, keep_dir / os.path.basename(sf))
            print(f"Segments kept in: {keep_dir}")

    finally:
        if not args.keep_segments:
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

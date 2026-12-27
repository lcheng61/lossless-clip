# Lossless Clip

**Lossless Clip** is a browser-first, AI-assisted video editing tool that detects blurry, shaky, silent, and poorly-exposed segments in your footage and lets you export a lossless cut — no re-encoding, no quality loss.

Upload a video in the browser UI, click **Analyze**, review the AI-flagged segments on the interactive timeline, then download a `cuts.json` file and run the included Python CLI to produce your final cut. Everything is open-source and runs entirely on your machine.

---

## Browser UI

1. Open **https://lcheng61.github.io/lossless-clip/**
2. Drag and drop (or browse to) a video file — MP4, MOV, WebM, or MKV
3. Optionally enter comma-separated **keywords** to flag by speech (e.g. `um, uh, sorry`)
4. Click **Analyze** — a progress bar shows frame-by-frame analysis
5. Review the **Timeline** (green = keep, red = remove) and **Segment list**
6. Click any segment to toggle keep / remove
7. When happy with the selection, choose an export option:
   - **Download cuts.json** — save the cut list for the CLI
   - **Copy ffmpeg command** — copy the one-liner to your clipboard
   - **Export in browser (beta)** — lossless cut runs in-browser via ffmpeg.wasm

---

## CLI

```bash
python3 clip.py input.mp4 cuts.json
# output: input_cut.mp4  +  input_cut.edl
```

Options:

| Flag | Default | Description |
|------|---------|-------------|
| `--out output.mp4` | `input_cut.mp4` | Output file path |
| `--keep-segments` | off | Retain intermediate per-segment files |

The script also writes a **CMX3600 EDL** file (`.edl`) that you can import directly into DaVinci Resolve or Adobe Premiere.

### Requirements

- **Python 3.8+** (stdlib only — no pip installs needed)
- **ffmpeg** and **ffprobe** in your `$PATH`
  - macOS: `brew install ffmpeg`
  - Ubuntu: `apt install ffmpeg`
  - Windows: download from [ffmpeg.org](https://ffmpeg.org/download.html)

---

## Why lossless?

Traditional video editors re-encode footage every time you export, which degrades quality and takes minutes even for short clips.

**Lossless Clip** uses `ffmpeg -c copy` (stream copy) to extract segments without touching a single pixel. The key steps are:

1. **Keyframe snapping** — `ffprobe` scans the file for keyframe (I-frame) timestamps. Each cut start is snapped backward to the nearest prior keyframe so the resulting file decodes correctly from the first frame.
2. **Stream copy** — `ffmpeg -ss … -to … -c copy` extracts each segment in milliseconds; no decoder or encoder is invoked.
3. **Concat demuxer** — segments are joined with `ffmpeg -f concat -c copy`, again without re-encoding.
4. **EDL output** — the same cut list is written as a CMX3600 EDL so you can refine the edit in a full NLE if needed.

The only quality tradeoff is at cut boundaries: the first frame of each segment is always a keyframe. If your requested cut point falls between keyframes, the start is shifted backward by up to one GOP (typically 0–2 seconds at standard settings). The CLI logs any such adjustments: `snapped 3.52s → 3.00s`.

---

## AI detectors

| Detector | Method | Flag condition |
|----------|--------|----------------|
| **Blur** | Laplacian variance of greyscale frame | Variance < 50 |
| **Shake** | Mean absolute luminance diff between consecutive frames | Diff > 30 |
| **Exposure** | Mean luminance of frame | Mean < 30 (dark) or > 220 (blown out) |
| **Scene change** | Frame diff > 80 | Marked as boundary (yellow line), not removed |
| **Silence** | Web Audio API RMS < 0.01 for > 3 s | Flagged as "dead air" |
| **Keyword** | Web Speech API transcription | Segment containing a user-specified word |

All detectors run entirely in the browser — no data leaves your machine.

---

## Sample files

`sample/cuts.json` — an example cut list for an 8.6 s clip:

```json
{
  "source_duration": 8.6,
  "generated_at": "2026-12-26T00:00:00Z",
  "keep": [
    {"start": 0.0, "end": 3.5},
    {"start": 5.2, "end": 8.6}
  ],
  "removed": [
    {"start": 3.5, "end": 5.2, "reason": "blur", "confidence": 0.82}
  ]
}
```

Test it immediately:

```bash
python3 clip.py my_video.mp4 sample/cuts.json
```

---

## License

MIT

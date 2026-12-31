# Lossless Clip

**Lossless Clip** analyzes and edits local footage in your browser. Open a supported video, mark the parts to remove, preview the result, and click **Export Smart Cut**. The video stays on your device. No Python, FFmpeg, browser extension or account is required for browser export.

---

## Browser UI

1. Open **https://lcheng61.github.io/lossless-clip/**
2. Open a non-fragmented MP4 or MOV with readable sync samples. Other browser-decodable files are playback-only when the editor cannot verify keyframes.
3. Optionally choose **Analyze** or **Deep Analyze** for suggestions. Either scan replaces manual edits on success and samples one frame per second.
4. Drag one finger horizontally on the timeline or move the mouse over it to scrub. The preview stays paused on the frame under the pointer. Tap or click once to mark the start, then again to mark the end. Both ends snap to the nearest seekable I-frame or file edge. Select two distinct boundaries to turn the range red. Tap **Cancel selection** or press **Esc** to cancel a pending selection.
5. Click a red range to restore it to green. Use **Undo**, **⌘Z** or **Ctrl+Z** to reverse up to 100 selections, toggles or analysis changes. Use **Redo**, **⌘⇧Z**, **Ctrl+Shift+Z** or **Ctrl+Y** to reapply undone edits. A new edit clears redo history. Opening a video clears both histories.
6. Click **Cut the clip** and **Play clean clip** below the video to play the green sections directly from the source. The full timeline stays visible with 50% black shading on removed ranges. Scrubbing over those ranges also dims the picture. **Uncut the clip** restores the full editing view with your selections intact. Playback skips removed footage. A shadow fades in during slower seeks, which can still pause playback at joins. Your source file stays unchanged.
7. Choose **Export Smart Cut** for precise audio trims with AAC re-encoding. Choose **Export Lossless MP4** to copy video and AAC audio. **Download cuts.json** saves edit decisions without exporting media. Choose a destination in the save picker where supported. Otherwise confirm a browser download or use **Share → Save to Files** on supported Apple devices.

### iPhone and iPad

Tap **Open a video**. Drag horizontally to preview frames without making edits. Lift your finger to leave the preview paused, or swipe vertically to scroll the page. You can scrub between the first and second taps without losing the start point. Tap a red region to restore it. Rotate to landscape for a side-by-side preview and timeline when there is enough space.

### Browser export

Both MP4 buttons copy compressed video at the selected key frames. Each uses the selection at the moment you start the export. Later edits apply to your next export. Keep the tab open until saving finishes.

- Use a browser-playable, non-fragmented MP4 or MOV with one H.264 or HEVC track and zero or one audio track. The source must have verified seekable boundaries. Some open-GOP edits cannot be copied independently. Subtitles, timecode, camera metadata and other auxiliary tracks are not transferred.
- **Lossless MP4** copies whole AAC packets. Audio cuts are approximate to an audio packet and can include a short sliver of adjacent audio. **Smart Cut** uses WebCodecs to decode, trim and encode audio to 192 kbps AAC when supported. Encoder delay and padding can affect duration. Neither button re-encodes video or permits cuts between key frames.
- Browsers with a file save picker can write incrementally to disk. Choose a different name from the original. Browsers without a picker use an in-memory download limited to inputs of 256 MiB or smaller. Use current desktop Chrome or Edge for larger inputs.
- For offline use keep `index.html`, the adjacent JavaScript files and the `vendor` directory together. The bundled [Mediabunny library](vendor/README.md) reads encoded packets and writes the new MP4 locally.

### I-frame markers

Manual selections and analysis suggestions snap to keyframes even when the overlay is hidden. Suggestions whose endpoints snap to the same boundary are skipped. Click **Show Key Frames** to display blue ticks at the video track’s seekable sync samples. Click **Hide Key Frames** to remove the overlay without changing your edits. Ticks can overlap on long clips. The local reader supports ordinary non-fragmented MP4/MOV files with simple edit lists. An intra-coded picture that is not marked as a random access point does not get a tick.

### Optional CLI Smart Cut

Open **Optional CLI export** and select **Use Smart Cut in cuts.json and CLI** before downloading the cut list, then use `clip.py`. Alternatively, run this command on an existing cut list.

```bash
python3 clip.py input.mp4 cuts.json --smart-cut --out output.mp4
```

Browser selections stay aligned to I-frames in both modes. For external cut lists, Smart Cut rounds both endpoints to the nearest frame. It copies complete GOPs, encodes partial GOPs at CRF 16, and trims and re-encodes audio to AAC. Short selections can require encoding every frame. The CLI checks decoded frame timestamps and count before replacing the output. Allow temporary disk space for the selected video and the final MP4. The default mode remains stream copy unless the cut list contains `"export_mode": "smart"` or the CLI flag is set.

Use a single constant-rate, closed-GOP H.264 or HEVC video track with 8- or 10-bit 4:2:0 pixels, no rotation and at most one audio track. Tracks must start at zero. FFmpeg needs the corresponding libx264 or libx265 encoder. Smart Cut outputs MP4 and EDL, omits auxiliary tracks and does not support `--keep-segments`. Camera metadata and HDR metadata may be lost. Check playback in your target editor, especially with changes in codec parameters at joins.

## Optional CLI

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

## How the lossless CLI works

Traditional video editors re-encode footage every time you export, which degrades quality and takes minutes even for short clips.

**Lossless Clip** uses `ffmpeg -c copy` (stream copy) to extract segments without touching a single pixel. The key steps are:

1. **Keyframe snapping** — `ffprobe` scans the file for keyframe (I-frame) timestamps. Each cut start is snapped backward to the nearest prior keyframe so the resulting file decodes correctly from the first frame.
2. **Stream copy** — `ffmpeg -ss … -to … -c copy` extracts each segment in milliseconds; no decoder or encoder is invoked.
3. **Concat demuxer** — segments are joined with `ffmpeg -f concat -c copy`, again without re-encoding.
4. **EDL output** — the same cut list is written as a CMX3600 EDL so you can refine the edit in a full NLE if needed. Non-drop timecodes use the source average frame rate. Variable-frame-rate sources may drift.

Cut boundaries are approximate. End points inside a GOP may include additional frames due to decode order. If your requested cut point falls between keyframes, the start is shifted backward by up to one GOP (typically 0–2 seconds at standard settings). The CLI logs any such adjustments: `snapped 3.52s → 3.00s`.

---

## AI detectors

| Detector | Method | Flag condition |
|----------|--------|----------------|
| **Blur** | Laplacian variance of greyscale frame | Variance < 50 |
| **Shake** | Mean absolute luminance diff between consecutive frames | Diff > 30 |
| **Exposure** | Mean luminance of frame | Mean < 30 (dark) or > 220 (blown out) |
| **Scene change** | Frame diff > 80 | Marked as boundary (yellow line), not removed |
| **Silence** | Web Audio API RMS < 0.01 for > 3 s | Flagged as "dead air" |

All detectors run entirely in the browser — no data leaves your machine.

---

## Experimental Deep Analyze

Keep `quality.js` and `quality-model.js` beside `index.html`. The browser evaluates a three-hidden-layer neural network on multiscale luminance differences from 12 native-resolution patches per sampled frame. A majority of at least four informative patches must agree with a model score of 0.9 or higher. The displayed neural percentage is the share of agreeing patches, not a calibrated probability.

The model was trained on synthetic textures and contours. Review suggestions carefully, especially on grainy footage or intentional soft focus. Flat frames and videos smaller than 48 pixels on either side use standard checks only. The model does not assess composition or motion over time.

Run `python3 train_quality.py` with NumPy and OpenCV to regenerate the weights. Run `python3 deep_checks.py` with Playwright, Chrome and FFmpeg to compare both modes.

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

## Tests

Run `python3 -B -m unittest -v` with FFmpeg (including libx264 and AAC) and FFprobe installed. For the browser checks, install Playwright for Python in a virtual environment and run `python3 -B browser_checks.py` with Google Chrome installed. Run `python3 -B deep_checks.py` and `python3 -B export_checks.py` for neural and browser export tests. For responsive layout, touch and rotation checks, install Playwright WebKit and run `python3 -B mobile_checks.py` with Chrome and WebKit. The tests generate synthetic media and use FFmpeg as an independent reference.

## License

MIT for the application. The bundled Mediabunny library is licensed under [MPL-2.0](vendor/mediabunny.LICENSE).

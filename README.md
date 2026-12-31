# Lossless Clip

**Lossless Clip** analyzes and edits local footage in your browser. Open a supported video, mark the parts to remove, preview the result, and click **Export Smart Cut**. The video stays on your device. No Python, FFmpeg, browser extension or account is required for browser export.

---

## Browser UI

1. [Open Lossless Clip](https://lcheng61.github.io/lossless-clip/).
2. Open a non-fragmented MP4 or MOV with readable sync samples. Other browser-decodable files are playback-only when the editor cannot verify keyframes.
3. Optionally choose **Analyze** or **Deep Analyze** for suggestions. Either scan replaces manual edits on success and samples one frame per second.
4. Drag one finger horizontally on the timeline or move the mouse over it to scrub. The preview stays paused on the frame under the pointer. Tap or click once to mark the start, then again to mark the end. Both ends snap to the nearest seekable I-frame or file edge. Select two distinct boundaries to turn the range red. Tap **Cancel selection** or press **Esc** to cancel a pending selection.
5. Click a red range to restore it to green. Use **Undo**, **⌘Z** or **Ctrl+Z** to reverse up to 100 selections, toggles or analysis changes. Use **Redo**, **⌘⇧Z**, **Ctrl+Shift+Z** or **Ctrl+Y** to reapply undone edits. A new edit clears redo history. Opening a video clears both histories.
6. Click **Cut the clip** and **Play clean clip** below the video to play the green sections directly from the source. The full timeline stays visible with 50% black shading on removed ranges. Scrubbing over those ranges also dims the picture. **Uncut the clip** restores the full editing view with your selections intact. Playback skips removed footage. A shadow fades in during slower seeks, which can still pause playback at joins. Your source file stays unchanged.
7. Choose **Export Smart Cut** for precise audio trims with AAC re-encoding. Choose **Export Lossless MP4** to copy video and AAC audio. **Download cuts.json** saves edit decisions without exporting media. Choose a destination in the save picker where supported. Otherwise confirm a browser download or use **Share → Save to Files** on supported Apple devices.

## Work through a folder

1. Choose **Open source folder**. The editor requests read-only access where supported. Some browsers label the fallback folder prompt “Upload”. The editor reads the selected files locally and does not send them to a server. The editor lists MP4, MOV and M4V files, including subfolders, in natural filename order. The first video opens automatically. You can also select several files in the regular file picker.
2. Use the video menu or **Previous** and **Next** to switch clips. Each video keeps its own timeline selections while you work through the current list. Undo and redo history resets when switching. Save a cut list before replacing the batch or reloading the page.
3. Under **Export**, choose **Choose export folder** and grant write access. Each MP4 export saves the current video directly there. For example, exporting `clip.mp4` twice creates `clip_cut.mp4` and `clip_cut (2).mp4`. This also avoids collisions between matching names in different subfolders.
4. Finish the export, then move to the next clip. You choose what to edit and export for each file. **Change export folder** selects another destination and **Ask each time** restores individual save prompts. Downloading `cuts.json` still requires confirmation.

The destination is remembered for the current page session. When folder access is unavailable, use multiple file selection and your browser’s individual save or download controls. All file processing stays local.

## Analyze or Deep Analyze?

**Neither scan requires an installation.** The page includes the JavaScript and model weights. Your browser reads the selected file locally, draws frames to a canvas and checks audio with Web Audio. The editor does not upload your footage or send frames to an AI service. You do not need an API key, a separate model download, Python or FFmpeg.

| | Analyze | Deep Analyze |
|---|---|---|
| Best first use | Quickly review a long recording | Look more closely at noisy or soft footage |
| Visual sampling | One frame per second at 320 × 180 | Same scan plus 12 native-resolution patches per sampled frame |
| Shared checks | Blur, large changes in brightness or motion, exposure, scene changes and silence | Same |
| Extra checks | None | Experimental neural estimates of soft focus and noise |
| Cost | Less computation | More computation on your device |

### Review a scan

1. Start with **Analyze**. If fine image noise or missed focus matters, try **Deep Analyze**. Each successful scan replaces the previous selection, including manual edits. Use **Undo** to return to the earlier timeline.
2. Review red regions before exporting. Red means the range is selected for removal. Tap or click it to keep it. Green means the range will be kept. A yellow line marks a possible scene change and does not cause a removal on its own.
3. Use **Show Key Frames** to understand the suggested boundaries. Sampling frequency and cut spacing are independent. For example, with key frames at 2 and 4 seconds, a manual selection from 2.2 to 3.8 seconds becomes 2 to 4 seconds. If both ends snap to the same boundary, the suggestion is skipped.

A mostly green timeline can still contain short defects between samples. Fast pans can trigger the shake check, and deliberate fades can trigger exposure warnings. Audio checks depend on browser playback support and may miss quiet passages, especially at the end. Listen to the joins before saving.

<details>
<summary>How the detectors work</summary>

| Check | What triggers a suggestion |
|---|---|
| Blur | Grayscale Laplacian variance below 50 |
| Shake | Mean absolute luminance difference above 30 and at most 80 between sampled frames |
| Scene change | Difference above 80, shown as a marker |
| Exposure | Average luminance below 30 or above 220 on a 0–255 scale |
| Silence | Audio RMS below 0.01 for more than three seconds, followed by louder audio |

Deep Analyze uses a three-hidden-layer neural network trained on synthetic textures and contours. It measures brightness differences at several scales across 48 × 48 pixel patches. At least four patches must contain enough detail. A soft-focus or noise flag requires more than half of the informative patches to score at least 0.9 for that defect. The percentage for a neural flag describes patch agreement. It does not predict the chance that a shot is unusable.

If the model cannot flag a frame, the standard blur check still runs. The model cannot judge composition, storytelling or whether grain and soft focus are intentional. Keep `quality.js` and `quality-model.js` alongside `index.html` for offline use. Developers can regenerate the weights with `python3 train_quality.py` using NumPy and OpenCV.

</details>

## Editing and saving

### iPhone and iPad

Tap **Open local video**. Drag horizontally to preview frames without making edits. Lift your finger to leave the preview paused, or swipe vertically to scroll the page. You can scrub between the first and second taps without losing the start point. Tap a red region to restore it. Rotate to landscape for a side-by-side preview and timeline when there is enough space.

### Browser export

Both MP4 buttons copy compressed video at the selected key frames. Each uses the selection at the moment you start the export. Later edits apply to your next export. Keep the tab open until saving finishes.

- Use a browser-playable, non-fragmented MP4 or MOV with one H.264 or HEVC track and zero or one audio track. The source must have verified seekable boundaries. Some open-GOP edits cannot be copied independently. Subtitles, timecode, camera metadata and other auxiliary tracks are not transferred.
- **Lossless MP4** copies whole AAC packets. Audio cuts are approximate to an audio packet and can include a short sliver of adjacent audio. **Smart Cut** uses WebCodecs to decode, trim and encode audio to 192 kbps AAC when supported. Encoder delay and padding can affect duration. Neither button re-encodes video or permits cuts between key frames.
- Browsers with a file save picker can write incrementally to disk. Choose a different name from the original. Browsers without a picker use an in-memory download limited to inputs of 256 MiB or smaller. Use current desktop Chrome or Edge for larger inputs.
- For offline use keep `index.html`, the adjacent JavaScript files and the `vendor` directory together. The bundled [Mediabunny library](vendor/README.md) reads encoded packets and writes the new MP4 locally.

### Saving edit decisions

Choose **Download cuts.json** to save the keep and removal times, reasons and confidence values. The file contains no video or audio. Keep the original video with the JSON file so the optional CLI can apply the same cuts later.

- **Save picker available** — choose the folder and filename, then confirm. Dismissing the picker leaves your timeline unchanged and does not trigger a second download.
- **No save picker** — the editor asks for confirmation. **Download** uses your browser’s download settings. On devices that support file sharing, **Share** opens the system share sheet. Choose **Save to Files** on iPhone or iPad to select a folder.
- **Cancel** — closes the prompt without writing a file. If a write fails, check the error message and retry with another destination.

The 256 MiB fallback limit applies only to in-memory MP4 export. It does not apply to scanning, timeline editing or JSON downloads. Large files still depend on device memory, browser codec support and readable video metadata.

### I-frame markers

Manual selections and analysis suggestions snap to keyframes even when the overlay is hidden. Suggestions whose endpoints snap to the same boundary are skipped. Click **Show Key Frames** to display blue ticks at the video track’s seekable sync samples. Click **Hide Key Frames** to remove the overlay without changing your edits. Ticks can overlap on long clips. The local reader supports ordinary non-fragmented MP4/MOV files with simple edit lists. An intra-coded picture that is not marked as a random access point does not get a tick.

## Optional command-line export

You can finish an edit entirely in the browser. Use [`clip.py`](clip.py) if you want an edit decision list (EDL), separate segment files, repeatable exports, or a way to process a large file when your browser cannot save directly to disk.

### Set up once

1. Install Python 3.8 or later and FFmpeg, including FFprobe. The script uses only the Python standard library. On macOS with Homebrew use `brew install ffmpeg`. On Ubuntu use `sudo apt install ffmpeg`. On Windows use a build from [FFmpeg](https://ffmpeg.org/download.html) and add its `bin` folder to your PATH.
2. In the editor, select **Download cuts.json**. Put that file, the original video and `clip.py` in one folder. If you edited on a phone, transfer both the JSON and the unchanged source video to your computer.
3. Open a terminal in that folder and check the tools. On Windows you can substitute `py -3` for `python3`.

```bash
python3 --version
ffmpeg -version
ffprobe -version
python3 clip.py --help
```

### Choose an export mode

The web editor saves a mode-neutral cut list. Its **Export Smart Cut** button only affects the MP4 created in the browser. For the CLI, choose the mode when running the command. Replace `input.mp4` with your actual filename and quote paths containing spaces.

| Goal | Command |
|---|---|
| Copy video and audio without re-encoding | `python3 clip.py input.mp4 cuts.json` |
| Name the output | `python3 clip.py "My trip.mp4" cuts.json --out highlights.mp4` |
| Also keep individual source segments | `python3 clip.py input.mp4 cuts.json --out highlights.mp4 --keep-segments` |
| Use Smart Cut with AAC audio | `python3 clip.py input.mp4 cuts.json --smart-cut --out highlights.mp4` |

**Stream copy** is the CLI default. FFprobe reads keyframe timestamps. The script merges overlapping keep ranges, moves each start back to the preceding keyframe if necessary, merges any resulting overlaps and joins the copied segments. For example, if the previous keyframe is at 3 seconds, a requested start at 3.52 seconds moves to 3 seconds. Ends inside a group of pictures (GOP) can include extra frames due to decoding order. The browser already aligns selections to keyframes.

**CLI Smart Cut** rounds endpoints to the nearest frame, copies complete GOPs, encodes partial GOPs at CRF 16 and re-encodes audio to 192 kbps AAC. This matters most for externally edited cut lists with boundaries between keyframes. A short selection might require encoding all its frames. The script checks the output frame count and timestamps before replacing the destination. Older cut lists containing `"export_mode": "smart"` also enable this mode.

Smart Cut requires MP4 output, one constant-rate closed-GOP H.264 or HEVC video track with 8- or 10-bit 4:2:0 pixels, no rotation and at most one audio track. Tracks must start at zero. FFmpeg needs the corresponding libx264 or libx265 encoder. Smart Cut omits auxiliary tracks and cannot be combined with `--keep-segments`. Camera and HDR metadata may be lost.

### Find and verify the output

- With `input.mp4`, the default output is `input_cut.mp4` and `input_cut.edl` next to the original. With `--out highlights.mp4`, the EDL is `highlights.edl` and retained segments go in `highlights_segments/`.
- Use a new output name to avoid replacing an earlier export. Allow temporary disk space for the selected media and final file. Review the joins and audio sync before deleting any originals.
- The CMX3600 EDL uses non-drop timecodes based on the source average frame rate. Variable-frame-rate footage may drift when imported into an editor.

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

Run `python3 -B -m unittest -v` with FFmpeg (including libx264 and AAC) and FFprobe installed. For the browser checks, install Playwright for Python in a virtual environment and run `python3 -B browser_checks.py` with Google Chrome installed. Run `python3 -B deep_checks.py` and `python3 -B export_checks.py` for neural and browser export tests. For responsive layout, touch and rotation checks, install Playwright WebKit and run `python3 -B mobile_checks.py` with Chrome and WebKit. Run `python3 -B folder_checks.py` to check folder selection, draft restoration and output naming in Chrome. The tests generate synthetic media and use FFmpeg as an independent reference.

## License

MIT for the application. The bundled Mediabunny library is licensed under [MPL-2.0](vendor/mediabunny.LICENSE).

'use strict';

// Mediabunny is bundled locally. Only the user-selected File is read.
async function writeLocalMp4(file, ranges, duration, smart, target, signal, progress) {
  const M = Mediabunny;
  const input = new M.Input({formats: [M.MP4, M.QTFF], source: new M.BlobSource(file)});
  const output = new M.Output({format: new M.Mp4OutputFormat({fastStart: false}), target});
  const epsilon = 0.000002;
  let complete = false;
  try {
    const videos = await input.getVideoTracks();
    const audios = await input.getAudioTracks();
    if (videos.length !== 1 || audios.length > 1) {
      throw Error('Browser export needs one video track and at most one audio track.');
    }
    const [video] = videos, [audio] = audios;
    const vCodec = await video.getCodec();
    const vConfig = await video.getDecoderConfig();
    if (!['avc', 'hevc'].includes(vCodec) || !vConfig) {
      throw Error('Use an H.264 or HEVC video for MP4 export.');
    }
    const vSink = new M.EncodedPacketSink(video);
    const vSource = new M.EncodedVideoPacketSource(vCodec);
    output.addVideoTrack(vSource, {transformationMatrix: await video.getTransformationMatrix()});
    let aSink, aSource, aConfig;
    if (audio) {
      aConfig = await audio.getDecoderConfig();
      if (!aConfig) throw Error('Cannot read the audio format.');
      if (smart) {
        const {sampleRate, numberOfChannels} = aConfig;
        if (!await audio.canDecode() ||
            !await M.canEncodeAudio('aac', {sampleRate, numberOfChannels})) {
          throw Error('AAC encoding unavailable in this browser. Try Lossless MP4.');
        }
        aSink = new M.AudioSampleSink(audio);
        aSource = new M.AudioSampleSource({codec: 'aac', bitrate: 192000});
      } else {
        if (await audio.getCodec() !== 'aac') throw Error('Lossless audio requires AAC. Try Smart Cut.');
        aSink = new M.EncodedPacketSink(audio);
        aSource = new M.EncodedAudioPacketSource('aac');
      }
      output.addAudioTrack(aSource);
    }

    const total = ranges.reduce((sum, r) => sum + r.end - r.start, 0);
    let offset = 0, sentVideo = false, sentAudio = false;
    async function keyAt(time) {
      const key = await vSink.getKeyPacket(time + epsilon, {verifyKeyPackets: true});
      if (!key || Math.abs(key.timestamp - time) > epsilon) {
        throw Error('A cut does not match a verified key frame. Choose another boundary or download cuts.json.');
      }
      return key;
    }

    async function copyVideo(start, end) {
      const first = await keyAt(start);
      const stop = end === duration ? undefined : await keyAt(end);
      let count = 0;
      // Iterate in decode order. A B-frame can have an earlier presentation
      // time than its predecessor, so stop at a packet, not a timestamp.
      for await (const packet of vSink.packets(first, stop)) {
        signal.throwIfAborted();
        if (packet.timestamp < start - epsilon || packet.timestamp >= end - epsilon) {
          throw Error('This cut crosses an open GOP. Choose another boundary.');
        }
        const timestamp = offset + Math.max(0, packet.timestamp - start);
        await vSource.add(packet.clone({timestamp}), sentVideo ? undefined : {decoderConfig: vConfig});
        sentVideo = true;
        if (count++ % 16 === 0) progress(timestamp / total);
      }
      if (!count) throw Error('No video packets found in a selected range.');
    }

    async function copyAudio(start, end) {
      // Select whole AAC packets by midpoint and keep source-relative
      // timing, so packet rounding does not accumulate over many cuts.
      const first = await aSink.getPacket(start) ?? await aSink.getFirstPacket();
      if (!first) return;
      for await (const packet of aSink.packets(first)) {
        signal.throwIfAborted();
        const mid = packet.timestamp + packet.duration / 2;
        if (mid >= end) break;
        if (mid < start) continue;
        const timestamp = Math.max(0, offset + packet.timestamp - start);
        await aSource.add(packet.clone({timestamp}), sentAudio ? undefined : {decoderConfig: aConfig});
        sentAudio = true;
      }
    }

    async function trimAudio(start, end) {
      for await (const sample of aSink.samples(Math.max(0, start - .1), end)) {
        let trimmed;
        try {
          signal.throwIfAborted();
          const from = Math.max(0, Math.round((start - sample.timestamp) * sample.sampleRate));
          const to = Math.min(sample.numberOfFrames, Math.round((end - sample.timestamp) * sample.sampleRate));
          if (to <= from) continue;
          trimmed = sample.trim(from, to);
          trimmed.setTimestamp(offset + Math.max(0, trimmed.timestamp - start));
          await aSource.add(trimmed);
          sentAudio = true;
        } finally {
          trimmed?.close();
          sample.close();
        }
      }
    }

    signal.throwIfAborted();
    await output.start();
    for (const {start, end} of ranges) {
      signal.throwIfAborted();
      await Promise.all([copyVideo(start, end), audio && (smart ? trimAudio : copyAudio)(start, end)]);
      offset += end - start;
      progress(offset / total);
    }
    if (audio && !sentAudio) throw Error('No audio found in the selected ranges.');
    signal.throwIfAborted();
    await output.finalize();
    complete = true;
  } finally {
    if (!complete && output.state === 'started') await output.cancel().catch(() => {});
    input.dispose();
  }
}

// A folder selection authorizes new outputs, never replacing an earlier edit.
async function newOutputFile(folder, name, signal) {
  const base = name.slice(0, -4);
  for (let n = 1; n <= 10000; n++) {
    signal.throwIfAborted();
    const candidate = n === 1 ? name : `${base} (${n}).mp4`;
    try {
      await folder.getFileHandle(candidate);
    } catch (error) {
      if (error.name === 'TypeMismatchError') continue;
      if (error.name !== 'NotFoundError') throw error;
      const handle = await folder.getFileHandle(candidate, {create: true});
      if (!(await handle.getFile()).size) return handle;
    }
  }
  throw Error('Choose a different export folder.');
}

// Stage writes until the muxer succeeds. Cancelling a StreamTarget can
// close its stream, so never give it ownership of the underlying file.
async function saveLocalMp4(file, ranges, duration, smart, signal, progress, folder = null) {
  const name = file.name.replace(/\.[^.]+$/, '') + '_cut.mp4';
  let writable, created;
  try {
    let target;
    if (folder || window.showSaveFilePicker) {
      let handle;
      if (folder) {
        created = handle = await newOutputFile(folder, name, signal);
      } else try {
        handle = await window.showSaveFilePicker({
          suggestedName: name, types: [{description: 'MP4 video', accept: {'video/mp4': ['.mp4']}}],
        });
      } catch (error) {
        if (error.name === 'AbortError' && !signal.aborted) return null;
        throw error;
      }
      if (handle.name.toLowerCase() === file.name.toLowerCase()) {
        throw Error('Choose a different filename to protect the original.');
      }
      signal.throwIfAborted();
      writable = await handle.createWritable();
      target = new Mediabunny.StreamTarget(new WritableStream({
        write: chunk => writable.write(chunk),
      }), {chunked: true, chunkSize: 4 * 1024 * 1024});
    } else {
      if (file.size > 256 * 1024 * 1024) {
        throw Error('For files over 256 MiB use desktop Chrome or Edge with direct disk saving.');
      }
      target = new Mediabunny.BufferTarget();
    }
    await writeLocalMp4(file, ranges, duration, smart, target, signal, progress);
    signal.throwIfAborted();
    if (writable) {
      await writable.close();
      writable = null;
      const message = created ? `Saved ${folder.name}/${created.name}` : 'MP4 saved.';
      created = null;
      return message;
    }
    const mp4 = new File([target.buffer], name, {type: 'video/mp4'});
    if (navigator.canShare?.({files: [mp4]})) {
      const choice = await confirmMp4Share(mp4);
      if (choice === 'share') {
        await navigator.share({files: [mp4]});
        return 'MP4 shared. Choose Save to Files to select a folder.';
      }
      if (choice !== 'download') return 'MP4 export cancelled.';
    } else {
      const choice = await confirmMp4Download();
      if (choice !== 'download') return 'MP4 export cancelled.';
    }
    const link = document.createElement('a');
    link.href = URL.createObjectURL(mp4);
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    return 'MP4 download started.';
  } finally {
    if (writable) await writable.abort().catch(() => {});
    if (created) {
      try {
        const current = await folder.getFileHandle(created.name);
        if (await current.isSameEntry(created) && !(await current.getFile()).size) {
          await folder.removeEntry(created.name);
        }
      } catch { /* Permission may have been revoked during export. */ }
    }
  }
}

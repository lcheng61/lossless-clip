// Read only ISO BMFF metadata. stss indexes decode order, so apply ctts
// and the movie edit list before drawing sync samples on the playback clock.
async function syncTimes(file) {
  function check(ok) {
    if (!ok) throw new Error('Unsupported movie tables');
  }
  function header(view, pos, limit) {
    let length = view.getUint32(pos);
    const type = String.fromCharCode(...new Uint8Array(view.buffer, view.byteOffset + pos + 4, 4));
    const size = length === 1 ? 16 : 8;
    if (length === 1) length = Number(view.getBigUint64(pos + 8));
    if (!length) length = limit - pos;
    check(length >= size && pos + length <= limit);
    return {type, size, length};
  }
  function children(view, type) {
    const result = [];
    for (let p = 0; p < view.byteLength;) {
      const box = header(view, p, view.byteLength);
      if (box.type === type) result.push(new DataView(view.buffer,
        view.byteOffset + p + box.size, box.length - box.size));
      p += box.length;
    }
    return result;
  }
  const one = (view, type) => children(view, type)[0];
  const timescale = view => view.getUint32(view.getUint8(0) ? 20 : 12);
  let movie;
  for (let p = 0; p < file.size;) {
    const bytes = await file.slice(p, p + 16).arrayBuffer();
    const box = header(new DataView(bytes), 0, file.size - p);
    if (box.type === 'moov') {
      check(box.length <= 128 * 1024 * 1024);
      movie = new DataView(await file.slice(p + box.size, p + box.length).arrayBuffer());
      break;
    }
    p += box.length;
  }
  check(movie && !one(movie, 'mvex'));
  const track = children(movie, 'trak').find(t =>
    one(one(t, 'mdia'), 'hdlr').getUint32(8) === 0x76696465);
  const media = one(track, 'mdia');
  const scale = timescale(one(media, 'mdhd'));
  const table = one(one(media, 'minf'), 'stbl');
  const sync = one(table, 'stss');
  const timing = one(table, 'stts');
  const offsets = one(table, 'ctts');
  const edits = one(track, 'edts');
  const list = edits && one(edits, 'elst');
  let shift = 0;
  if (list) {
    const wide = list.getUint8(0);
    const count = list.getUint32(4);
    check(count === 1 || count === 2);
    for (let i = 0; i < count; i++) {
      const p = 8 + i * (wide ? 20 : 12);
      const start = wide ? Number(list.getBigInt64(p + 8)) : list.getInt32(p + 4);
      check(list.getInt32(p + (wide ? 16 : 8)) === 65536);
      if (i < count - 1) {
        check(start === -1);
        const duration = wide ? Number(list.getBigUint64(p)) : list.getUint32(p);
        shift += duration / timescale(one(movie, 'mvhd'));
      } else {
        check(start >= 0);
        shift -= start / scale;
      }
    }
  }
  const times = [];
  let sample = 1, dts = 0, key = 0, offsetRow = 0, offsetEnd = 0, offset = 0;
  const keyCount = sync ? sync.getUint32(4) : Infinity;
  check(scale > 0);
  for (let i = 0; i < timing.getUint32(4); i++) {
    const count = timing.getUint32(8 + 8*i);
    const delta = timing.getUint32(12 + 8*i);
    check(sample + count <= 10000001);
    for (let j = 0; j < count; j++, sample++, dts += delta) {
      if (key >= keyCount || (sync && sample !== sync.getUint32(8 + key*4))) continue;
      while (offsets && offsetEnd < sample) {
        check(offsetRow < offsets.getUint32(4));
        const p = 8 + offsetRow++ * 8;
        offsetEnd += offsets.getUint32(p);
        offset = offsets.getUint8(0) ? offsets.getInt32(p + 4) : offsets.getUint32(p + 4);
      }
      const t = (dts + offset) / scale + shift;
      if (t >= -1e-6) times.push(Math.max(0, t));
      key++;
    }
  }
  check(times.length && (!sync || key === keyCount));
  return times.sort((a, b) => a - b);
}

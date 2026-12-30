// Sample native-resolution patches so downscaling doesn't hide noise or blur.
function patchFeatures(pixels) {
  const grey = new Float32Array(48 * 48);
  for (let i = 0; i < grey.length; i++) {
    grey[i] = .299 * pixels[4*i] + .587 * pixels[4*i+1] + .114 * pixels[4*i+2];
  }
  const features = [];
  for (const step of [1, 2, 4, 8]) {
    let sum = 0, squares = 0, peak = 0;
    for (let y = 8; y < 40; y++) {
      for (let x = 8; x < 40; x++) {
        const i = 48*y + x;
        const dx = Math.abs(grey[i] - grey[i + step]);
        const dy = Math.abs(grey[i] - grey[i + 48*step]);
        sum += dx + dy;
        squares += dx*dx + dy*dy;
        peak = Math.max(peak, dx, dy);
      }
    }
    features.push(sum/2048, Math.sqrt(squares/2048), peak);
  }
  // Skip flat backgrounds that provide little evidence of focus.
  return features[11] < 30 ? null : features.map(Math.log1p);
}

function predictPatch(features) {
  const {mean, scale, layers} = qualityModel;
  let values = features.map((x, i) => (x - mean[i]) / scale[i]);
  for (const [index, [weights, bias]] of layers.entries()) {
    const next = bias.slice();
    for (let i = 0; i < values.length; i++) {
      for (let j = 0; j < next.length; j++) next[j] += values[i] * weights[i][j];
    }
    values = index === layers.length - 1 ? next : next.map(x => Math.max(0, x));
  }
  const max = Math.max(...values);
  const exp = values.map(x => Math.exp(x - max));
  const total = exp.reduce((a, b) => a + b);
  return exp.map(x => x / total);
}

function createQualityScanner() {
  const canvas = document.createElement('canvas');
  canvas.width = 48 * 4;
  canvas.height = 48 * 3;
  const ctx = canvas.getContext('2d', {willReadFrequently: true});
  return video => {
    const w = video.videoWidth, h = video.videoHeight;
    if (w < 48 || h < 48) return null;
    for (let i = 0; i < 12; i++) {
      const x = Math.round((w - 48) * (i % 4 + .5) / 4);
      const y = Math.round((h - 48) * (Math.floor(i / 4) + .5) / 3);
      ctx.drawImage(video, x, y, 48, 48, i % 4 * 48, Math.floor(i / 4) * 48, 48, 48);
    }
    const scores = [];
    for (let i = 0; i < 12; i++) {
      const patch = ctx.getImageData(i % 4 * 48, Math.floor(i / 4) * 48, 48, 48);
      const features = patchFeatures(patch.data);
      if (features) scores.push(predictPatch(features));
    }
    if (scores.length < 4) return null;
    for (const [index, reason] of [[1, 'soft'], [2, 'noise']]) {
      const votes = scores.filter(score => score[index] >= .9).length;
      if (votes / scores.length > .5) return {reason, confidence: votes / scores.length};
    }
    return null;
  };
}

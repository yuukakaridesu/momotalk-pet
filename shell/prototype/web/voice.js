// Shared 16kHz mono PCM WAV recorder for local SenseVoice-Small ASR (/api/asr).
// Works in Electron without needing native PyAudio / ffmpeg.
(function () {
  function encodeWav16k(chunks, srcRate) {
    let total = 0;
    for (let i = 0; i < chunks.length; i++) total += chunks[i].length;
    const merged = new Float32Array(total);
    let off = 0;
    for (let i = 0; i < chunks.length; i++) {
      merged.set(chunks[i], off);
      off += chunks[i].length;
    }

    const dstRate = 16000;
    let pcm;
    if (srcRate === dstRate) {
      pcm = merged;
    } else {
      const ratio = srcRate / dstRate;
      const outLen = Math.max(1, Math.floor(merged.length / ratio));
      pcm = new Float32Array(outLen);
      for (let i = 0; i < outLen; i++) {
        const idx = i * ratio;
        const lo = Math.floor(idx);
        const hi = Math.min(merged.length - 1, lo + 1);
        const frac = idx - lo;
        pcm[i] = merged[lo] * (1 - frac) + merged[hi] * frac;
      }
    }

    const buf = new ArrayBuffer(44 + pcm.length * 2);
    const view = new DataView(buf);
    const str = (o, s) => { for (let i = 0; i < s.length; i++) view.setUint8(o + i, s.charCodeAt(i)); };
    str(0, 'RIFF');
    view.setUint32(4, 36 + pcm.length * 2, true);
    str(8, 'WAVE');
    str(12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, dstRate, true);
    view.setUint32(28, dstRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    str(36, 'data');
    view.setUint32(40, pcm.length * 2, true);

    let p = 44;
    for (let i = 0; i < pcm.length; i++) {
      const s = Math.max(-1, Math.min(1, pcm[i]));
      view.setInt16(p, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      p += 2;
    }
    return new Blob([buf], { type: 'audio/wav' });
  }

  let recording = false;
  let stream = null;
  let ctx = null;
  let source = null;
  let proc = null;
  let chunks = [];
  let srcRate = 48000;

  async function start() {
    if (recording) return false;
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    const AC = window.AudioContext || window.webkitAudioContext;
    ctx = new AC();
    srcRate = ctx.sampleRate || 48000;
    source = ctx.createMediaStreamSource(stream);
    proc = ctx.createScriptProcessor(4096, 1, 1);
    chunks = [];
    proc.onaudioprocess = (ev) => {
      if (!recording) return;
      const input = ev.inputBuffer.getChannelData(0);
      chunks.push(new Float32Array(input));
    };
    source.connect(proc);
    proc.connect(ctx.destination);
    recording = true;
    return true;
  }

  async function stopAndTranscribe() {
    if (!recording) return { ok: false, text: '' };
    recording = false;
    try { if (proc) proc.disconnect(); } catch (e) {}
    try { if (source) source.disconnect(); } catch (e) {}
    try { if (stream) stream.getTracks().forEach((t) => t.stop()); } catch (e) {}
    try { if (ctx) await ctx.close(); } catch (e) {}
    proc = null; source = null; stream = null; ctx = null;

    const blob = encodeWav16k(chunks, srcRate);
    chunks = [];
    const r = await fetch('/api/asr', {
      method: 'POST',
      headers: { 'Content-Type': 'audio/wav' },
      body: blob,
    });
    return r.json();
  }

  window.YuukaVoice = {
    isRecording: () => recording,
    start,
    stopAndTranscribe,
  };
})();

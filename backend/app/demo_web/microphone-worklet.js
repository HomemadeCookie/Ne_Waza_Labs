class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.targetRate = 16000;
    this.step = sampleRate / this.targetRate;
    this.cursor = 0;
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel || channel.length === 0) {
      return true;
    }
    const samples = [];
    while (this.cursor < channel.length) {
      const index = Math.floor(this.cursor);
      const raw = Math.max(-1, Math.min(1, channel[index]));
      const scaled = raw < 0 ? raw * 0x8000 : raw * 0x7fff;
      samples.push(scaled | 0);
      this.cursor += this.step;
    }
    this.cursor -= channel.length;
    if (samples.length > 0) {
      const pcm = new Int16Array(samples);
      this.port.postMessage(pcm.buffer, [pcm.buffer]);
    }
    return true;
  }
}

registerProcessor("pcm-capture", PcmCaptureProcessor);

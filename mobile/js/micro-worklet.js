/** Le micro du mode direct : des trames de PCM 16 bits, 16 kHz (la fréquence de l'AudioContext), vers le backend. */
class Micro extends AudioWorkletProcessor {
  constructor() {
    super();
    this.tampon = new Int16Array(512);
    this.n = 0;
  }

  /** @param {Float32Array[][]} entrees */
  process(entrees) {
    const canal = entrees[0]?.[0];
    if (!canal) return true;
    for (const x of canal) {
      this.tampon[this.n++] = Math.max(-1, Math.min(1, x)) * 32767;
      if (this.n === this.tampon.length) {
        this.port.postMessage(this.tampon.slice().buffer);
        this.n = 0;
      }
    }
    return true;
  }
}

registerProcessor("hermes-micro", Micro);

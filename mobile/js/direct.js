// @ts-check
/**
 * La conversation directe : le micro part en continu vers `/voice/ecoute?mode=direct`, la voix de Jarvis revient. Le téléphone ne
 * décide rien : le backend détecte la parole et demande de `couper`.
 *
 * Le son voyage en Opus quand le navigateur sait le coder (14 fois moins de données, 2026-12-27), en PCM sinon. Une coupure du réseau
 * ne ferme plus la conversation : le micro reste ouvert, ce qui se dit pendant la coupure attend, et part au retour.
 */
import { V1_WS } from "./noyau.js";

const ENTREE_HZ = 16000;
const SORTIE_HZ = 24000;
const OPUS_HZ = 48000;
const RIEN = { graves: 0, medium: 0, aigus: 0, parle: false };
/** Le temps laissé au réseau pour revenir, et la parole gardée pendant ce temps. */
export const REPRISE_MS = 90_000;
const GARDE_S = 12;
const PAUSES_MS = [200, 800, 1500, 3000, 5000];
/** Un lien mort ne prévient pas toujours : sans réponse à une question en six secondes, on rebranche. */
const PING_MS = 3000;
const MUET_MS = 6000;

/** Le navigateur sait-il coder et décoder l'Opus en continu ? */
async function saitOpus() {
  try {
    if (typeof AudioEncoder === "undefined" || typeof AudioDecoder === "undefined") return false;
    const [e, d] = await Promise.all([AudioEncoder.isConfigSupported(REGLAGE_CODEUR), AudioDecoder.isConfigSupported(REGLAGE_DECODEUR)]);
    return !!e.supported && !!d.supported;
  } catch { return false; }
}
const REGLAGE_CODEUR = { codec: "opus", sampleRate: ENTREE_HZ, numberOfChannels: 1, bitrate: 24000, opus: { frameDuration: 40000 } };
const REGLAGE_DECODEUR = { codec: "opus", sampleRate: OPUS_HZ, numberOfChannels: 1 };

export class ConversationDirecte {
  /**
   * @param {{ jeton(): Promise<string>, voix: string, session(): string,
   *   surEvenement(e: any): void, surFermeture(): void }} o
   */
  constructor(o) {
    this.o = o;
    /** @type {WebSocket | null} */
    this.ws = null;
    /** @type {MediaStream | null} */
    this.flux = null;
    /** @type {AudioContext | null} */
    this.entree = null;
    /** @type {AudioContext | null} */
    this.sortie = null;
    this.muet = false;
    this.finLecture = 0;
    /** @type {Set<AudioBufferSourceNode>} */
    this.sources = new Set();
    /** Micro coupé sans fermer la conversation : la voix de Jarvis continue. */
    this.sourdine = false;
    /** @type {AnalyserNode | null} */
    this.oreilleSortie = null;
    /** @type {AnalyserNode | null} */
    this.oreilleEntree = null;
    this.spectre = new Uint8Array(1024);
    this.opus = false;
    /** @type {any} */
    this.codeur = null;
    /** @type {any} */
    this.decodeur = null;
    this.horodatage = 0;
    this.ferme = false;
    /** Ce qui s'est dit pendant une coupure. @type {ArrayBuffer[]} */
    this.attente = [];
    /** @type {ReturnType<typeof setInterval> | null} */
    this.pouls = null;
    /** L'instant de la question restée sans réponse, ou 0. */
    this.question = 0;
    this.auRetour = () => { if (this.ws) this.sonder(); };
  }

  /** Le niveau de ce qui s'entend vraiment : la voix de Jarvis si elle joue, sinon celle de l'opérateur.
   *  Rien d'estimé : le spectre vient de l'audio. */
  niveau() {
    const joue = this.sources.size > 0;
    const oreille = joue ? this.oreilleSortie : (this.sourdine ? null : this.oreilleEntree);
    if (!oreille) return RIEN;
    oreille.getByteFrequencyData(this.spectre);
    const pas = oreille.context.sampleRate / oreille.fftSize;
    const part = (/** @type {number} */ de, /** @type {number} */ a) => {
      const i = Math.ceil(de / pas), j = Math.min(Math.floor(a / pas), oreille.frequencyBinCount - 1);
      let somme = 0;
      for (let k = i; k <= j; k++) somme += /** @type {number} */ (this.spectre[k]);
      return somme / ((j - i + 1) * 255);
    };
    const gain = joue ? 1 : .55;
    return { graves: Math.min(part(80, 320) * 1.5 * gain, 1), medium: Math.min(part(320, 1600) * 2.4 * gain, 1),
      aigus: Math.min(part(1600, 6000) * 3.4 * gain, 1), parle: joue };
  }

  /** Après un geste de l'opérateur : l'AudioContext et le micro l'exigent. Rend quand le serveur a répondu. */
  async ouvrir() {
    this.flux = await navigator.mediaDevices.getUserMedia({ audio: {
      channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    this.opus = await saitOpus();
    // À 48 kHz, la fréquence de sortie de l'Opus : rééchantillonnée trame par trame, la voix claquerait toutes les 60 ms.
    this.sortie = new AudioContext({ sampleRate: this.opus ? OPUS_HZ : SORTIE_HZ });
    await this.sortie.resume();
    this.oreilleSortie = new AnalyserNode(this.sortie, { fftSize: 1024, smoothingTimeConstant: .35, minDecibels: -72, maxDecibels: -12 });
    this.oreilleSortie.connect(this.sortie.destination);
    this.entree = new AudioContext({ sampleRate: ENTREE_HZ });
    await this.entree.audioWorklet.addModule("/mobile/js/micro-worklet.js");
    if (this.opus) this.preparerOpus();
    await this.brancher(false);
    const noeud = new AudioWorkletNode(this.entree, "hermes-micro");
    noeud.port.onmessage = (m) => { if (!this.sourdine) this.monter(m.data); };
    const micro = this.entree.createMediaStreamSource(this.flux);
    micro.connect(noeud);
    this.oreilleEntree = new AnalyserNode(this.entree, { fftSize: 512, smoothingTimeConstant: .5, minDecibels: -72, maxDecibels: -12 });
    micro.connect(this.oreilleEntree);
    this.pouls = setInterval(() => this.sonder(), PING_MS);
    addEventListener("online", this.auRetour);
  }

  preparerOpus() {
    this.codeur = new AudioEncoder({
      output: (/** @type {any} */ c) => { const b = new ArrayBuffer(c.byteLength); c.copyTo(b); this.partir(b); },
      error: () => {},
    });
    this.codeur.configure(REGLAGE_CODEUR);
    this.decodeur = new AudioDecoder({ output: (/** @type {any} */ f) => {
      const x = new Float32Array(f.numberOfFrames);
      f.copyTo(x, { planeIndex: 0, format: "f32-planar" });
      const hz = f.sampleRate;
      f.close();
      this.programmer(x, hz);
    }, error: () => {} });
    this.decodeur.configure(REGLAGE_DECODEUR);
  }

  /** Ouvre le canal. `reprise` : le serveur retrouve la conversation sans refaire le point.
   *  @param {boolean} reprise */
  async brancher(reprise) {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const requete = new URLSearchParams({ mode: "direct", voix: this.o.voix, session: this.o.session() });
    if (this.opus) requete.set("son", "opus");
    if (reprise) requete.set("reprise", "1");
    // Le jeton voyage en sous-protocole, pas dans l'URL (backend/mobile/garde.py).
    const jeton = await this.o.jeton();
    if (this.ferme) return;
    const ws = new WebSocket(`${proto}//${location.host}${V1_WS}/voice/ecoute?${requete}`, ["hermes", `bearer.${jeton}`]);
    ws.binaryType = "arraybuffer";
    await new Promise((ok, ko) => {
      const limite = setTimeout(() => { ws.close(); ko(new Error("délai dépassé")); }, 8000);
      ws.onopen = () => { clearTimeout(limite); ok(undefined); };
      ws.onerror = ws.onclose = () => { clearTimeout(limite); ko(new Error("liaison refusée")); };
    });
    if (this.ferme) return ws.close();
    this.ws = ws;
    this.question = 0;
    ws.onerror = null;
    ws.onmessage = (m) => {
      this.question = 0;
      if (typeof m.data !== "string") return this.jouer(m.data);
      const e = JSON.parse(m.data);
      if (e.type !== "pong") this.o.surEvenement(e);
    };
    ws.onclose = () => { if (this.ws === ws) void this.reprendre(); };
    for (const b of this.attente.splice(0)) ws.send(b);
  }

  /** Le lien est tombé : on rebranche, micro ouvert, jusqu'à `REPRISE_MS`. */
  async reprendre() {
    this.ws = null;
    if (this.ferme) return;
    this.o.surEvenement({ type: "reconnexion" });
    const fin = Date.now() + REPRISE_MS;
    for (let i = 0; Date.now() < fin && !this.ferme; i++) {
      await new Promise((ok) => setTimeout(ok, PAUSES_MS[Math.min(i, PAUSES_MS.length - 1)]));
      if (this.ferme) return;
      try { return await this.brancher(true); } catch { /* le réseau n'est pas revenu */ }
    }
    this.fermer();
  }

  sonder() {
    const ws = this.ws;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    if (this.question && Date.now() - this.question > MUET_MS) {
      ws.onclose = null;
      ws.close();
      void this.reprendre();
      return;
    }
    if (!this.question) {
      this.question = Date.now();
      ws.send('{"type":"ping"}');
    }
  }

  /** Une trame du micro, PCM 16 bits. @param {ArrayBuffer} pcm */
  monter(pcm) {
    if (!this.codeur) return this.partir(pcm);
    const x = new Int16Array(pcm);
    const son = new AudioData({ format: "s16", sampleRate: ENTREE_HZ, numberOfFrames: x.length, numberOfChannels: 1,
      timestamp: this.horodatage, data: x });
    this.horodatage += Math.round(x.length * 1e6 / ENTREE_HZ);
    this.codeur.encode(son);
    son.close();
  }

  /** @param {ArrayBuffer} trame */
  partir(trame) {
    if (this.ws?.readyState === WebSocket.OPEN) return this.ws.send(trame);
    this.attente.push(trame);
    const parSeconde = this.opus ? 25 : ENTREE_HZ / 512;
    if (this.attente.length > GARDE_S * parSeconde) this.attente.shift();
  }

  /** @param {ArrayBuffer} tampon */
  jouer(tampon) {
    if (!this.sortie || this.muet) return;
    if (this.decodeur) {
      this.decodeur.decode(new EncodedAudioChunk({ type: "key", timestamp: 0, data: tampon }));
      return;
    }
    this.programmer(Float32Array.from(new Int16Array(tampon), (x) => x / 32768), SORTIE_HZ);
  }

  /** @param {Float32Array} son @param {number} hz */
  programmer(son, hz) {
    const ctx = this.sortie;
    if (!ctx || this.muet || !son.length) return;
    const audio = ctx.createBuffer(1, son.length, hz);
    audio.getChannelData(0).set(son);
    const source = ctx.createBufferSource();
    source.buffer = audio;
    source.connect(this.oreilleSortie ?? ctx.destination);
    source.onended = () => this.sources.delete(source);
    this.finLecture = Math.max(ctx.currentTime + 0.02, this.finLecture);
    source.start(this.finLecture);
    this.finLecture += audio.duration;
    this.sources.add(source);
  }

  /** Ce qui attend dans le tampon du téléphone se tait aussi, décodage en cours compris. */
  couper() {
    if (this.decodeur?.state === "configured") {
      this.decodeur.reset();
      this.decodeur.configure(REGLAGE_DECODEUR);
    }
    for (const s of this.sources) { try { s.stop(); } catch { /* déjà fini */ } }
    this.sources.clear();
    this.finLecture = 0;
  }

  /** @param {Record<string, unknown>} commande */
  envoyer(commande) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(commande));
  }

  fermer() {
    if (this.ferme) return;
    this.ferme = true;
    const ws = this.ws;
    this.ws = null;
    if (this.pouls) clearInterval(this.pouls);
    removeEventListener("online", this.auRetour);
    this.couper();
    if (ws) ws.onclose = null;
    ws?.close();
    for (const c of [this.codeur, this.decodeur]) { try { c?.close(); } catch { /* déjà fermé */ } }
    this.codeur = this.decodeur = null;
    this.attente = [];
    this.flux?.getTracks().forEach((t) => t.stop());
    void this.entree?.close().catch(() => {});
    void this.sortie?.close().catch(() => {});
    this.flux = this.entree = this.sortie = null;
    this.oreilleSortie = this.oreilleEntree = null;
    this.o.surFermeture();
  }
}

/** Le contexte d'un AudioWorklet n'est pas celui d'une page : TypeScript ne le connaît pas sans ces trois noms. */
declare abstract class AudioWorkletProcessor {
  readonly port: MessagePort;
  constructor(options?: unknown);
  abstract process(entrees: Float32Array[][], sorties: Float32Array[][], reglages: Record<string, Float32Array>): boolean;
}
declare function registerProcessor(nom: string, classe: new () => AudioWorkletProcessor): void;

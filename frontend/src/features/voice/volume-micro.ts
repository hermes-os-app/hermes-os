/** Le volume entendu par le micro, de 0 à 1, relevé sur les blocs déjà envoyés au serveur : aucune analyse de plus. */
let volume = 0, quand = 0;

export function noterVolume(bloc: ArrayBuffer): void {
  const sons = new Int16Array(bloc);
  let somme = 0;
  for (let i = 0; i < sons.length; i += 4) somme += sons[i] * sons[i];
  const force = Math.sqrt(somme / Math.max(1, Math.ceil(sons.length / 4))) / 32768;
  // Une voix posée tient vers 0,05 : la racine l'étale sur la hauteur de l'onde sans écraser les murmures.
  volume = Math.min(1, Math.sqrt(force * 4));
  quand = Date.now();
}

/** Zéro dès que le micro ne parle plus : l'onde ne prolonge pas un son disparu. */
export function volumeMicro(): number {
  return Date.now() - quand < 400 ? volume : 0;
}

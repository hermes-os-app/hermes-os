/**
 * Cadence calée sur l'écran. Un seuil en millisecondes tombe entre deux images à 144 Hz et fait alterner 2 et 3 images par pas :
 * une saccade régulière. Ici, une image dessinée toutes les k images de l'écran, et un pas de temps d'exactement k périodes.
 */
export function cadence(dessine, voulue) {
  let id = 0, av = 0, periode = 1 / 60, reste = 0; const d = [];
  const tour = m => {
    id = requestAnimationFrame(tour); const e = (m - av) / 1000; av = m;
    if (document.hidden || e > .25 || e <= 0) { reste = 0; return; }
    if (e < .04) { d.push(e); if (d.length > 31) d.shift(); periode = d.slice().sort((a, b) => a - b)[d.length >> 1]; }
    const k = Math.max(1, Math.round(1 / (periode * voulue()) - .1)); reste += Math.max(1, Math.round(e / periode));
    if (reste < k) return; const n = reste; reste = 0; dessine(Math.min(1 / 24, n * periode), n > k);
  };
  id = requestAnimationFrame(tour); return () => cancelAnimationFrame(id);
}

/** Prépare une forme à la fois pendant les temps morts : la première « Forge » ne doit pas geler l'écran. */
export function prepare(n, libre) {
  let mort = false; const plus = window.requestIdleCallback ? f => requestIdleCallback(f) : f => setTimeout(f, 60);
  const suite = () => { if (mort) return; if (!libre()) return void setTimeout(suite, 700); if (n.avance()) setTimeout(() => plus(suite), 250); };
  setTimeout(suite, 1500); return () => { mort = true; };
}

/** Réglage selon l'appareil : même figure, moins de braises et de pixels là où l'écran est petit. */
export function reglage(petit, logiciel) {
  return { cote: logiciel ? 112 : petit ? 224 : 320, bloom: !logiciel, px: logiciel ? .6 : Math.min(devicePixelRatio, petit ? 1.5 : 2) };
}

/** Toile juste assez grande pour la figure : le reste de l'écran est noir et coûterait autant à dessiner. */
export function cadre(L, H) { return L > H * 1.25 ? [Math.round(H * 1.25), H] : H > L * 1.35 ? [L, Math.round(L * 1.35)] : [L, H]; }

export function carte() {
  const g = document.createElement("canvas").getContext("webgl2"); if (!g) return null;
  const x = g.getExtension("WEBGL_debug_renderer_info"), puce = x ? g.getParameter(x.UNMASKED_RENDERER_WEBGL) : ""; g.getExtension("WEBGL_lose_context")?.loseContext();
  return { puce, logiciel: /swiftshader|llvmpipe|software/i.test(puce) };
}

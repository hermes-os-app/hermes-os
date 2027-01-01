// Moteur de l'Atelier en 3D : la forge d'Héphaïstos (Iliade XVIII, 368-617).
//
// Ce que la scène montre est l'occupation RÉELLE des six postes (`maj`) : un trépied à roues d'or par travail, qui roule d'un poste
// à l'autre quand l'état persisté change, jamais pour un travail qui n'existe pas. La posture du dieu dit l'état d'ensemble : il
// frappe quand un travail avance, tend une flamme en regardant l'opérateur quand un accord est attendu, baisse la tête quand tout
// ce qui reste est bloqué. Un travail décidé quitte la forge en étoile.
//
// Rendu : 2,7 ms par image en 1500 × 950 (RX 6800), 30 images/s par défaut, aucune image hors écran, tampons rendus après 20 s de
// veille. Les titres saisis par l'opérateur passent par `textContent`, jamais par `innerHTML`.
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { THREE, V, U, QUAL, lueurs, rnd } from "./kit.js";
import { forge } from "./forge.js";

export const PALIERS = {
  standard: { msaa: 4, bloom: true, prMax: 1.75, densite: 1 },
  frugal: { msaa: 0, bloom: false, prMax: 1, densite: 0.5 },
};
const VEILLE_MS = 20000;
/** Au-delà, un poste garde ses quatre travaux qui comptent le plus ; son étiquette donne le vrai total. */
const PAR_POSTE = 4;
const SORTIE_S = 2.6;
const etatDe = (t) => (t.bloque ? "bloque" : t.attente ? "attente" : t.enCours ? "cours" : "repos");
const POIDS = { attente: 0, cours: 1, bloque: 2, repos: 3 };

function ciel(scene) {
  const o = lueurs(700);
  o.debut();
  for (let i = 0; i < 700; i++) {
    const a = rnd() * 6.283, y = rnd() * 2 - 1, q = Math.sqrt(1 - y * y), k = 0.1 + 0.5 * rnd() ** 6;
    o.pose(Math.cos(a) * q * 34, y * 34, Math.sin(a) * q * 34, k, k * 0.86, k * 0.72, 5 + 8 * rnd() ** 4);
  }
  o.fin();
  scene.add(o);
}

export function creerForge(canvas, hote, options) {
  const opt = { fps: 30, qualite: "standard", mouvementReduit: false, ...options };
  let cfg = PALIERS[opt.qualite] ?? PALIERS.standard;
  const taille = { w: Math.max(1, hote.clientWidth), h: Math.max(1, hote.clientHeight) };
  QUAL.d = Math.min(cfg.densite, Math.min(window.innerWidth, window.innerHeight) < 600 ? 0.55 : 1);

  const rendu = new THREE.WebGLRenderer({ canvas, antialias: false, powerPreference: "low-power" });
  rendu.setClearColor(0x010101);
  rendu.toneMapping = THREE.ACESFilmicToneMapping;
  rendu.toneMappingExposure = 1.12;
  const scene = new THREE.Scene();
  ciel(scene);
  const S = forge(scene);
  U.uFeu.value.copy(S.feu);
  for (const o of [U.uO1, U.uO2]) o.value.set(0, 0, 99, 0);
  const camera = new THREE.PerspectiveCamera(36, 1, 0.1, 80);
  const ctrl = new OrbitControls(camera, canvas);
  Object.assign(ctrl, { enableDamping: !opt.mouvementReduit, dampingFactor: 0.06, enablePan: false, rotateSpeed: 0.55, zoomSpeed: 0.7,
    minDistance: 4, maxDistance: 24, minPolarAngle: 0.5, maxPolarAngle: 1.5 });

  // — Tampons plein écran : créés à la première image, rendus en veille —
  let comp = null;
  function liberer() {
    if (!comp) return;
    for (const p of comp.passes) p.dispose?.();
    comp.dispose();
    comp = null;
  }
  function composer() {
    comp = new EffectComposer(rendu, new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType, samples: cfg.msaa }));
    comp.addPass(new RenderPass(scene, camera));
    if (cfg.bloom) comp.addPass(new UnrealBloomPass(new THREE.Vector2(256, 256), 0.55, 0.62, 0.62));
    const sortie = new OutputPass();
    // La dernière passe écrit à l'écran : sans cet échange inutile, le second grand tampon lissé n'est jamais alloué.
    sortie.needsSwap = false;
    comp.addPass(sortie);
    comp.setPixelRatio(rendu.getPixelRatio());
    comp.setSize(taille.w, taille.h);
  }
  function mesurer() {
    rendu.setPixelRatio(Math.min(window.devicePixelRatio || 1, cfg.prMax));
    rendu.setSize(taille.w, taille.h, false);
    camera.aspect = taille.w / taille.h;
    camera.fov = camera.aspect < 0.9 ? 50 : 36;
    camera.updateProjectionMatrix();
    U.uH.value = taille.h * (camera.aspect < 0.9 ? 1.05 : 1);
    U.uPx.value = rendu.getPixelRatio();
    comp?.setPixelRatio(rendu.getPixelRatio());
    comp?.setSize(taille.w, taille.h);
  }

  // — Étiquettes —
  const couche = document.createElement("div");
  couche.className = "forge-etiquettes";
  hote.append(couche);
  const etiquettes = Array.from({ length: 6 }, () => {
    const l = document.createElement("div");
    l.className = "forge-lab";
    const b = document.createElement("b"), i = document.createElement("i");
    l.append(b, i);
    couche.append(l);
    return { l, b, i };
  });
  const tags = new Map();
  const v3 = new THREE.Vector3();
  /** La taille d'une étiquette ne se relit que si son texte ou l'écran change : la relire à chaque image recalculait toute la page. */
  const tailles = new WeakMap();
  const mesure = (el) => {
    const cle = `${el.textContent}|${el.className}|${taille.w}`;
    let m = tailles.get(el);
    if (m?.cle !== cle || !m.w) tailles.set(el, (m = { cle, w: el.offsetWidth, h: el.offsetHeight }));
    return m;
  };
  const montrer = (el, oui) => { const d = oui ? "" : "none"; if (el.style.display !== d) el.style.display = d; };
  const projeter = (point, el, dy = 0) => {
    v3.copy(point).project(camera);
    montrer(el, v3.z <= 1);
    if (v3.z > 1) return null;
    // Un poste sorti du cadre emmène son nom : retenu au bord, il désignait un endroit vide (« Réception », 2026-12-26).
    if (Math.abs(v3.x) > 1.02 || Math.abs(v3.y) > 1.02) { montrer(el, false); return null; }
    const { w, h } = mesure(el), m = w / 2 + 4;
    return { el, x: Math.max(m, Math.min(taille.w - m, (v3.x * 0.5 + 0.5) * taille.w)), y: Math.max(h + 2, Math.min(taille.h - 3, (-v3.y * 0.5 + 0.5) * taille.h + dy)), w, h };
  };
  /** Deux noms au même endroit ne se lisent plus : on pousse vers le haut, de bas en haut. */
  function placerEtiquettes(liste) {
    const pris = [];
    for (const m of liste.sort((a, b) => b.y - a.y)) {
      let y = m.y;
      for (let essai = 0; essai < 14; essai++) {
        const gene = pris.find((o) => Math.abs(o.x - m.x) < (o.w + m.w) / 2 && y > o.y - o.h && y - m.h < o.y);
        if (!gene) break;
        y = gene.y - gene.h - 2;
      }
      pris.push({ ...m, y });
      m.el.style.transform = `translate(${m.x}px, ${y}px) translate(-50%, -100%)`;
    }
  }

  // — Travaux : état réel → trépieds —
  let postes = [];
  const travaux = new Map();
  let initialise = false;
  function maj(nouveaux) {
    postes = nouveaux;
    const vus = new Set();
    nouveaux.forEach((p, i) => {
      if (etiquettes[i]) etiquettes[i].b.textContent = p.label;
      const choisis = [...p.travaux].sort((a, b) => POIDS[etatDe(a)] - POIDS[etatDe(b)]).slice(0, PAR_POSTE);
      choisis.forEach((t, rang) => {
        vus.add(t.id);
        let j = travaux.get(t.id);
        // Au premier relevé, un travail est déjà à son poste ; celui qui arrive ensuite entre par la porte.
        if (!j) travaux.set(t.id, (j = { id: t.id, u: initialise ? 0 : i, sort: 0 }));
        Object.assign(j, { titre: t.titre, e: i, etat: etatDe(t), ancien: !!t.ancien, rang, freres: choisis.length, part: false, sort: 0 });
      });
    });
    const connus = new Set(nouveaux.flatMap((p) => p.travaux.map((t) => t.id)));
    for (const [id, j] of travaux) {
      if (vus.has(id) || j.part) continue;
      // Encore là mais hors des quatre montrés : il s'efface. Parti de la chaîne depuis la décision : son étoile monte.
      if (connus.has(id)) { travaux.delete(id); continue; }
      j.part = true;
      j.etoile = j.e === 5 && j.etat !== "bloque";
      j.etat = j.etoile ? "cours" : "repos";
    }
    for (const [id, el] of tags) if (!travaux.has(id)) { el.remove(); tags.delete(id); }
    initialise = true;
    nouvelleImage();
  }

  // — Caméra —
  const C = S.camera;
  let suivi = null, manuel = false, transition = null, t = 0, tCam = 0;
  const recul = () => (camera.aspect < 0.9 ? 1.22 : Math.max(1, Math.min(1.45, 1.5 / camera.aspect)));
  function pointDeVue(sortie) {
    const k = opt.mouvementReduit ? 1 : Math.min(1, tCam / 4.2), e = 1 - (1 - k) ** 3;
    const a = (1 - e) * -1.1 + (opt.mouvementReduit ? 0 : Math.sin(tCam * 0.11) * 0.3 * e), d = (0.42 + 0.58 * e) * recul(), z = C.pos.z - C.cible.z, y = C.pos.y - C.cible.y;
    return sortie.set(Math.sin(a) * z * d, y * d * (0.35 + 0.65 * e) + Math.sin(tCam * 0.17) * 0.35 * e, Math.cos(a) * z * d).add(C.cible);
  }
  function suivre(id) { suivi = id; if (!id && !manuel) transition = { t: 0, de: camera.position.clone(), deCible: ctrl.target.clone() }; nouvelleImage(); }
  function vueEnsemble() { suivi = null; manuel = false; tCam = Math.max(tCam, 4.2); transition = { t: 0, de: camera.position.clone(), deCible: ctrl.target.clone() }; nouvelleImage(); }
  const but = new THREE.Vector3();
  function cadrer(dt) {
    const j = suivi && travaux.get(suivi);
    if (j?.tete) {
      const k = opt.mouvementReduit ? 1 : 1 - Math.exp(-dt * 2.2);
      ctrl.target.lerp(but.copy(j.tete).setY(1.1), k);
      if (!manuel) camera.position.lerp(but.set(j.tete.x * 1.9, 2.6, j.tete.z * 1.9 + 3.4), k);
    } else if (transition) {
      transition.t = opt.mouvementReduit ? 1 : Math.min(1, transition.t + dt / 1.2);
      const u = transition.t * transition.t * (3 - 2 * transition.t);
      camera.position.lerpVectors(transition.de, pointDeVue(but), u);
      ctrl.target.lerpVectors(transition.deCible, C.cible, u);
      if (transition.t >= 1) transition = null;
    } else if (!manuel) {
      pointDeVue(camera.position);
      ctrl.target.copy(C.cible);
    }
    ctrl.update();
  }

  // — Une image —
  const ecrire = (el, texte) => { if (el.textContent !== texte) el.textContent = texte; };
  const classer = (el, c) => { if (el.className !== c) el.className = c; };
  const MOT = { attente: "attend ton accord", cours: "en cours", bloque: "bloqué", repos: "en pause" };
  function avancer(dt) {
    t += dt;
    U.uT.value = t;
    for (const [id, j] of travaux) {
      j.u += Math.sign(j.e - j.u) * Math.min(Math.abs(j.e - j.u), dt * 0.42);
      if (j.part && (j.sort += dt / SORTIE_S) >= 1) { travaux.delete(id); tags.get(id)?.remove(); tags.delete(id); }
    }
    const liste = [...travaux.values()];
    const occ = etiquettes.map((_, i) => {
      const l = liste.filter((j) => !j.part && Math.round(j.u) === i);
      return { n: l.length, cours: l.some((j) => j.etat === "cours"), attente: l.some((j) => j.etat === "attente"), bloque: l.some((j) => j.etat === "bloque") };
    });
    const f = S.maj(liste, occ, t, dt, camera.position);
    U.uFeuF.value = 0.3 + 0.55 * f + 0.05 * Math.sin(t * 7.3) * Math.sin(t * 3.1);
    return liste;
  }
  let demandee = false;
  function image(dt) {
    demandee = false;
    if (!comp) composer();
    let liste;
    // Mouvement réduit : la pose de l'état présent, atteinte d'un coup, sans la montrer bouger.
    if (opt.mouvementReduit) for (let k = 0; k < 40; k++) { t = 0.55; liste = avancer(0.1); }
    else { tCam += dt; liste = avancer(dt); }
    cadrer(dt);
    const s = opt.mouvementReduit ? 0 : S.secousse() * 0.02, ax = Math.sin(t * 71) * s, ay = Math.cos(t * 83) * s;
    camera.position.x += ax; camera.position.y += ay;
    camera.updateMatrixWorld();
    comp.render(dt);
    camera.position.x -= ax; camera.position.y -= ay;
    const mobiles = [];
    etiquettes.forEach((e, i) => {
      const tr = postes[i]?.travaux ?? [], etats = tr.map(etatDe), etat = ["attente", "cours", "bloque", "repos"].find((x) => etats.includes(x));
      ecrire(e.i, !etat ? "" : tr.length > 1 ? `${tr.length} travaux` : MOT[etat]);
      classer(e.l, "forge-lab" + (etat ? ` ${etat}` : ""));
      // Sur un écran étroit, seuls les postes occupés portent leur nom.
      if (taille.w < 560 && !etat) { montrer(e.l, false); return; }
      const p = projeter(S.ancre(i), e.l);
      if (p) mobiles.push(p);
    });
    for (const j of liste) {
      let el = tags.get(j.id);
      if (!el) {
        el = document.createElement("button");
        el.type = "button";
        el.addEventListener("click", () => opt.onTravail?.(j.id));
        couche.append(el);
        tags.set(j.id, el);
      }
      ecrire(el, j.titre);
      classer(el, `forge-tag ${j.etat}` + (taille.w < 560 ? " etroit" : "") + (j.id === suivi ? " suivi" : "") + (j.part ? " part" : ""));
      // Les vieux blocages gardent leur trépied rouge ; leurs noms, empilés, cachaient la forge. La liste à côté les donne tous.
      if (j.ancien && j.id !== suivi) { montrer(el, false); continue; }
      const p = j.tete && projeter(j.tete, el, -4);
      if (p) mobiles.push(p);
    }
    placerEtiquettes(mobiles);
  }

  // — Boucle : suspendue hors écran et onglet masqué ; en mouvement réduit, une image par changement —
  let fps = opt.fps, derniere = 0, actif = false, visible = true, idRaf = 0, minuteurVeille = 0;
  function boucle(m) {
    idRaf = 0;
    if (!actif) return;
    idRaf = requestAnimationFrame(boucle);
    if (m - derniere < 1000 / fps - 2) return;
    const dt = Math.min(1 / 15, derniere ? (m - derniere) / 1000 : 1 / 30);
    derniere = m;
    image(dt);
  }
  function nouvelleImage() {
    if (!opt.mouvementReduit || demandee || !actif) return;
    demandee = true;
    requestAnimationFrame(() => actif && image(1 / 30));
  }
  function appliquerActivite() {
    const doit = visible && !document.hidden && !libere;
    if (doit && !actif) {
      clearTimeout(minuteurVeille);
      actif = true;
      derniere = 0;
      demandee = false;
      if (opt.mouvementReduit) nouvelleImage(); else idRaf = requestAnimationFrame(boucle);
    } else if (!doit && actif) {
      actif = false;
      cancelAnimationFrame(idRaf);
      idRaf = 0;
      clearTimeout(minuteurVeille);
      minuteurVeille = window.setTimeout(liberer, VEILLE_MS);
    }
  }
  let libere = false;
  const observeur = typeof IntersectionObserver !== "undefined" ? new IntersectionObserver(([e]) => { visible = !!e?.isIntersecting; appliquerActivite(); }) : null;
  observeur?.observe(canvas);
  document.addEventListener("visibilitychange", appliquerActivite);

  // — Un clic sans glisser, près d'un trépied, ouvre son travail —
  let appui = null;
  const surAppui = (e) => { appui = { x: e.clientX, y: e.clientY, m: performance.now() }; };
  const surRelache = (e) => {
    if (!appui) return;
    const d = Math.hypot(e.clientX - appui.x, e.clientY - appui.y);
    if (d > 5) { if (!suivi) { manuel = true; transition = null; } return; }
    if (performance.now() - appui.m > 400) return;
    const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    let pres = null, dist = 46;
    for (const j of travaux.values()) {
      if (!j.tete || j.part) continue;
      v3.copy(j.tete).setY(0.8).project(camera);
      const q = Math.hypot((v3.x * 0.5 + 0.5) * r.width - x, (-v3.y * 0.5 + 0.5) * r.height - y);
      if (q < dist) { dist = q; pres = j; }
    }
    if (pres) opt.onTravail?.(pres.id);
  };
  const surMouvement = (e) => { if (appui && e.buttons && Math.hypot(e.clientX - appui.x, e.clientY - appui.y) > 5) { manuel = true; transition = null; } };
  const surMolette = () => { manuel = true; transition = null; };
  canvas.addEventListener("pointerdown", surAppui);
  canvas.addEventListener("pointermove", surMouvement);
  canvas.addEventListener("pointerup", surRelache);
  canvas.addEventListener("wheel", surMolette, { passive: true });
  ctrl.addEventListener("change", nouvelleImage);
  const surPerte = (e) => { e.preventDefault(); if (!libere) opt.surContextePerdu?.(); };
  canvas.addEventListener("webglcontextlost", surPerte);

  mesurer();
  pointDeVue(camera.position);
  ctrl.target.copy(C.cible);

  return {
    maj,
    suivre,
    vueEnsemble,
    redimensionner(w, h) { taille.w = Math.max(1, w); taille.h = Math.max(1, h); mesurer(); nouvelleImage(); },
    /** Palier et cadence sans rebâtir la scène : la densité des braises, elle, ne change qu'à la prochaine ouverture. */
    definirQualite({ qualite, fps: cadence }) {
      if (cadence) fps = cadence;
      if (qualite && PALIERS[qualite] && PALIERS[qualite] !== cfg) { cfg = PALIERS[qualite]; liberer(); mesurer(); }
      nouvelleImage();
    },
    demarrer() { visible = true; appliquerActivite(); },
    suspendre() { visible = false; appliquerActivite(); },
    dispose() {
      if (libere) return;
      libere = true;
      appliquerActivite();
      clearTimeout(minuteurVeille);
      observeur?.disconnect();
      document.removeEventListener("visibilitychange", appliquerActivite);
      canvas.removeEventListener("pointerdown", surAppui);
      canvas.removeEventListener("pointermove", surMouvement);
      canvas.removeEventListener("pointerup", surRelache);
      canvas.removeEventListener("wheel", surMolette);
      canvas.removeEventListener("webglcontextlost", surPerte);
      // React a déjà sorti la toile de la page : `ctrl.dispose()` cherche alors cet écouteur sur la toile, pas sur le
      // document où il est posé, et chaque forge quittée restait en mémoire avec tout l'Atelier.
      document.removeEventListener("keydown", ctrl._interceptControlDown, { capture: true });
      ctrl.dispose();
      liberer();
      scene.traverse((o) => { o.geometry?.dispose?.(); o.material?.dispose?.(); });
      couche.remove();
      rendu.dispose();
      // Un contexte WebGL oublié se paie sur la carte jusqu'au ramasse-miettes : on le rend tout de suite.
      rendu.forceContextLoss();
    },
  };
}

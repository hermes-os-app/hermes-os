// Héphaïstos, d'après ses figures antiques : barbe, pilos (bonnet conique), exomis agrafée sur l'épaule gauche, marteau et tenailles.
// Un corps modelé par union lisse de volumes, semé de braises, puis animé par sept os.
import { THREE, V, U, VS, FS, corps, piece, T, boite, cyl, boule, rnd, QUAL } from "./kit.js";
const mir = (s, x, y, z) => V(s * x, y, z), P = [];
const ell = (b, c, r) => P.push({ b, c, r, e: 1, R: Math.max(r.x, r.y, r.z) }), cone = (b, a, c, ra, rc) => P.push({ b, a, d: c.clone().sub(a), ra, rc, c: a.clone().lerp(c, .5), R: a.distanceTo(c) / 2 + Math.max(ra, rc) });
export const REPOS = { hanche: V(0, 1.2, 0), cou: V(0, 3.02, .02) };
for (const s of [-1, 1]) { const S = mir(s, .76, 2.80, 0), d = V(s * .56, -.82, .06).normalize(), E = S.clone().addScaledVector(d, .88), W = E.clone().addScaledVector(d, .76); REPOS[s < 0 ? "D" : "G"] = { S, E, W, d }; }
const L1 = .88, L2 = .76;
// tronc
ell(0, V(0, 1.0, 0), V(.50, .40, .35)); ell(1, V(0, 1.52, .02), V(.45, .50, .31)); ell(1, V(0, 2.2, 0), V(.64, .64, .42));
for (const s of [-1, 1]) { ell(1, mir(s, .45, 2.12, -.08), V(.27, .52, .28)); ell(1, mir(s, .31, 2.46, .31), V(.33, .21, .15)); cone(1, mir(s, .1, 3.10, -.06), mir(s, .62, 2.92, -.04), .16, .15); for (const y of [1.36, 1.58, 1.80]) ell(1, mir(s, .125, y, .31), V(.105, .095, .06)); ell(1, mir(s, .38, 1.75, .16), V(.14, .30, .16));
  const b = s < 0 ? 3 : 5, { S, E, W, d } = REPOS[s < 0 ? "D" : "G"], l = (A, k, z = 0) => A.clone().addScaledVector(d, k).add(V(0, 0, z));
  ell(b, mir(s, .82, 2.80, 0), V(.27, .29, .27)); cone(b, S, E, .19, .135); cone(b, l(S, .25, .09), l(S, .62, .08), .13, .11); cone(b, l(S, .2, -.09), l(S, .6, -.07), .13, .10);
  cone(b + 1, E, W, .145, .085); cone(b + 1, l(E, .08, .05), l(E, .38, .03), .115, .08); cone(b + 1, l(E, .06, -.06), l(E, .34, -.04), .11, .08);
  ell(b + 1, l(W, .10), V(.115, .13, .125)); for (let k = 0; k < 4; k++) cone(b + 1, l(W, .10 + .045 * k - .03, .09), l(W, .10 + .045 * k - .03, -.05).add(V(s * .07, .05, 0)), .034, .03); cone(b + 1, l(W, .05, .08), l(W, .20, .13), .038, .03); }
ell(1, V(0, 2.74, -.03), V(.70, .27, .27)); ell(1, V(0, 2.93, -.04), V(.40, .20, .20));
// tête
cone(2, V(0, 2.94, -.02), V(0, 3.32, .05), .225, .185); ell(2, V(0, 3.64, .03), V(.245, .29, .285)); ell(2, V(0, 3.44, .11), V(.185, .19, .19));
cone(2, V(0, 3.63, .285), V(0, 3.525, .365), .026, .042); for (const s of [-1, 1]) { ell(2, mir(s, .042, 3.515, .325), V(.032, .026, .035)); cone(2, mir(s, .03, 3.665, .295), mir(s, .165, 3.675, .235), .036, .03); ell(2, mir(s, .125, 3.535, .235), V(.075, .05, .06)); ell(2, mir(s, .25, 3.57, .02), V(.03, .07, .05)); cone(2, mir(s, .02, 3.465, .325), mir(s, .15, 3.40, .25), .042, .028);
  for (let k = 0; k < 6; k++) { const a = k / 5; ell(2, mir(s, .20 - .12 * a, 3.42 - .30 * a, .14 + .13 * a), V(.075, .10, .075)); ell(2, mir(s, .235 - .05 * a, 3.52 - .1 * a, .02 + .03 * a), V(.05, .07, .07)); } }
for (let k = 0; k < 5; k++) ell(2, V((k - 2) * .07, 3.16 - .05 * (2 - Math.abs(k - 2)), .27), V(.06, .12, .065));
ell(2, V(0, 3.385, .30), V(.055, .02, .03)); cone(2, V(0, 3.80, .02), V(0, 4.16, -.03), .265, .045); for (let k = 0; k < 14; k++) { const a = k / 14 * 6.283; ell(2, V(Math.sin(a) * .262, 3.765, Math.cos(a) * .285 + .02), V(.07, .035, .07)); }
const YEUX = [mir(-1, .088, 3.605, .262), mir(1, .088, 3.605, .262)], q = V(), K = 22;
const dist = (p, s) => { if (s.e) { q.copy(p).sub(s.c); const k0 = Math.hypot(q.x / s.r.x, q.y / s.r.y, q.z / s.r.z), k1 = Math.hypot(q.x / s.r.x ** 2, q.y / s.r.y ** 2, q.z / s.r.z ** 2); return k0 * (k0 - 1) / (k1 || 1e-6); } q.copy(p).sub(s.a); const h = Math.max(0, Math.min(1, q.dot(s.d) / s.d.lengthSq())); return q.addScaledVector(s.d, -h).length() - (s.ra + (s.rc - s.ra) * h); };
P.forEach(s => { s.v = P.filter(o => o.c.distanceTo(s.c) < o.R + s.R + .22); });
const toge = (p) => { const l = 2.62 + .72 * p.x - p.y; return l > 0 && Math.abs(p.x) < .78 && p.y < 3.05 ? Math.min(1, l * 14) : 0; };
const champ = (p, L) => { let e = 0; for (const s of L) e += Math.exp(-K * dist(p, s)); let d = -Math.log(e + 1e-30) / K; for (const y of YEUX) { const o = .062 - p.distanceTo(y) * 1; if (o > -.05) d = Math.max(d, o * .8); } const c = toge(p); if (c) { const a = Math.atan2(p.x, p.z + .02); d -= c * (.035 + .020 * Math.sin(a * 11 + p.y * 3.2 + p.x * 5)); } if (p.y > 2.98 && p.y < 3.56 && p.z > -.02 && Math.abs(p.x) < .34) { const m = Math.min(1, (3.56 - p.y) * 9) * Math.min(1, (p.y - 2.98) * 12), a = Math.atan2(p.x, p.z + .05), ve = Math.min(1, Math.max(0, Math.abs(p.x) * 6 + (3.47 - p.y) * 9)); d -= m * ve * (.016 * Math.sin(a * 17 + Math.sin(p.y * 24) * 1.5) + .012 * Math.sin(p.y * 46 + a * 5)); } if (Math.abs(p.y - 1.42) < .05) d -= .035; return d; };
function semer(N) {
  const pos = [], nor = [], g = [], os = [], aire = P.map(s => s.b === 0 ? .8 : s.b === 2 ? s.R * s.R * 11 : s.e ? s.r.x * s.r.y + s.r.y * s.r.z : s.R * (s.ra + s.rc) * 2.2), S = aire.reduce((a, b) => a + b), p = V(), n = V(), t = V(), e = .006, C = [[1, -1, -1], [-1, -1, 1], [-1, 1, -1], [1, 1, 1]];
  for (let i = 0; i < P.length; i++) { const s = P[i], L = s.v, nb = Math.round(N * aire[i] / S);
    for (let j = 0; j < nb; j++) { const z = 2 * rnd() - 1, a = rnd() * 6.283, w = Math.sqrt(1 - z * z); n.set(w * Math.cos(a), w * Math.sin(a), z);
      if (s.e) p.copy(s.c).add(t.copy(n).multiply(s.r)); else p.copy(s.a).addScaledVector(s.d, rnd()).addScaledVector(n, Math.max(s.ra, s.rc)); let d = 0;
      for (let k = 0; k < 5; k++) { d = champ(p, L); if (d < -.10) break; n.set(0, 0, 0); for (const c of C) { t.set(p.x + c[0] * e, p.y + c[1] * e, p.z + c[2] * e); const v = champ(t, L); n.x += c[0] * v; n.y += c[1] * v; n.z += c[2] * v; } n.normalize(); p.addScaledVector(n, -d * .92); }
      if (Math.abs(d) > .012) continue;
      const D = [9, 9, 9, 9, 9, 9, 9]; for (const o of L) D[o.b] = Math.min(D[o.b], dist(p, o)); let b1 = 0, b2 = 1; for (let k = 0; k < 7; k++) if (D[k] < D[b1]) b1 = k; b2 = b1 ? 0 : 1; for (let k = 0; k < 7; k++) if (k !== b1 && D[k] < D[b2]) b2 = k; const pd = .5 * Math.exp(-(D[b2] - D[b1]) * 9);
      const cr = p.y > 3.0 && p.y < 3.5 && p.z > .1 && rnd() < .45 || Math.abs(p.y - 1.42) < .05 || (toge(p) > 0 && toge(p) < .9); // barbe, ceinture, bord du tissu : plus claires
      pos.push(p.x, p.y, p.z); nor.push(n.x, n.y, n.z); g.push(rnd(), cr ? .3 + .4 * rnd() : rnd() < .06 ? .5 : 0); os.push(b1, b2, pd, toge(p)); } }
  const G = new THREE.BufferGeometry(); G.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); G.setAttribute("nor", new THREE.Float32BufferAttribute(nor, 3)); G.setAttribute("g", new THREE.Float32BufferAttribute(g, 2)); G.setAttribute("os", new THREE.Float32BufferAttribute(os, 4)); return G;
}
export function dieu() {
  const O = new THREE.Group(), M = Array.from({ length: 7 }, () => new THREE.Matrix4()), geo = semer(120000 * QUAL.d);
  const u = { ...U, uChaud: { value: 0 }, uTon: { value: new THREE.Color(1, .2, .12) }, uTonF: { value: 0 }, uOmbre: { value: 1 }, uFront: { value: -99 }, uSol: { value: 0 }, uOs: { value: M }, uVie: { value: 1 } };
  const vs = VS.replace("/*SQ*/", "attribute vec4 os;uniform mat4 uOs[7];uniform float uVie;")
    .replace("/*PEAU*/", "mat4 A=uOs[int(os.x+.5)],B=uOs[int(os.y+.5)];float bas=smoothstep(1.35,.55,p.y);float sg=g.x;p=mix((A*vec4(p,1.)).xyz,(B*vec4(p,1.)).xyz,os.z);nk=normalize(mix(mat3(A)*nor,mat3(B)*nor,os.z));float tb=uT*(.5+sg)+sg*40.;p+=bas*vec3(sin(tb)*.5*sg,(fract(tb*.3)-.3)*.7,cos(tb*1.2)*.4*sg);")
    .replace("/*FIN*/", "c*=1.30;c+=vec3(1.,.34,.08)*pow(1.-abs(dot(n,vue)),3.)*.55;c=mix(c,c*vec3(1.18,.72,.52),os.w*.55);c+=bas*vec3(1.,.36,.08)*.55;").replace("fr<0./*CACHE*/", "fr<0.||(dot(n,vue)<-.12&&bas<.2)");
  const pts = new THREE.Points(geo, new THREE.ShaderMaterial({ uniforms: u, vertexShader: vs, fragmentShader: FS })); pts.frustumCulled = false; pts.renderOrder = 1; O.add(pts);
  const mat = corps(u), parts = []; for (const s of P) { if (s.b === 0) continue; let m; const kb = s.b === 2 && s.c.y < 3.5 && s.c.z > 0 && s.c.y > 3.05 ? .70 : .92; if (s.e) { m = new THREE.Mesh(boule(1, 18, 12), mat); m.geometry.scale(s.r.x * kb, s.r.y * kb, s.r.z * kb).translate(s.c.x, s.c.y, s.c.z); } else { const L = s.d.length(), c = new THREE.CylinderGeometry(s.rc * kb, s.ra * kb, L, 14); c.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(V(0, 1, 0), s.d.clone().normalize())).translate(s.c.x, s.c.y, s.c.z); m = new THREE.Mesh(c, mat); } m.matrixAutoUpdate = false; m.frustumCulled = false; m.userData.b = s.b; O.add(m); parts.push(m); }
  // marteau (tête en +y du manche) et tenailles
  const mar = piece([T(cyl(.030, .036, 1.12, 12), 0, .40, 0), T(boite(.62, .32, .32), 0, .98, 0), T(boite(.07, .38, .38), .28, .98, 0), T(boite(.07, .38, .38), -.28, .98, 0)], { dens: 2400, arete: 90 }); O.add(mar);
  const ten = piece([-1, 1].flatMap(s => [T(cyl(.018, .022, .7, 8), s * .05, .2, 0, 0, 0, s * .12), T(cyl(.022, .016, .5, 8), -s * .05, .72, 0, 0, 0, s * .26), T(boite(.05, .12, .04), -s * .11, .98, 0, 0, 0, -s * .5)]), { dens: 3000, arete: 60 }); O.add(ten);
  const Q = new THREE.Quaternion(), Qc = new THREE.Quaternion(), Qt = new THREE.Quaternion(), Eu = new THREE.Euler(), a = V(), b = V(), c = V(), un = V(1, 1, 1), H = V(0, 1, 0);
  const os = (m, J0, J1, r) => m.compose(a.copy(J0).negate().applyQuaternion(r).add(J1), r, un), S1 = V(), E1 = V(), W1 = V(), hd = V(), ha = V(), dm = V();
  const main = { D: V(), G: V() }, yeux = YEUX.map(y => y.clone()), barbe = V(), cou = V();
  const bras = (k, i, cible) => { const r = REPOS[k], s = k === "D" ? -1 : 1; S1.copy(r.S).applyMatrix4(M[1]); b.copy(cible).sub(S1); const l = Math.min(b.length(), L1 + L2 - .02), dir = b.normalize().clone(), co = (L1 * L1 + l * l - L2 * L2) / (2 * L1 * l), si = Math.sqrt(Math.max(0, 1 - co * co)); c.set(s * .95, -.55, -.45); c.addScaledVector(dir, -c.dot(dir)).normalize(); E1.copy(S1).addScaledVector(dir, L1 * co).addScaledVector(c, L1 * si); W1.copy(S1).addScaledVector(dir, l);
    Q.setFromUnitVectors(r.d, a.copy(E1).sub(S1).normalize()); os(M[i], r.S, S1, Q); Q.setFromUnitVectors(r.d, a.copy(W1).sub(E1).normalize()); os(M[i + 1], r.E, E1, Q); main[k].copy(W1).addScaledVector(b.copy(W1).sub(E1).normalize(), .11); };
  return Object.assign(O, { u, mar, ten, main, yeux, barbe, nb: geo.attributes.os.count,
    /** penche, tourne : le buste ; tx, ty : la tête ; hd, hg : les mains ; dm, dt : directions du marteau et des tenailles. */
    pose({ penche, tourne, rouli = 0, tx, ty, hd: D, hg: Gm, dm, dt, outil }) {
      M[0].identity(); Qc.setFromEuler(Eu.set(penche, tourne, rouli, "YXZ")); os(M[1], REPOS.hanche, REPOS.hanche, Qc); cou.copy(REPOS.cou).applyMatrix4(M[1]); Qt.setFromEuler(Eu.set(tx, ty, 0, "YXZ")); os(M[2], REPOS.cou, cou, Qt); bras("D", 3, D); bras("G", 5, Gm);
      for (const m of parts) { m.matrix.copy(M[m.userData.b]); m.matrixWorldNeedsUpdate = true; }
      mar.position.copy(main.D); mar.quaternion.setFromUnitVectors(H, a.copy(dm).normalize()); ten.position.copy(main.G); ten.quaternion.setFromUnitVectors(H, a.copy(dt).normalize()); ten.scale.setScalar(Math.max(.001, outil)); ten.visible = outil > .02;
      YEUX.forEach((y, i) => yeux[i].copy(y).applyMatrix4(M[2])); barbe.set(0, 3.2, .24).applyMatrix4(M[2]); } });
}

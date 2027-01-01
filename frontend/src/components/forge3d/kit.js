// Kit commun : des formes pleines dessinées par des braises (points éclairés, arêtes plus denses, masque de profondeur).
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
export { THREE };
export const V = (x, y, z) => new THREE.Vector3(x, y, z);
let g_ = 20261224; export const rnd = () => { g_ = (Math.imul(g_, 1664525) + 1013904223) >>> 0; return g_ / 4294967296; };
export const U = { uT: { value: 0 }, uPx: { value: 1 }, uH: { value: 800 }, uFeu: { value: V(0, 1, 0) }, uFeuF: { value: .6 }, uO1: { value: new THREE.Vector4(0, 0, 99, 0) }, uO2: { value: new THREE.Vector4(0, 0, 99, 0) } };
/** Densité des braises : 1 en standard, moins sur un petit écran ou en frugal. Fixée par le moteur avant de bâtir la scène. */
export const QUAL = { d: 1 };

export const VS = `attribute vec3 nor;attribute vec2 g;uniform float uT,uPx,uH,uChaud,uFeuF,uOmbre;uniform vec3 uFeu,uTon;uniform float uTonF,uFront,uSol;uniform vec4 uO1,uO2;varying vec3 vC;varying float vA;/*SQ*/
float onde(vec4 o,vec3 w){float d=distance(o.xy,w.xz)-o.z;return o.w*exp(-d*d*14.)+o.w*.35*exp(-d*d*2.)*step(d,0.);}
float h(float n){return fract(sin(n*91.7)*4753.5);}
void main(){vec3 p=position,nk=nor;/*PEAU*/float s=g.x,ar=g.y;float env=step(.982,s)*step(.25,ar+h(s*7.));float vie=fract(uT*(.10+.12*h(s*3.))+h(s*5.));
 vec4 w=modelMatrix*vec4(p,1.);vec3 n=normalize(mat3(modelMatrix)*nk);
 float mont=env*vie*(.25+.9*uChaud);w.y+=mont;w.x+=sin(uT*1.3+s*400.)*mont*.18;w.z+=cos(uT*1.1+s*700.)*mont*.18;
 float od=onde(uO1,w.xyz)+onde(uO2,w.xyz);w.y+=uSol*od*(.05+.34*pow(h(s*23.),3.));
 vec4 m=viewMatrix*w;gl_Position=projectionMatrix*m;
 vec3 vue=normalize(cameraPosition-w.xyz);float rim=pow(1.-abs(dot(n,vue)),2.5);
 vec3 L1=normalize(vec3(-.5,.9,.55));float d1=max(dot(n,L1),0.);
 vec3 lf=uFeu-w.xyz;float df=length(lf);float d2=max(dot(n,lf/df),0.)*uFeuF/(.35+df*df*.16);
 float spec=pow(max(dot(reflect(-L1,n),vue),0.),18.);
 vec3 bronze=mix(vec3(.20,.066,.020),vec3(.80,.36,.10),h(s*11.)*.55+.2);
 vec3 c=bronze*(.10+.62*d1)+vec3(1.,.46,.12)*d2*1.2+vec3(1.,.80,.52)*spec*.55+vec3(.42,.24,.36)*rim*.32;
 c+=ar*vec3(1.,.55,.20)*(.20+.34*d1+.25*rim);
 float ec=.82+.18*sin(uT*(1.+2.*h(s))+s*90.);
 c+=uChaud*(vec3(1.,.36,.07)*(.10+.55*ar)+vec3(1.,.72,.34)*pow(h(s*13.),7.)*.9);
 c=mix(c,uTon*(dot(c,vec3(.5))+.10+.30*ar),uTonF);
 c=mix(c,vec3(1.,.50,.14)*(1.-vie)*1.6,env);
 c+=od*vec3(1.,.42,.10)*(.22+.8*ar+.5*h(s*31.));float fr=p.y-uFront;c+=vec3(1.6,.75,.25)*exp(-max(fr,0.)*22.)*step(0.,fr);/*FIN*/
 vC=c*ec*mix(uOmbre,1.,min(od,1.));vA=1.;
 float t=(.80+.62*ar+.9*pow(h(s*17.),6.)+env*.8)*uPx*(uH/800.)*9./-m.z;gl_PointSize=max(t,.95*uPx);if(fr<0./*CACHE*/)gl_Position=vec4(2.,2.,2.,1.);}`;
export const FS = `varying vec3 vC;varying float vA;void main(){vec2 q=gl_PointCoord-.5;float d=dot(q,q)*4.;if(d>1.)discard;gl_FragColor=vec4(vC*(1.-.45*d),1.);}`;
// Corps de bronze sombre sous les braises : même lumière, et il cache ce qui est derrière.
export const corps = (u) => new THREE.ShaderMaterial({ uniforms: u, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1.5, polygonOffsetUnits: 2, vertexShader: `varying vec3 vN,vW;void main(){vec4 w=modelMatrix*vec4(position,1.);vW=w.xyz;vN=mat3(modelMatrix)*normal;gl_Position=projectionMatrix*viewMatrix*w;}`,
  fragmentShader: `uniform vec3 uFeu,uTon;uniform float uFeuF,uChaud,uTonF,uOmbre;varying vec3 vN,vW;void main(){vec3 vue=normalize(cameraPosition-vW),n=normalize(vN);if(dot(n,vue)<0.)n=-n;vec3 L=normalize(vec3(-.5,.9,.55));float d1=max(dot(n,L),0.);vec3 lf=uFeu-vW;float df=length(lf),d2=max(dot(n,lf/df),0.)*uFeuF/(.35+df*df*.16);float sp=pow(max(dot(reflect(-L,n),vue),0.),26.),sf=pow(max(dot(reflect(-lf/df,n),vue),0.),14.)*uFeuF/(.4+df*df*.12),rim=pow(1.-max(dot(n,vue),0.),3.);
  vec3 c=vec3(.30,.115,.045)*(.03+.13*d1)+vec3(.80,.26,.06)*d2*.17+vec3(1.,.66,.34)*(sp*.16+sf*.20)+vec3(.34,.17,.22)*rim*.10;c+=uChaud*vec3(1.,.28,.05)*(.05+.16*rim);c=mix(c,uTon*(dot(c,vec3(.5))+.05),uTonF);gl_FragColor=vec4(c*uOmbre,1.);}` });

/** Assemble des géométries en une pièce de braises : `dens` points par unité de surface, `ar` points par unité d'arête. */
export function piece(geos, { dens = 900, arete = 60, angle = 28, cache = true, ombre = 1, sol = 0 } = {}) {
  dens *= 2.6 * QUAL.d; arete *= 2.1 * QUAL.d;
  const pr = geos.map(g => { const q = (g.index ? g.toNonIndexed() : g).clone(); for (const k of Object.keys(q.attributes)) if (k !== "position" && k !== "normal") q.deleteAttribute(k); if (!q.attributes.normal) q.computeVertexNormals(); return q; });
  const P = [], N = [], G = [];
  for (const q of pr) {
    const p = q.attributes.position, n = q.attributes.normal, k = q.userData.dens ?? geos[pr.indexOf(q)].userData.dens ?? 1, a = V(), b = V(), c = V(), ab = V(), ac = V(), cu = [0], x = V();
    for (let i = 0; i < p.count; i += 3) { a.fromBufferAttribute(p, i); b.fromBufferAttribute(p, i + 1); c.fromBufferAttribute(p, i + 2); cu.push(cu[cu.length - 1] + ab.subVectors(b, a).cross(ac.subVectors(c, a)).length() / 2); }
    const S = cu[cu.length - 1], nb = Math.round(S * dens * k); let j = 0;
    for (let i = 0; i < nb; i++) { const v = (i + rnd()) / nb * S; while (j < cu.length - 2 && cu[j + 1] < v) j++; let u = rnd(), w = rnd(); if (u + w > 1) { u = 1 - u; w = 1 - w; }
      a.fromBufferAttribute(p, j * 3); b.fromBufferAttribute(p, j * 3 + 1); c.fromBufferAttribute(p, j * 3 + 2); x.copy(a).multiplyScalar(1 - u - w).addScaledVector(b, u).addScaledVector(c, w); P.push(x.x, x.y, x.z);
      a.fromBufferAttribute(n, j * 3); b.fromBufferAttribute(n, j * 3 + 1); c.fromBufferAttribute(n, j * 3 + 2); x.copy(a).multiplyScalar(1 - u - w).addScaledVector(b, u).addScaledVector(c, w).normalize(); N.push(x.x, x.y, x.z); G.push(rnd(), 0); }
    if (arete) { const e = new THREE.EdgesGeometry(q, angle).attributes.position, ctr = V(); q.computeBoundingBox(); q.boundingBox.getCenter(ctr);
      for (let i = 0; i < e.count; i += 2) { a.fromBufferAttribute(e, i); b.fromBufferAttribute(e, i + 1); const L = a.distanceTo(b), m = Math.max(1, Math.round(L * arete * k + rnd() - .5));
        for (let r = 0; r < m; r++) { const u = (r + rnd()) / m; x.lerpVectors(a, b, u); P.push(x.x, x.y, x.z); x.sub(ctr).normalize(); N.push(x.x, x.y, x.z); G.push(rnd(), .55 + .45 * rnd()); } } }
  }
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(P, 3)); g.setAttribute("nor", new THREE.Float32BufferAttribute(N, 3)); g.setAttribute("g", new THREE.Float32BufferAttribute(G, 2));
  const u = { ...U, uChaud: { value: 0 }, uTon: { value: new THREE.Color(1, .2, .12) }, uTonF: { value: 0 }, uOmbre: { value: ombre }, uFront: { value: -99 }, uSol: { value: sol } };
  const o = new THREE.Group(), pts = new THREE.Points(g, new THREE.ShaderMaterial({ uniforms: u, vertexShader: VS, fragmentShader: FS })); pts.frustumCulled = false; pts.renderOrder = 1; o.add(pts);
  if (cache) { const m = new THREE.Mesh(mergeGeometries(pr), corps(u)); m.renderOrder = 0; m.frustumCulled = false; o.add(m); }
  o.u = u; o.nb = G.length / 2; o.but = { chaud: 0, ton: 0 };
  o.vers = (dt) => { const k = 1 - Math.exp(-dt * 3); u.uChaud.value += (o.but.chaud - u.uChaud.value) * k; u.uTonF.value += (o.but.ton - u.uTonF.value) * k; };
  return o;
}
export const T = (g, x = 0, y = 0, z = 0, rx = 0, ry = 0, rz = 0, s = 1) => g.applyMatrix4(new THREE.Matrix4().compose(V(x, y, z), new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz)), typeof s === "number" ? V(s, s, s) : V(...s)));
export const D = (g, d) => { g.userData.dens = d; return g; };
export const boite = (l, h, p) => new THREE.BoxGeometry(l, h, p), cyl = (a, b, h, n = 32, ouvert = false) => new THREE.CylinderGeometry(a, b, h, n, 1, ouvert), boule = (r, a = 20, b = 14) => new THREE.SphereGeometry(r, a, b);
export const tour = (pts, n = 40) => new THREE.LatheGeometry(pts.map(([x, y]) => new THREE.Vector2(x, y)), n);
export const tube = (pts, r, n = 24, m = 7, ferme = false) => new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts, ferme), n, r, m, ferme);
export const tore = (R, r, n = 64, m = 10) => new THREE.TorusGeometry(R, r, m, n);
export const extr = (shape, e, b = 0) => new THREE.ExtrudeGeometry(shape, { depth: e, bevelEnabled: b > 0, bevelSize: b, bevelThickness: b, bevelSegments: 2, curveSegments: 10 });
export const forme = (pts, lisse = 0) => { const v = pts.map(([x, y]) => new THREE.Vector2(x, y)); if (!lisse) return new THREE.Shape(v); const c = new THREE.CatmullRomCurve3(v.map(p => V(p.x, p.y, 0)), true, "centripetal"); return new THREE.Shape(c.getPoints(pts.length * lisse).map(p => new THREE.Vector2(p.x, p.y))); };

/** Étincelles et lueurs libres : positions poussées par le code, additif. */
export function lueurs(max) {
  const p = new Float32Array(max * 3), c = new Float32Array(max * 3), s = new Float32Array(max), g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(p, 3)); g.setAttribute("color", new THREE.BufferAttribute(c, 3)); g.setAttribute("t", new THREE.BufferAttribute(s, 1));
  const o = new THREE.Points(g, new THREE.ShaderMaterial({ uniforms: U, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, vertexShader: `attribute float t;attribute vec3 color;uniform float uPx,uH;varying vec3 vC;void main(){vC=color;vec4 m=modelViewMatrix*vec4(position,1.);gl_Position=projectionMatrix*m;gl_PointSize=t*uPx*(uH/800.)*9./-m.z;}`, fragmentShader: `varying vec3 vC;void main(){vec2 q=gl_PointCoord-.5;float d=length(q)*2.;if(d>1.)discard;gl_FragColor=vec4(vC*(pow(1.-d,2.2)+smoothstep(.22,.0,d)*.9),1.);}` }));
  o.frustumCulled = false; o.renderOrder = 4; let n = 0;
  o.debut = () => { n = 0; }; o.pose = (x, y, z, r, v, b, t) => { if (n >= max) return; p[n * 3] = x; p[n * 3 + 1] = y; p[n * 3 + 2] = z; c[n * 3] = r; c[n * 3 + 1] = v; c[n * 3 + 2] = b; s[n++] = t; };
  o.fin = () => { g.setDrawRange(0, n); for (const k of ["position", "color", "t"]) g.attributes[k].needsUpdate = true; };
  return o;
}
export const TONS = { cours: [1, .56, .16], attente: [1, .84, .36], bloque: [1, .20, .12], repos: [.62, .46, .34] };

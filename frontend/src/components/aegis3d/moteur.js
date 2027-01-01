// @ts-nocheck — le contrat public est dans `moteur.d.ts`.
/**
 * Aegis, gardienne en étoiles : une nuée posée sur les reliefs d'une vraie sculpture (aegis.b64), jamais affichée elle-même.
 * La sculpture ne fait que cacher les étoiles de derrière : sans elle, l'avant et l'arrière se mélangent et la forme se perd. Seules les étoiles maîtresses portent des données (règles, portes, demande), rien n'est inventé.
 */
import * as THREE from "three";
import { FullScreenQuad } from "three/examples/jsm/postprocessing/Pass.js";
const lisInfo = async t => {
  const c = t.indexOf("\n"), I = JSON.parse(t.slice(0, c)), brut = Uint8Array.from(atob(t.slice(c + 1).trim()), x => x.charCodeAt(0));
  const o = new Uint8Array(await new Response(new Blob([brut]).stream().pipeThrough(new DecompressionStream("deflate-raw"))).arrayBuffer()), { n, t: nt } = I;
  const pos = new Float32Array(n * 3), idx = new Uint32Array(nt * 3); let k = 0;
  for (let a = 0; a < 3; a++) { let v = 0; for (let i = 0; i < n; i++) { const q = a * n + i; v = (v + o[q] + o[q + n * 3] * 256) & 65535; pos[i * 3 + a] = I.lo[a] + v / 65535 * (I.hi[a] - I.lo[a]); } }
  k = n * 6; const mat = o.slice(k, k + n), ao = o.slice(k + n, k + 2 * n); k += 2 * n; const m = nt * 3; let v = 0;
  for (let i = 0; i < m; i++) { const z = o[k + i] | o[k + m + i] << 8 | o[k + 2 * m + i] << 16; v += (z >>> 1) ^ -(z & 1); idx[i] = v; }
  return { I, pos, mat, ao, idx };
};
// peau, or, cuir, tissu, cheveu, plume, bronze, gorgone, œil de la Gorgone, bois, acier, chouette, yeux, lèvres : couleur, métal, densité d'étoiles
const MAT = [[.80, .53, .40, 0, .9], [.96, .66, .28, 1, 3], [.36, .17, .09, .35, .9], [.60, .66, .80, 0, 1.2], [.13, .12, .17, .3, 1.2], [.82, .11, .08, 0, 1.6], [.24, .12, .08, .5, .6], [.90, .66, .32, 1, 1.7], [1, .12, .06, 0, 0], [.38, .21, .11, .1, 1.4], [.70, .78, .90, 1, 2.6], [.52, .38, .25, 0, 1.8], [.95, .95, 1, 0, 3], [.62, .16, .13, 0, 2.6]];
const AILES = `uniform float uT;uniform vec3 uOwl;vec3 vol(vec3 p,float m){if(p.x>uOwl.x-.35&&p.y>uOwl.y-.2&&p.x>.2&&p.y>1.55){vec3 d=p-uOwl;float l=max(0.,length(d.xz)-.06);d.y+=l*.20*sin(uT*3.1-l*5.);d.y+=.012*sin(uT*3.1+1.4);return uOwl+d;}if(m>4.5&&m<5.5){p.x+=.0022*sin(uT*1.7+p.y*38.+p.z*20.);}return p;}`;
// La figure, comme sur une carte du ciel : ses étoiles d'attache (relevées sur la sculpture) et les traits qui les relient. Ni l'une ni l'autre ne porte de donnée.
const ATTACHES = { casque: [.075, 1.735, .19], main: [-.061, 1.576, .245], coude: [-.368, 1.502, .194], epD: [-.122, 1.365, .144], epG: [.152, 1.38, .095], coeur: [.014, 1.226, .186], ceinture: [-.018, .962, .207], hanche: [-.183, .949, .154], genou: [-.172, .548, .132], cheville: [-.178, .131, .064], genouL: [.223, 1.182, .344], chevilleL: [.191, .66, .308], lanceH: [-.585, 1.786, -.005], lanceM: [-.452, .948, .033] };
const TRAITS = "0 casque,casque main,main coude,coude epD,casque epG,epD epG,epD coeur,epG coeur,coeur ceinture,ceinture hanche,hanche genou,genou cheville,ceinture genouL,genouL chevilleL,lanceH lanceM,lanceM 2".split(",").map(x => x.split(" "));
// Bruit simplex, repris de la Nuée.
const BRUIT = `vec3 mod289(vec3 x){return x-floor(x*(1./289.))*289.;}vec4 mod289(vec4 x){return x-floor(x*(1./289.))*289.;}vec4 perm(vec4 x){return mod289(((x*34.)+1.)*x);}
float sn(vec3 v){const vec2 C=vec2(1./6.,1./3.);vec3 i=floor(v+dot(v,C.yyy)),x0=v-i+dot(i,C.xxx);vec3 g=step(x0.yzx,x0.xyz),l=1.-g,i1=min(g.xyz,l.zxy),i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx,x2=x0-i2+C.yyy,x3=x0-.5;i=mod289(i);vec4 p=perm(perm(perm(i.z+vec4(0,i1.z,i2.z,1))+i.y+vec4(0,i1.y,i2.y,1))+i.x+vec4(0,i1.x,i2.x,1));
  vec4 j=p-49.*floor(p*(1./49.)),x_=floor(j*(1./7.)),y_=floor(j-7.*x_),x=x_*(2./7.)+.5/7.-1.,y=y_*(2./7.)+.5/7.-1.,h=1.-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy),b1=vec4(x.zw,y.zw),s0=floor(b0)*2.+1.,s1=floor(b1)*2.+1.,sh=-step(h,vec4(0));vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy,a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x),p1=vec3(a0.zw,h.y),p2=vec3(a1.xy,h.z),p3=vec3(a1.zw,h.w);vec4 nr=1.79284291400159-.85373472095314*vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3));
  p0*=nr.x;p1*=nr.y;p2*=nr.z;p3*=nr.w;vec4 m=max(.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.);m=m*m;return 42.*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));}`;
const REGIME = { ouverte: [.42, .95, .55], accord: [1, .62, .16], fermee: [.62, .68, .78] };

export async function creerAegis(toile, donnees, { etoiles = 450000, lueur = true, px = Math.min(devicePixelRatio, 2) } = {}) {
  const { I, pos, mat, ao, idx } = await lisInfo(donnees), rd = new THREE.WebGLRenderer({ canvas: toile, antialias: false, alpha: true, stencil: false, powerPreference: "low-power" }); rd.setPixelRatio(px); rd.setClearColor(0, 0);
  const sc = new THREE.Scene(), cam = new THREE.PerspectiveCamera(24, 1, .5, 20), monde = new THREE.Group(); sc.add(monde);
  const U = { uT: { value: 0 }, uOwl: { value: new THREE.Vector3(...I.chouette) }, uPx: { value: px }, uAccent: { value: new THREE.Color("#e68e0d") }, uChaud: { value: new THREE.Color("#e68e0d").lerp(new THREE.Color(1, .93, .8), .6) }, uProj: { value: 1 }, uVent: { value: new THREE.Vector3(9, 9, 0) }, uRap: { value: 1 }, uYx: { value: [new THREE.Vector3(9, 9, 9), new THREE.Vector3(9, 9, 9)] }, uDem: { value: 0 }, uE: { value: 600 }, uNait: { value: 0 }, uZoom: { value: 0 } };
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.setIndex(new THREE.BufferAttribute(idx, 1)); g.computeVertexNormals(); const nor = g.attributes.normal.array;
  // Les ailes sont des lames qui se font de l'ombre entre elles : sans plancher, elles n'auraient presque pas d'étoiles.
  for (let i = 0; i < I.n; i++) if (pos[i * 3] > .28 && pos[i * 3 + 1] > 1.6) ao[i] = Math.max(ao[i], 150);
  const nq = new Int8Array(nor.length); for (let i = 0; i < nor.length; i++) nq[i] = nor[i] * 127; g.setAttribute("normal", new THREE.BufferAttribute(nq, 3, true));
  g.setAttribute("aM", new THREE.BufferAttribute(mat, 1));
  // Éclairage de la surface décrite : une étoile à l'ombre pâlit et rapetisse, sinon la forme se perd.
  const LUM = `const vec3 CLE=vec3(-.50,.55,.67),CONTRE=vec3(.80,.35,-.48),FROID=vec3(-.75,.05,-.66);
    float cle(vec3 n){return pow(max(0.,dot(n,normalize(CLE))*.62+.38),1.7);}`;
  // Le corps n'écrit que la profondeur : aucune surface visible, tout ce qui se voit est une étoile.
  const cache = new THREE.ShaderMaterial({ uniforms: U, side: THREE.DoubleSide, colorWrite: false, polygonOffset: true, polygonOffsetFactor: 1.5, polygonOffsetUnits: 2, vertexShader: AILES + `attribute float aM;void main(){gl_Position=projectionMatrix*modelViewMatrix*vec4(vol(position,aM),1.);}`, fragmentShader: `void main(){gl_FragColor=vec4(0.);}` });
  const corps = new THREE.Mesh(g, cache); corps.renderOrder = -1; monde.add(corps);

  // Étoiles : réparties selon l'aire et la matière ; plus serrées sur l'or et l'acier, et là où la surface tourne : ce sont les plis et les arêtes qui dessinent.
  const nt = idx.length / 3, cum = new Float64Array(nt), loupe = new Float32Array(nt), dens = new Float32Array(nt); let s = 0, gr = 11; const R = () => (gr = (gr * 16807) % 2147483647) / 2147483647, v3 = (i, a = pos) => [a[i * 3], a[i * 3 + 1], a[i * 3 + 2]];
  for (let i = 0; i < nt; i++) {
    const t = [idx[i * 3], idx[i * 3 + 1], idx[i * 3 + 2]], [a, b, c] = t.map(x => v3(x)), u = b.map((x, k) => x - a[k]), w = c.map((x, k) => x - a[k]), [na, nb, nc] = t.map(x => v3(x, nor)), dot = (x, y) => x[0] * y[0] + x[1] * y[1] + x[2] * y[2];
    const aire = Math.hypot(u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]), cote = Math.max(.002, Math.hypot(...u), Math.hypot(...w)), pli = Math.min(1, Math.acos(Math.max(-1, Math.min(1, dot(na, nb), dot(na, nc), dot(nb, nc)))) / cote / 90);
    const x = (a[0] + b[0] + c[0]) / 3, y = (a[1] + b[1] + c[1]) / 3, z = (a[2] + b[2] + c[2]) / 3; loupe[i] = Math.hypot(x - I.tete[0], (y - I.tete[1]) * .8, z - I.tete[2]) < .17 ? 13 : Math.hypot(x - I.tete[0], y - I.tete[1], z - I.tete[2]) < .36 && x < .3 ? 1.6 : Math.hypot(x - I.bouclier[0], y - I.bouclier[1], z - I.bouclier[2]) < .35 ? 2 : y > 1.6 && x > .24 ? 4 : 1;
    if (mat[t[0]] === 12) loupe[i] = 16; dens[i] = loupe[i] * (1.4 + .5 * MAT[mat[t[0]]][4] + 2.4 * pli) * Math.min(1, .06 + ao[t[0]] / 110); s += aire / 2 * dens[i]; cum[i] = s;
  }
  const P = new Float32Array(etoiles * 3), Nn = new Int8Array(etoiles * 3), M = new Uint8Array(etoiles * 4), G = new Uint16Array(etoiles * 2), ecart = new Float32Array(etoiles);
  // Un tirage au hasard fait des paquets qui brouillent les traits : on refuse toute étoile trop proche d'une autre (grille de voisinage).
  const NG_ = 131072, guide = new Uint32Array(NG_ + 1); for (let i = 0, a = 0; i <= NG_; i++) { while (a < nt - 1 && cum[a] < i / NG_ * s) a++; guide[i] = a; } // table d'accès : la recherche part tout près du but
  let CEL = .014, palier = 12000; const tete = new Int32Array(1 << 18).fill(-1), suite = new Int32Array(etoiles), hach = (x, y, z) => (x * 73856093 ^ y * 19349663 ^ z * 83492791) & 262143, W3 = [0, 0, 0]; let q = 0, top = performance.now();
  for (let essai = 0; q < etoiles && essai < etoiles * 5; essai++) {
    if (!(essai & 4095) && performance.now() - top > 10) { await new Promise(f => setTimeout(f)); top = performance.now(); }
    // les braises se resserrent : la grille aussi, sinon chaque case finit pleine et la recherche ralentit
    if (q >= palier) { palier *= 2; CEL *= Math.SQRT1_2; tete.fill(-1); for (let o = 0; o < q; o++) { const h = hach(Math.floor(P[o * 3] / CEL), Math.floor(P[o * 3 + 1] / CEL), Math.floor(P[o * 3 + 2] / CEL)); suite[o] = tete[h]; tete[h] = o; } }
    const z = R() * s; const gd = z / s * NG_ | 0; let a = guide[gd], b = guide[gd + 1]; while (a < b) { const m = (a + b) >> 1; cum[m] < z ? a = m + 1 : b = m; }
    let u = R(), w = R(); if (u + w > 1) { u = 1 - u; w = 1 - w; } const i = idx[a * 3], j = idx[a * 3 + 1], k = idx[a * 3 + 2];
    for (let d = 0; d < 3; d++) W3[d] = pos[i * 3 + d] * (1 - u - w) + pos[j * 3 + d] * u + pos[k * 3 + d] * w;
    const ec = Math.min(CEL, .40 * Math.sqrt(s / Math.max(q, 6000) / dens[a])), ec2 = ec * ec, cx = Math.floor(W3[0] / CEL), cy = Math.floor(W3[1] / CEL), cz = Math.floor(W3[2] / CEL); let libre = true;
    for (let e = 0; e < 27 && libre; e++) for (let o = tete[hach(cx + e % 3 - 1, cy + (e / 3 | 0) % 3 - 1, cz + (e / 9 | 0) - 1)]; o >= 0; o = suite[o]) { const x = P[o * 3] - W3[0], y = P[o * 3 + 1] - W3[1], zz = P[o * 3 + 2] - W3[2]; if (x * x + y * y + zz * zz < ec2) { libre = false; break; } }
    if (!libre) continue; const h = hach(cx, cy, cz); suite[q] = tete[h]; tete[h] = q;
    for (let d = 0; d < 3; d++) { P[q * 3 + d] = W3[d]; Nn[q * 3 + d] = (nor[i * 3 + d] * (1 - u - w) + nor[j * 3 + d] * u + nor[k * 3 + d] * w) * 127; }
    M[q * 4] = mat[i]; M[q * 4 + 1] = ao[i]; M[q * 4 + 2] = R() * 255; ecart[q] = Math.sqrt(s / dens[a]); q++;
  }
  for (let i = 0; i < q; i++) { G[i * 2] = i / q * 65535; G[i * 2 + 1] = Math.min(1, ecart[i] / Math.sqrt(q) / .02) * 65535; }
  const ge = new THREE.BufferGeometry(); ge.setDrawRange(0, q); ge.setAttribute("position", new THREE.BufferAttribute(P, 3)); ge.setAttribute("normal", new THREE.BufferAttribute(Nn, 3, true)); ge.setAttribute("aG", new THREE.BufferAttribute(G, 2, true)); ge.setAttribute("aM", new THREE.BufferAttribute(M, 4));
  // La matière de la Nuée : des braises opaques, cendre et ambre, qui se détachent, s'éteignent et renaissent.
  // Le tirage étant progressif, chaque braise sait si elle est de trop à cette distance : le grain garde la même taille à l'écran, de loin comme de près.
  const me = new THREE.ShaderMaterial({ uniforms: U, vertexShader: AILES + BRUIT + `attribute vec4 aM;attribute vec2 aG;uniform float uPx,uNait,uDem,uZoom,uProj,uRap;uniform vec3 uAccent,uChaud,uVent,uYx[2];varying vec3 vC;
    float h1(float n){return fract(sin(n*91.345)*47453.5453);}
    void main(){float m=aM.x,s=aM.z/255.+position.x*7.+position.y*3.,s2=h1(s+1.3),s3=h1(s*3.7+5.),ao=aM.y/255.;ao*=ao;vec3 P=position,n0=normal;
      {float z=-(modelViewMatrix*vec4(P,1.)).z,e=aG.y*.02*1.15*uProj/z/max(.86*uPx,1.3);if(aG.x>e*e*1.1){gl_Position=vec4(9.,9.,9.,1.);gl_PointSize=1.;vC=vec3(0.);return;}}
      bool plume=m>4.5&&m<5.5,hibou=P.x>.24&&P.y>1.6,or=m>.5&&m<1.5,gorg=m>6.5&&m<8.5,ecu=P.y<.62&&P.x>-.09&&P.z>.2;
      // Où la matière se défait : le panache, le bout des ailes, l'ourlet, les mèches, puis des trouées qui voyagent sur le corps.
      float A,ha=0.;float trou=smoothstep(.10,.62,sn(P*vec3(3.6,2.6,3.6)+vec3(3.,-uT*.13,uT*.09)));
      if(plume){ha=smoothstep(1.76,1.93,P.y);A=.08+.25*ha;}else if(hibou){ha=smoothstep(.12,.30,length(P-uOwl));A=m>11.5&&m<12.5?0.:.0015+.030*ha*ha;}
      else if(ecu)A=.004+.05*trou*(gorg||or?0.:1.);else if(or||m>9.5&&m<10.5)A=.004+.05*trou;else if(m>2.5&&m<3.5)A=.012+.12*trou+.20*smoothstep(.80,.60,P.y);
      else if(m>3.5&&m<4.5)A=.01+.10*smoothstep(1.6,1.38,P.y);else if(m>11.5)A=0.;else A=.012+.13*trou*(P.y>1.45&&P.x>-.05?.25:1.);
      float cad=.15+.20*h1(s*41.3),q=fract(uT*cad+s*13.),ne=smoothstep(s2*.65,s2*.65+.35,uNait);
      vec3 f=P*5.+vec3(0,-uT*.35,0);vec3 rem=vec3(sn(f),sn(f+17.),sn(f+31.));vec3 vent=plume?vec3(-.38,1.,-.35):hibou?vec3(-.8,.15,-.4):vec3(-.55,.75,-.1);
      P=vol(P,m)+(n0*.35+vent*(.35+.9*q)+rem*.55)*A*q*(.45+1.1*s3*s3);
      float an=s2*6.283+(1.-ne)*3.;P+=(1.-ne)*(vec3(cos(an),h1(s*9.)*1.4-.5,sin(an))*(.25+.8*s3)+rem*.2);
      vec4 p=modelViewMatrix*vec4(P,1.);vec3 n=normalize(normalMatrix*n0),v=normalize(-p.xyz);float face=dot(n,v);if((m>1.5&&m<5.5||hibou)&&face<0.){n=-n;face=-face;}
      float usure=smoothstep(.02,.16,A*q),loin=smoothstep(.03,.15,A*q);n=normalize(mix(n,vec3(-.2,.3,1.),loin*.7));
      float dif=max(0.,dot(n,normalize(vec3(-.62,.62,.62))));dif=dif*.92+.08*max(0.,n.z);if(!or&&!gorg)dif=mix(dif,dif*dif,.75);float cont=pow(1.-clamp(n.z,0.,1.),2.4),dr=max(0.,dot(n,normalize(vec3(.95,.1,-.12))));
      vec3 T=uAccent,ce=vec3(.74,.655,.56),alb;float em=0.;
      if(m<.5)alb=mix(T*.70,ce,smoothstep(.02,.45,dif));else if(or){alb=T*1.25;em=.42;}else if(m<2.5)alb=mix(ce*.20,T*.34,.6);else if(m<3.5)alb=ce*1.12;else if(m<4.5)alb=mix(ce*.24,T*.25,.4);
      else if(plume){alb=mix(uChaud,T,smoothstep(0.,.55,ha))*.8;em=1.25-ha*.75;}else if(m<6.5)alb=mix(ce*.05,T*.09,.6);else if(m<7.5){alb=mix(T*1.1,uChaud,.12);em=.06;}else if(m<9.5)alb=mix(ce*.35,T*.55,.6);else if(m<10.5)alb=ce*1.35;
      else if(m<11.5){alb=mix(ce*.80,T*1.1,.25+.75*ha);em=ha*.25;}else if(m<12.5)alb=ce;else alb=T*.55;
      vec3 c=alb*dif*(m<.5?1.05:1.45)*mix(m<.5?.45:.18,1.,ao)+T*(cont*.34+dr*.80)*mix(m<.5?.6:.25,1.,ao)*(ecu?.22:1.)+T*em*.6*mix(.5,1.,ao);
      float veine=smoothstep(.14,0.,abs(sn(position*vec3(4.2,3.,4.2)+vec3(0,-uT*.10,uT*.05))))*smoothstep(-.1,.5,sn(position*2.2+vec3(4.,uT*.07,0)));if(!ecu)c+=T*veine*.55;
      if(m<.5||m>12.5){vec3 a=(position-uYx[0])*vec3(1.,1.5,.6),b=(position-uYx[1])*vec3(1.,1.5,.6);float o=min(length(a),length(b));c=c*mix(.10,1.,smoothstep(.010,.030,o))+T*.55*exp(-o*o*2600.);}
      c=mix(c,plume||s3>.45?T*(.45+.7*s2):c,usure*.85);
      if(m>7.5&&m<8.5)c=vec3(1.,.07,.02)*mix(.9,2.4+1.2*sin(uT*5.),uDem);if(m>11.5&&m<12.5)c=hibou?mix(T*2.1+uChaud*.25,vec3(.012,.008,.004),smoothstep(.86,.91,dot(n0,vec3(-.218,.05,.975)))):uChaud*2.4;
      c+=uChaud*(1.-ne)*.35;
      vec4 g=projectionMatrix*p;vec2 e=g.xy/g.w-uVent.xy;e.x*=uRap;float pr=uVent.z*exp(-dot(e,e)*70.);g.xy+=normalize(e+1e-4)*vec2(1./uRap,1.)*pr*(.02+.07*s3)*g.w;c+=T*pr*.35;
      float px=aG.y*.02*1.15*uProj/-p.z,mini=max(.86*uPx,1.3),vis=clamp(px*px/(mini*mini),.0004,1.),t=min(px/sqrt(vis),mini*2.6);bool serre=position.y>1.47&&!plume&&!hibou||hibou&&length(P-uOwl)<.12;if(serre)t*=1.32;
      t*=(.72+.62*s2*s2+.5*step(.975,s3))*(1.-smoothstep(vis*.86,vis,aG.x)*step(vis,.999));t*=mix(1.,smoothstep(0.,.08,q)*(1.-smoothstep(.45,1.,q)),smoothstep(.01,.06,A));t*=smoothstep(-.10,.10,max(face,loin));
      gl_Position=t<.6?vec4(9.,9.,9.,1.):g;gl_PointSize=t;vC=min(c,vec3(2.4));}`,
    fragmentShader: `varying vec3 vC;void main(){vec2 q=gl_PointCoord*2.-1.;float d=dot(q,q);if(d>1.)discard;gl_FragColor=vec4(vC*(1.-.40*d),1.);}` });
  monde.add(new THREE.Points(ge, me));

  // Étoiles maîtresses : 31 règles sur la tranche du bouclier, trois portes, deux yeux ; ciel et poussière au sol, sans donnée.
  const att = Object.values(ATTACHES), NG = 31 + 3 + 2 + 90 + 260 + att.length + 2, gp = new Float32Array(NG * 3), gc = new Float32Array(NG * 3), gs = new Float32Array(NG), pt = (i, p, c, t) => { gp.set(p, i * 3); gc.set(c, i * 3); gs[i] = t; };
  const axe = [I.axes[2], I.axes[5], I.axes[8]];
  for (let i = 0; i < 90; i++) { const a = R() * 6.283, r = 1.3 + R() * 1.4; pt(36 + i, [Math.sin(a) * r, -.1 + R() * 2.3, -1 - R() * 1.6], [.34, .36, .46], 3 + R() * 4); }
  for (let i = 0; i < 260; i++) { const a = R() * 6.283, r = Math.sqrt(R()) * .95; pt(126 + i, [Math.sin(a) * r - .02, -.085 + .01 * R(), Math.cos(a) * r * .8 + .1], [.50 - r * .28, .30 - r * .16, .14], 2.6 + R() * 2.6); }
  att.forEach((p, i) => pt(386 + i, p, [.85, .74, .55], 13));
  // Son regard, comme celui d'Hermès : deux braises au centre des yeux (la taille est refaite à chaque image, selon la vue).
  const oeilDe = i => mat[i] === 12 && Math.hypot(pos[i * 3] - I.tete[0], pos[i * 3 + 1] - I.tete[1], pos[i * 3 + 2] - I.tete[2]) < .2; // la chouette a les siens
  const yeux = [[0, 0, 0, 0], [0, 0, 0, 0]], mx = (() => { let a = 9, b = -9; for (let i = 0; i < I.n; i++) if (oeilDe(i)) { a = Math.min(a, pos[i * 3]); b = Math.max(b, pos[i * 3]); } return (a + b) / 2; })();
  for (let i = 0; i < I.n; i++) if (oeilDe(i)) { const y = yeux[pos[i * 3] < mx ? 0 : 1]; y[0] += pos[i * 3]; y[1] += pos[i * 3 + 1]; y[2] = Math.max(y[2], pos[i * 3 + 2]); y[3]++; }
  yeux.forEach((y, k) => pt(NG - 2 + k, [y[0] / y[3], y[1] / y[3], y[2] + .004], [2.2, 1.75, 1.15], 10)); yeux.forEach((y, k) => U.uYx.value[k].set(y[0] / y[3], y[1] / y[3], y[2]));
  const gg = new THREE.BufferGeometry(); for (const [n, a, d] of [["position", gp, 3], ["aC", gc, 3], ["aS", gs, 1]]) gg.setAttribute(n, new THREE.BufferAttribute(a, d));
  const mg = new THREE.ShaderMaterial({ uniforms: U, transparent: true, depthWrite: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, vertexShader: AILES + `attribute vec3 aC;attribute float aS;uniform float uPx,uE,uNait,uZoom;varying vec3 vC;varying float vG;
    void main(){vec4 p=modelViewMatrix*vec4(vol(position,0.),1.);p.z+=aC.x>2.?.05:.02;gl_Position=projectionMatrix*p;gl_PointSize=uPx*aS*clamp(uE/520.,.72,1.9);vC=aC*uNait*(aS>12.5&&aS<13.5?1.-.85*uZoom:1.);vG=step(18.,aS);}`,
    fragmentShader: `varying vec3 vC;varying float vG;void main(){vec2 q=(gl_PointCoord-.5)*2.;float d=length(q),c=exp(-d*d*(vG>.5?38.:9.)),e=vG*(exp(-abs(q.x)*34.)*exp(-abs(q.y)*4.)+exp(-abs(q.y)*34.)*exp(-abs(q.x)*4.))*.55*smoothstep(1.,.4,d)+vG*.10*exp(-d*d*5.);gl_FragColor=vec4(vC*(c*1.5+e)+vec3(c*c*c)*vG*.7,0.);}` });
  const pg = new THREE.Points(gg, mg); pg.frustumCulled = false; monde.add(pg);
  // Fils des portes : ce qui entre ou sort passe par le regard de la Gorgone.
  const NF = 40, fp = new Float32Array(3 * NF * 3), fa = new Float32Array(3 * NF * 2), cible = I.yeux[0].map((x, i) => (x + I.yeux[1][i]) / 2 + axe[i] * .05);
  I.portes.forEach((p, k) => { const mid = p.map((x, i) => (x + cible[i]) / 2); mid[2] = Math.max(p[2], cible[2]) + .34; if (k === 2) mid[1] -= .12; for (let i = 0; i < NF; i++) { const t = i / (NF - 1), o = (k * NF + i); for (let d = 0; d < 3; d++) fp[o * 3 + d] = p[d] * (1 - t) ** 2 + 2 * mid[d] * t * (1 - t) + cible[d] * t * t; fa[o * 2] = t; fa[o * 2 + 1] = k; } });
  const gf = new THREE.BufferGeometry(); gf.setAttribute("position", new THREE.BufferAttribute(fp, 3)); gf.setAttribute("aF", new THREE.BufferAttribute(fa, 2)); const uP = { value: [0, 1, 2].map(() => new THREE.Vector4()) };
  const mf = new THREE.ShaderMaterial({ uniforms: { ...U, uP }, transparent: true, depthWrite: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, vertexShader: `attribute vec2 aF;uniform float uPx,uE,uT,uNait;uniform vec4 uP[3];varying vec3 vC;void main(){vec4 z=uP[int(aF.y+.5)];float q=fract(aF.x-uT*.28+aF.y*.3),pa=z.w*smoothstep(.80,1.,q);vC=z.rgb*(.20+pa*1.1)*sin(clamp(aF.x,.03,.97)*3.1416)*uNait*step(.001,z.w);gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);gl_PointSize=uPx*clamp(uE/520.,.8,1.7)*(1.7+pa*2.4);}`, fragmentShader: `varying vec3 vC;void main(){float d=length(gl_PointCoord-.5)*2.;gl_FragColor=vec4(vC*smoothstep(1.,.1,d),0.);}` });
  monde.add(new THREE.Points(gf, mf));

  // Traits : arrêtés un peu avant chaque étoile, avec un éclat qui les parcourt lentement ; un second réseau relie les règles entre elles.
  const NT = TRAITS.length, lp = new Float32Array((NT + 31) * 6), la = new Float32Array((NT + 31) * 6), bout = x => ATTACHES[x] ?? I.portes[+x], trait = (i, a, b, jeu, anneau) => { for (let k = 0; k < 2; k++) { const f = k ? 1 - jeu : jeu; for (let d = 0; d < 3; d++) lp[i * 6 + k * 3 + d] = a[d] + (b[d] - a[d]) * f; la.set([k, i, anneau], i * 6 + k * 3); } };
  TRAITS.forEach(([a, b], i) => trait(i, bout(a), bout(b), .09, 0));
  const gl = new THREE.BufferGeometry(); gl.setAttribute("position", new THREE.BufferAttribute(lp, 3)); gl.setAttribute("aL", new THREE.BufferAttribute(la, 3));
  const ml = new THREE.ShaderMaterial({ uniforms: U, transparent: true, depthWrite: false, depthTest: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, vertexShader: AILES + `attribute vec3 aL;varying vec3 vL;void main(){vL=aL;gl_Position=projectionMatrix*modelViewMatrix*vec4(vol(position,0.),1.);}`,
    fragmentShader: `uniform float uT,uNait,uZoom;varying vec3 vL;void main(){float e=fract(uT*.05-vL.y/${NT}.)*${NT}.-0.,d=e-vL.x*1.;float ec=exp(-d*d*14.);vec3 c=mix(vec3(.90,.70,.42)*(.20+.8*ec)*(1.-uZoom*.75),vec3(1.,.66,.28)*.16,vL.z);gl_FragColor=vec4(c*smoothstep(.75,1.,uNait),0.);}` });
  const lignes = new THREE.LineSegments(gl, ml); lignes.frustumCulled = false; monde.add(lignes);

  // Lueur : la même pyramide que la Nuée (4 octets par point). La sortie s'ajoute au fond de la carte, qui reste visible.
  const n0 = v => ({ value: v }), compact = { format: THREE.RGBFormat, type: THREE.UnsignedInt101111Type, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, generateMipmaps: false }, scene = new THREE.WebGLRenderTarget(4, 4, { ...compact, depthBuffer: true }), pyr = Array.from({ length: lueur ? 5 : 0 }, () => new THREE.WebGLRenderTarget(4, 4, { ...compact, depthBuffer: false }));
  const plein = (frag, u, plus = {}) => new FullScreenQuad(new THREE.ShaderMaterial({ uniforms: u, depthTest: false, depthWrite: false, toneMapped: false, vertexShader: "varying vec2 v;void main(){v=position.xy*.5+.5;gl_Position=vec4(position.xy,0.,1.);}", fragmentShader: "varying vec2 v;uniform sampler2D t;uniform vec2 d;" + frag, ...plus }));
  const uB = { t: n0(null), d: n0(new THREE.Vector2()), seuil: n0(0) }, uH = { t: n0(null), d: n0(new THREE.Vector2()) }, uI = { t: n0(null), d: n0(new THREE.Vector2()), l: n0(null) };
  const descend = plein("uniform float seuil;vec3 s(vec2 o){vec3 c=min(texture2D(t,v+o*d).rgb,vec3(6.));return seuil>0.?c*smoothstep(seuil,seuil+.25,max(c.r,max(c.g,c.b))):c;}void main(){gl_FragColor=vec4((s(vec2(0))*4.+s(vec2(-1,-1))+s(vec2(1,-1))+s(vec2(-1,1))+s(vec2(1,1)))/8.,1.);}", uB);
  const remonte = plein("vec3 s(vec2 o){return texture2D(t,v+o*d).rgb;}void main(){gl_FragColor=vec4(.85*(s(vec2(-2,0))+s(vec2(2,0))+s(vec2(0,2))+s(vec2(0,-2))+2.*(s(vec2(-1,1))+s(vec2(1,1))+s(vec2(-1,-1))+s(vec2(1,-1))))/12.,1.);}", uH, { blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, transparent: true });
  const finale = plein("uniform sampler2D l;vec3 aces(vec3 x){return clamp(x*(2.51*x+.03)/(x*(2.43*x+.59)+.14),0.,1.);}void main(){vec3 c=(texture2D(t,v).rgb" + (lueur ? "+texture2D(l,v).rgb*.30" : "") + ")*smoothstep(1.,.93,v.y)*smoothstep(0.,.05,v.y);gl_FragColor=vec4(pow(aces(c*.80),vec3(1./2.2)),0.);}", uI);
  const image = () => {
    rd.setRenderTarget(scene); rd.clear(); rd.render(sc, cam);
    pyr.forEach((p, i) => { const de = i ? pyr[i - 1] : scene; uB.t.value = de.texture; uB.d.value.set(1 / de.width, 1 / de.height); uB.seuil.value = i ? 0 : .72; rd.setRenderTarget(p); descend.render(rd); });
    for (let i = pyr.length - 1; i > 0; i--) { uH.t.value = pyr[i].texture; uH.d.value.set(.7 / pyr[i].width, .7 / pyr[i].height); rd.setRenderTarget(pyr[i - 1]); remonte.render(rd); }
    rd.setRenderTarget(null); uI.t.value = scene.texture; if (lueur) uI.l.value = pyr[0].texture; finale.render(rd);
  };

  const VUES = { silhouette: [.0, .90, .1, 5.45], visage: [I.tete[0] + .01, I.tete[1] + .035, I.tete[2], 1.45], chouette: [I.chouette[0], I.chouette[1] + .02, I.chouette[2], 1.75], bouclier: [I.bouclier[0], I.bouclier[1] + .01, I.bouclier[2], 2.1] };
  let etat = null, t = 0, vue = "silhouette", W = 1, H = 1, lacet = 0, tang = 0, vl = 0, prise = null, repos = 9; const oeil = new THREE.Vector4(...VUES.silhouette), LAB = [];
  const tmp = new THREE.Vector3(), ecran = p => { tmp.set(...p).applyMatrix4(monde.matrixWorld).project(cam); return [(tmp.x + 1) / 2 * W, (1 - tmp.y) / 2 * H, tmp.z]; };
  return {
    combien: q, maj(e) {
      etat = e; LAB.length = 0; const { regles, humaines, seules } = e.anneaux, n = Math.min(31, regles);
      for (let i = 0; i < 31; i++) { const h = i < humaines, l = !h && i < humaines + seules, a = i * 2 * Math.PI / Math.max(1, n), r = I.regles[0], c = I.bouclier; const X = [I.axes[0], I.axes[3], I.axes[6]], Y = [I.axes[1], I.axes[4], I.axes[7]], p = c.map((v, d) => v + .332 * (X[d] * Math.sin(a) + Y[d] * Math.cos(a)) - .034 * axe[d]); pt(i, i < n ? p : [0, -9, 0], h ? [.34, .09, 1] : l ? [.05, .62, .13] : [1, .30, .02], 15); if (i < n) LAB.push({ p, l: h ? "Règle toujours soumise à ton accord" : l ? "Règle qui passe seule" : "Règle qui demande selon le niveau", r: 12 }); }
      for (let i = 0; i < 31; i++) { const j = (i + 1) % Math.max(1, n), a = [...gp.slice(i * 3, i * 3 + 3)]; trait(NT + i, a, i < n ? [...gp.slice(j * 3, j * 3 + 3)] : a, .2, 1); } gl.attributes.position.needsUpdate = true; gl.attributes.aL.needsUpdate = true;
      e.portes.forEach((p, k) => { const c = REGIME[p.regime]; pt(31 + k, I.portes[k], c, 46); uP.value[k].set(...c, p.regime === "ouverte" ? 1 : p.regime === "accord" ? .25 : 0); LAB.push({ p: I.portes[k], l: `${p.nom} : ${p.detail}`, porte: k, r: 22 }); });
      I.yeux.forEach((p, k) => { pt(34 + k, p.map((x, d) => x + axe[d] * .012), [1, .16, .08], 24); LAB.push({ p, l: e.demande ? "Une demande attend ta décision" : "Rien n'attend ta décision", r: 16 }); });
      for (const a of ["position", "aC", "aS"]) gg.attributes[a].needsUpdate = true;
    },
    pas(dt, calme = false) {
      t += dt; repos += dt; U.uT.value = calme ? 1.2 : t; U.uNait.value = Math.min(1, calme ? 1 : t / 2.2); U.uDem.value += ((etat?.demande ? 1 : 0) - U.uDem.value) * Math.min(1, dt * 4);
      const k = 1 - Math.exp(-dt * 4.5), c = VUES[vue]; for (const [i, a] of ["x", "y", "z", "w"].entries()) oeil[a] += (c[i] - oeil[a]) * k; const large = W / H, z = oeil.w * (vue === "silhouette" ? Math.max(1, .77 / large) : Math.max(1, .9 / large));
      if (!prise) { lacet += vl * dt; vl *= Math.exp(-dt * 3); if (repos > 2.5) lacet += (0 - lacet) * Math.min(1, dt * .9); tang += (0 - tang) * Math.min(1, dt * .9); }
      const a = lacet + (calme ? 0 : Math.sin(t * .32) * (vue === "silhouette" ? .24 : .16)); cam.position.set(oeil.x + Math.sin(a) * Math.cos(tang) * z, oeil.y + Math.sin(tang) * z + .03, oeil.z + Math.cos(a) * Math.cos(tang) * z); cam.lookAt(oeil.x, oeil.y, oeil.z);
      const y = etat?.demande && !calme ? .5 + .5 * Math.sin(t * 5) : 0; for (let i = 0; i < 2; i++) { gs[34 + i] = etat?.demande ? 40 + 26 * y : 19; } const cl = !calme && t % 4.7 < .13 ? .1 : 1; gs[NG - 2] = gs[NG - 1] = (5 + 19 * U.uZoom.value) * cl; gg.attributes.aS.needsUpdate = true; U.uZoom.value = Math.max(0, Math.min(1, (5.2 - oeil.w) / 3)); const vz = U.uVent.value; vz.z = Math.max(0, vz.z - dt * 1.1); image();
    },
    taille(w, h, p = px) { W = w; H = h; U.uPx.value = p; rd.setPixelRatio(p); rd.setSize(w, h, false); cam.aspect = w / h; cam.updateProjectionMatrix(); U.uE.value = Math.min(h, w / .77); const L = Math.floor(w * p), Q = Math.floor(h * p); U.uRap.value = w / h; U.uProj.value = Q / 2 / Math.tan(cam.fov * Math.PI / 360); scene.setSize(L, Q); pyr.forEach((x, i) => x.setSize(Math.max(1, L >> i + 1), Math.max(1, Q >> i + 1))); },
    vue(v) { vue = v; repos = 9; }, laquelle: () => vue, accent(c) { U.uAccent.value.set(c); U.uChaud.value.set(c).lerp(new THREE.Color(1, .93, .8), .6); },
    tourne(dx, dy) { prise = 1; repos = 0; lacet -= dx * .008; vl = -dx * .008 * 40; tang = Math.max(-.35, Math.min(.6, tang + dy * .005)); }, lache() { prise = null; repos = 0; },
    portes: () => I.portes.map(ecran), touche(x, y) { U.uVent.value.set(x / W * 2 - 1, 1 - y / H * 2, 1); let m = null, d0 = 1; for (const l of LAB) { const [a, b] = ecran(l.p), d = Math.hypot(a - x, b - y) / l.r; if (d < d0) { d0 = d; m = { ...l, x: a, y: b }; } } return m; },
    fige(a, tt) { lacet = a; repos = 0; t = tt ?? t; }, detruire() { g.dispose(); ge.dispose(); gg.dispose(); gf.dispose(); gl.dispose(); [cache, me, mg, mf, ml].forEach(m => m.dispose()); [scene, ...pyr, descend, remonte, finale].forEach(x => x.dispose()); rd.dispose(); rd.forceContextLoss(); },
  };
}

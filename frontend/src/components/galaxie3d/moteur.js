// @ts-nocheck — le contrat public est dans `moteur.d.ts`.
/**
 * La mémoire en galaxie photographiée : gaz et poussière en volume, amas, et 5 795 vraies étoiles, une par souvenir.
 * Sens conservé de la galaxie-horloge : le rayon est l'âge de la dernière activité, le bras est la famille, l'éclat dit la fraîcheur.
 * Gaz, poussière et étoiles de fond sont un décor : ils suivent le volume des familles, ils ne représentent aucun souvenir.
 */
import * as THREE from "three";
import { FullScreenQuad } from "three/examples/jsm/postprocessing/Pass.js";

const RM = 10, R0 = .95, NB = 5, ENROULE = 1.55;
// Le disque n'est pas une assiette : ses bords se relèvent d'un côté, plongent de l'autre, et sa surface ondule.
const GAUCHI = `float gauchi(vec2 p){float r=length(p);return .55*smoothstep(3.5,11.,r)*(p.x*.8+p.y*.6)/max(r,.01)+.13*sin(p.x*1.1+1.3)*sin(p.y*.9+.4)*smoothstep(1.,3.5,r);}`;
const gauchi = (x, z) => { const r = Math.hypot(x, z), l = (a, b, v) => { v = Math.min(1, Math.max(0, (v - a) / (b - a))); return v * v * (3 - 2 * v); }; return .55 * l(3.5, 11, r) * (x * .8 + z * .6) / Math.max(r, .01) + .13 * Math.sin(x * 1.1 + 1.3) * Math.sin(z * .9 + .4) * l(1, 3.5, r); };
const h01 = n => { let x = Math.imul(Math.round(n * 100) ^ 0x9e3779b9, 0x85ebca6b); x = Math.imul(x ^ x >>> 13, 0xc2b2ae35); return ((x ^ x >>> 16) >>> 0) / 4294967296; };
const BRUIT = /* glsl */`
float h2(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float vn(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*f*(f*(f*6.-15.)+10.);return mix(mix(h2(i),h2(i+vec2(1,0)),f.x),mix(h2(i+vec2(0,1)),h2(i+vec2(1,1)),f.x),f.y);}
float fbm(vec2 p){float a=.5,s=0.;mat2 m=mat2(.8,.6,-.6,.8);for(int i=0;i<7;i++){s+=a*vn(p);p=m*p*2.07+7.3;a*=.52;}return s;}
float crete(vec2 p){float a=.5,s=0.,w=1.;mat2 m=mat2(.8,.6,-.6,.8);for(int i=0;i<7;i++){float n=1.-abs(vn(p)*2.-1.);n*=n;s+=a*n*w;w=clamp(n*1.6,0.,1.);p=m*p*2.11+3.1;a*=.52;}return s;}`;

/** Place chaque souvenir. `graine` vient de l'identifiant : un souvenir garde sa place quand le graphe change. */
function placer(d, rayonDe) {
  const { n, fam, age, amas, deg, liens, graine } = d;
  // Rayon : mi-échelle logarithmique, mi-rang. En log pur, les souvenirs importés ensemble (38 à 65 jours) s'écrasaient sur un seul anneau.
  const tri = [...age].filter(a => a < 65535).sort((a, b) => a - b), rang = a => { let i = 0, j = tri.length; while (i < j) { const m = (i + j) >> 1; tri[m] < a ? i = m + 1 : j = m; } return i / Math.max(1, tri.length); };
  const xlog = h => Math.min(1, Math.log(Math.max(h, .08) / .08) / Math.log(1600 / .08)), rayon = rayonDe ?? (h => R0 + (RM * .93 - R0) * Math.min(1, .42 * xlog(h) + .58 * Math.pow(rang(h * 10), .62)));
  const pos = new Float32Array(n * 3), ray = new Float32Array(n), vol = [0, 0, 0, 0, 0]; for (let i = 0; i < n; i++) vol[fam[i]]++;
  const g = i => (h01(i) + h01(i + .31) + h01(i + .77) - 1.5) / 1.5;
  for (let i = 0; i < n; i++) {
    const q = graine[i], c = graine[amas[i]], sans = age[i] === 65535, r = sans ? RM * (1.0 + .13 * h01(q + 9)) : Math.max(R0, rayon(age[i] / 10) + g(q + 5) * (.22 + .30 / (1 + rayon(age[i] / 10)))), large = .16 + .42 * Math.sqrt(Math.min(1, vol[fam[i]] / Math.max(...vol)));
    const off = g(c * 1.7 + 2) * large + g(q + 1) * (deg[i] > 40 ? .02 : (.05 + .10 * h01(c)) * (1 + 2.6 / r)), a = fam[i] * 2 * Math.PI / NB + ENROULE * Math.log(r / R0) + off + (sans ? g(q + 4) * .5 : 0);
    ray[i] = r; const x = Math.cos(a) * r, z = Math.sin(a) * r; pos.set([x, gauchi(x, z) + g(q + 3) * (.16 + .55 * Math.exp(-r / 1.6)) + g(c + 8) * .17, z], i * 3);
  }
  return { n, fam, age, amas, deg, liens, pos, ray, vol, rayon };
}
export const eclat = h => h === null ? 0 : Math.max(0, Math.min(1, 1 - Math.log(Math.max(h, .08) / .08) / Math.log(168 / .08)));

export function creerGalaxie(toile, donnees, figures, { decor = 170000, texture = 1024, pasGaz = 30, echelleGaz = .5, px = Math.min(devicePixelRatio, 1.5), lueur = true, petit = false, couleurs = {} } = {}) {
  let D = placer(donnees); const VM = Math.max(1, ...D.vol), rd = new THREE.WebGLRenderer({ canvas: toile, antialias: false, alpha: false, stencil: false, depth: false, powerPreference: "low-power" }); rd.autoClear = false;
  const cam = new THREE.PerspectiveCamera(38, 1, .02, 120), sc = new THREE.Scene(), u = v => ({ value: v }), V = (a, b, c) => new THREE.Vector3(a, b, c), C = c => new THREE.Color(c);
  const U = { uT: u(0), uPx: u(px), uH: u(800), uNait: u(0), uBraise: u(C(couleurs.braise ?? "#c8501a")), uOr: u(C(couleurs.or ?? "#e68e0d")), uBlanc: u(C(couleurs.blanc ?? "#fff1dd")), uCendre: u(C(couleurs.cendre ?? "#a79c92")), uDisque: u(null), uChoix: u(-1), uFoc: u(0), uNova: u(new THREE.Vector4(0, 0, 0, 9)), uExp: u(1.25), uLi: u(1) };
  const compact = { format: THREE.RGBFormat, type: THREE.UnsignedInt101111Type, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, generateMipmaps: false, depthBuffer: false };
  const plein = (frag, uni, plus = {}) => new FullScreenQuad(new THREE.ShaderMaterial({ uniforms: uni, depthTest: false, depthWrite: false, toneMapped: false, vertexShader: "varying vec2 v;void main(){v=position.xy*.5+.5;gl_Position=vec4(position.xy,0.,1.);}", fragmentShader: "varying vec2 v;" + frag, ...plus }));

  // Le disque, calculé une seule fois : gaz, poussière, pouponnières d'étoiles, jeunes étoiles.
  const disque = new THREE.WebGLRenderTarget(texture, texture, { minFilter: THREE.LinearMipmapLinearFilter, magFilter: THREE.LinearFilter, generateMipmaps: true, depthBuffer: false, anisotropy: 4 });
  const cuire = plein(BRUIT + `uniform float uVol[${NB}];
    float bras(float r,float a,float dec,float serre){float s=0.;for(int b=0;b<${NB};b++){float d=a-float(b)*${(2 * Math.PI / NB).toFixed(5)}-${ENROULE}*log(r/${R0})-dec;d=abs(mod(d+3.14159,6.28318)-3.14159);float l=(.17+.30*uVol[b])*serre;s+=(.22+.78*uVol[b])*exp(-d*d/(l*l));}return s;}
    void main(){vec2 p=(v-.5)*25.;float r=length(p)+1e-3;vec2 w=vec2(fbm(p*.55+3.),fbm(p*.55+19.))-.5;vec2 q=p+w*1.5+(vec2(fbm(p*2.1+7.),fbm(p*2.1+41.))-.5)*.45;float rq=length(q)+1e-3,a=atan(q.y,q.x);
      // repère enroulé : les filaments s'étirent le long des bras, comme les tire la rotation
      float t=a-${ENROULE}*log(rq/${R0});vec2 e=vec2(cos(t),sin(t))*2.6+vec2(log(rq)*1.7,log(rq)*.9);
      float B=bras(rq,a,0.,1.),Bi=bras(rq,a,-.17,.62),bord=smoothstep(11.6,7.2,r),ex=exp(-r/4.6);
      float n=fbm(p*1.35+w*2.),f=crete(e*1.5+w*1.2),fin=crete(p*1.15+w*3.);
      float det=crete(p*3.1+w*4.),gaz=(B*(.22+1.5*n*n)+.085)*(ex*1.25+.20)*bord*(.25+1.15*f)*(.55+.9*det);
      float pous=(Bi*1.15+.16*B)*smoothstep(.34,.72,.50*f+.38*fin+.28*det)*bord*smoothstep(.5,1.6,r)*(.45+ex)+(.40*smoothstep(.55,.85,fin)*B+.55*smoothstep(.50,.80,f)*exp(-r*.55)*smoothstep(.35,1.2,r))*bord*ex;
      float nid=smoothstep(.60,.80,fbm(p*2.6+31.))*smoothstep(.35,.9,B)*bord*smoothstep(1.,2.4,r)*(.15+1.3*pow(crete(p*4.5+9.),1.5));
      float jeune=smoothstep(.45,.75,fbm(p*3.4+77.))*B*bord;gl_FragColor=vec4(clamp(gaz,0.,1.),clamp(pous,0.,1.),clamp(nid,0.,1.),clamp(jeune,0.,1.));}`, { uVol: u(D.vol.map(x => Math.sqrt(x / VM))) });
  rd.setRenderTarget(disque); cuire.render(rd); rd.setRenderTarget(null); U.uDisque.value = disque.texture; cuire.dispose();

  const NB_ = 128, br = new Uint8Array(NB_ * NB_ * 2); { let q = 5; for (let i = 0; i < br.length; i++) br[i] = (q = (q * 16807) % 2147483647) >> 8 & 255; }
  const bruit = new THREE.DataTexture(br, NB_, NB_, THREE.RGFormat); bruit.wrapS = bruit.wrapT = THREE.RepeatWrapping; bruit.minFilter = bruit.magFilter = THREE.LinearFilter; bruit.needsUpdate = true;

  // Gaz : lancer de rayons dans l'épaisseur du disque, à demi-résolution. La poussière absorbe, le bleu avant le rouge.
  const cibleGaz = new THREE.WebGLRenderTarget(4, 4, compact), UG = { ...U, uInv: u(new THREE.Matrix4()), uOeil: u(V()) };
  UG.uBr = u(bruit); UG.uPas = u(pasGaz); UG.uSol = u(1);
  const gaz = plein(GAUCHI + `uniform sampler2D uDisque,uBr;uniform mat4 uInv;uniform vec3 uOeil,uBraise,uOr,uBlanc,uCendre;uniform float uT,uNait,uFoc,uSol;uniform int uPas;uniform vec4 uNova;
    vec2 b2(vec2 p){return texture2D(uBr,p/${NB_}.).rg;}
    void main(){vec4 l=uInv*vec4(v*2.-1.,1.,1.);vec3 d=normalize(l.xyz/l.w-uOeil),o=uOeil;float Y=2.6;
      float ia=1./(abs(d.y)<1e-4?1e-4:d.y),ta=(-Y-o.y)*ia,tb=(Y-o.y)*ia,t0=max(0.,min(ta,tb)),t1=max(ta,tb);
      float A=dot(d.xz,d.xz),B=dot(o.xz,d.xz),K=dot(o.xz,o.xz)-138.,q=B*B-A*K;if(q<0.||t1<0.){gl_FragColor=vec4(0.);return;}q=sqrt(q);t0=max(t0,(-B-q)/A);t1=min(t1,(-B+q)/A);if(t1<=t0){gl_FragColor=vec4(0.);return;}
      // plus d'échantillons là où le rayon croise le disque gauchi
      float N=float(uPas),j=fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715)))),tm=clamp(-o.y*ia,t0,t1);tm=clamp((gauchi(o.xz+d.xz*tm)-o.y)*ia,t0,t1);vec3 c=vec3(0.),tr=vec3(1.);float av=t0,m=(tm-t0)/(t1-t0);
      for(int i=0;i<uPas;i++){float x=(float(i)+j)/N;float s=x<m?m-(m-x)*mix(1.,(m-x)/max(m,1e-3),.70):m+(x-m)*mix(1.,(x-m)/max(1.-m,1e-3),.70);float t=t0+(t1-t0)*s;float pas=abs(t-av);av=t;
        vec3 p=o+d*t;float r=length(p.xz);if(r>11.7)continue;float yy=p.y-gauchi(p.xz);
        // volutes : la matière monte et descend en nuages, au lieu d'une nappe d'épaisseur constante
        vec2 n1=b2(p.xz*2.6+yy*vec2(5.,-4.)),n2=b2(p.xz*7.1+yy*vec2(-9.,11.)+31.);float vol=n1.x*.62+n2.x*.38;
        vec2 k=p.xz/25.+.5+(vec2(n1.y,n2.y)-.5)*.013;vec4 T=texture2D(uDisque,k);
        float h=(.20+.020*r+.40*exp(-r*.9))*(.45+1.15*vol),y=yy/h,y2=y*y,mince=y*1.7+(n1.y-.5)*1.7;
        float g=T.r*exp(-y2)*(.50+1.0*vol),po=(T.g*(.55+.9*n2.x)+.09*smoothstep(1.2,2.6,r)*smoothstep(11.,8.,r))*exp(-mince*mince),ni=T.b*exp(-y2*1.8),rb=length(p*vec3(1.,1.4,1.)),bu=exp(-rb*1.35)*smoothstep(2.6,1.2,abs(p.y));
        // éclairage du cœur : la poussière placée entre lui et ce point fait de l'ombre, les faces tournées vers lui s'allument
        vec2 vers=-p.xz/max(r,.01);float om=texture2D(uDisque,k+vers*.022).g+texture2D(uDisque,k+vers*.055).g*.7,jour=exp(-om*1.5),relief=clamp(1.+(T.r-texture2D(uDisque,k+vers*.012).r)*3.2,.35,2.2);
        vec3 em=mix(mix(uCendre,uOr,exp(-r*.34)),uBlanc,.12)*g*1.25*mix(.42,1.25,jour)*relief+mix(uBraise,uOr,.22)*ni*1.7+uBlanc*T.a*exp(-y2*2.)*.16+mix(uOr,uBlanc,.30)*bu*.36*(.75+.5*vol)+uOr*po*jour*exp(-r*.42)*.9;
        em+=uBraise*po*.10;float nv=uNova.w;if(nv<4.){float R=.08+.95*(1.-exp(-nv*1.1)),dn=length(p-uNova.xyz),z=(dn-R*(.62+.75*b2((p.xz-uNova.xz)/max(dn,.02)*3.+p.y*4.).x))/(.035+.03*nv);em+=mix(uOr,uBlanc,exp(-nv))*(exp(-z*z)*4.5*exp(-nv*.9)+exp(-dn*9.)*14.*exp(-nv*2.6));}
        c+=tr*em*pas;tr*=exp(-(po*11.+g*.45)*pas*vec3(.72,1.,1.42));if(tr.g<.02)break;}
      gl_FragColor=vec4(c*uNait*uSol*(1.-.86*uFoc),1.);}`, UG);

  let fond;
  // Étoiles de fond : non résolues une à une, elles donnent le grain du disque, le bulbe et le halo.
  { let s = 7; const R = () => (s = (s * 16807) % 2147483647) / 2147483647, G = () => (R() + R() + R() - 1.5) / 1.5, p = new Int16Array(decor * 4), a = new Uint8Array(decor * 4), GL = Array.from({ length: 26 }, () => { const u1 = R() * 2 - 1, an = R() * 6.283, q = Math.sqrt(1 - u1 * u1), r = 3 + 8.5 * R(); return [Math.cos(an) * q * r, u1 * r * .62 + Math.sign(u1) * .9, Math.sin(an) * q * r, .05 + .10 * R()]; }), tot = D.vol.reduce((x, v) => x + .45 + Math.sqrt(v / VM), 0);
    for (let i = 0; i < decor; i++) { const z = R(); let k = 0, x = 0, y = 0, w = 0;
      if (z < .20) { const r = -Math.log(1 - R() * .985) * .62, u1 = R() * 2 - 1, an = R() * 6.283, q = Math.sqrt(1 - u1 * u1); x = Math.cos(an) * q * r; w = Math.sin(an) * q * r; y = u1 * r * .66; k = 0; }
      else if (z < .245) { const b = GL[R() * GL.length | 0], e = b[3] * Math.pow(R(), 1.7) * 2.4, u1 = R() * 2 - 1, an = R() * 6.283, q = Math.sqrt(1 - u1 * u1); x = b[0] + Math.cos(an) * q * e; y = b[1] + u1 * e; w = b[2] + Math.sin(an) * q * e; k = 2; }
      else if (z < .28) { const r = 1.5 + 11 * R() ** 1.5, u1 = R() * 2 - 1, an = R() * 6.283, q = Math.sqrt(1 - u1 * u1); x = Math.cos(an) * q * r; w = Math.sin(an) * q * r; y = u1 * r * .7; k = 2; }
      else { let r; do r = -Math.log(1 - R() * .96) * 3.7; while (r > 11.3 || r < .3); let b = 0, c = R() * tot; while (b < 4 && (c -= .45 + Math.sqrt(D.vol[b] / VM)) > 0) b++; const inter = R() < .22, an = inter ? R() * 6.283 : b * 2 * Math.PI / NB + ENROULE * Math.log(r / R0) + G() * (.26 + .40 * Math.sqrt(D.vol[b] / VM)) * (1 + .4 * G()); x = Math.cos(an) * r; w = Math.sin(an) * r; y = gauchi(x, w) + G() * (.24 + .025 * r + .4 * Math.exp(-r)) * (R() < .15 ? 2.6 : 1); k = 1; }
      p.set([x * 2300, y * 2300, w * 2300], i * 4); a.set([k, R() * 255, Math.min(255, 14 * Math.pow(R() + .002, -.55)), R() * 255], i * 4); }
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(p, 4)); g.setAttribute("aE", new THREE.BufferAttribute(a, 4)); fond = g;
    const m = new THREE.ShaderMaterial({ uniforms: U, transparent: true, depthTest: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, vertexShader: GAUCHI + `attribute vec4 aE;uniform sampler2D uDisque;uniform float uT,uPx,uH,uNait,uFoc;uniform vec3 uBraise,uOr,uBlanc,uCendre;varying vec3 vC;
      void main(){vec3 P=position/2300.;vec4 p=modelViewMatrix*vec4(P,1.);gl_Position=projectionMatrix*p;float r=length(P.xz),z=-p.z,L=aE.z/255.,c=aE.y/255.;vec4 T=texture2D(uDisque,P.xz/25.+.5);
        float des=sign(P.y-gauchi(P.xz))*sign(cameraPosition.y),ab=exp(-T.g*(des>0.?1.2:4.5)*(aE.x>.5&&aE.x<1.5?1.:.6));vec3 col=aE.x<.5?mix(uOr,uBlanc,.35+.5*c):aE.x>1.5?mix(uCendre,uOr,c*.5):mix(mix(uCendre,uBlanc,c),mix(uBraise,uOr,c),step(.80,aE.w/255.)*.9);
        float d=aE.x>.5&&aE.x<1.5?.45+1.9*T.r+1.8*T.a:1.,taille=uPx*(uH/900.)*(.75+2.4*L*L)*clamp(14./z,.6,2.6);float f=min(1.,taille/1.15);
        gl_PointSize=max(1.15,taille);vC=col*(.20+1.9*L)*d*ab*f*f*uNait*(1.-.6*uFoc)*smoothstep(.05,.5,z)*(aE.x>1.5?.75:1.);}`, fragmentShader: `varying vec3 vC;void main(){float d=length(gl_PointCoord-.5)*2.;gl_FragColor=vec4(vC*smoothstep(1.,.1,d),0.);}` });
    const o = new THREE.Points(g, m); o.frustumCulled = false; sc.add(o); }

  // Les souvenirs. Taille : nombre de liens. Couleur et éclat : fraîcheur. Croix de diffraction : actifs du jour et grands carrefours.
  const gs = new THREE.BufferGeometry(); let E, allume, poids;
  const semer = () => {
    E = new Float32Array(D.n * 3); const EX = new Float32Array(D.n * 2); allume = new Float32Array(D.n).fill(1); poids = new Float32Array(D.n).fill(1);
    for (let i = 0; i < D.n; i++) { const sans = D.age[i] === 65535; E.set([eclat(sans ? null : D.age[i] / 10), Math.log2(1 + D.deg[i]) / 9.8, sans ? 1 : 0], i * 3); EX.set([i, sans ? 1 : (D.ray[i] - R0) / (RM - R0)], i * 2); }
    gs.dispose(); for (const [k, a, t] of [["position", D.pos, 3], ["aE", E, 3], ["aI", EX, 2], ["aL", allume, 1]]) gs.setAttribute(k, new THREE.BufferAttribute(a, t));
  }; semer();
  const ms = new THREE.ShaderMaterial({ uniforms: U, transparent: true, depthTest: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, vertexShader: `attribute vec3 aE;attribute vec2 aI;attribute float aL;uniform sampler2D uDisque;uniform float uT,uPx,uH,uNait,uChoix,uFoc;uniform vec3 uBraise,uOr,uBlanc,uCendre;varying vec3 vC,vK;varying vec2 vS;
    void main(){vec4 p=modelViewMatrix*vec4(position,1.);gl_Position=projectionMatrix*p;float z=-p.z,b=aE.x,g=aE.y,choix=step(abs(aI.x-uChoix),.5);
      vec3 c=b>.66?mix(uOr,uBlanc,(b-.66)*2.94):b>.33?mix(uBraise,uOr,(b-.33)*3.03):mix(mix(uCendre,uOr,.18+.5*g*g),uBraise,b*3.);float sc=1.+.16*sin(uT*(1.+1.7*fract(aI.x*.618))+aI.x);
      float croix=smoothstep(.45,.75,b)+smoothstep(.72,.95,g);float base=(1.5+2.2*b+4.6*g*g)*(uH/900.)*clamp(11./z,.62,2.5);float D=base*(croix>.02?7.:3.2);
      D*=1.+.9*max(0.,aL-1.);gl_PointSize=aL<.05?0.:clamp(uPx*D,2.,uPx*170.);vS=vec2(croix,croix>.02?7.:3.2);float vis=mix(1.,.10+.9*step(.5,aL),uFoc)*(aL<.05?0.:mix(.12,1.,step(.25,aL)))*(1.+1.8*max(0.,aL-1.));
      vC=c*(.62+2.1*b+1.5*g*g)*sc*vis*uNait*(1.-choix*uFoc)*smoothstep(.04,.35,z);vK=mix(vC,uBlanc*length(vC)*.7,.65);}`,
    fragmentShader: `varying vec3 vC,vK;varying vec2 vS;void main(){vec2 q=(gl_PointCoord-.5)*2.;float d=length(q),r=d*vS.y,c=exp(-r*r*1.1),h=.16/(1.+r*r*.9),k=0.;if(vS.x>.02){vec2 a=abs(q);k=(exp(-a.y*vS.y*5.)*exp(-a.x*4.2)+exp(-a.x*vS.y*5.)*exp(-a.y*4.2))*.85*min(1.,vS.x);}
      float f=smoothstep(1.,.55,d);gl_FragColor=vec4((vC*h+vK*c*1.25+vC*k)*f,0.);}` });
  const pts = new THREE.Points(gs, ms); pts.frustumCulled = false; sc.add(pts);

  // Anneaux du temps : un trait fin gradué, posé là où l'âge tombe réellement.
  const AGES = [[1, "1 h"], [24, "24 h"], [168, "7 j"], [720, "30 j"], [1200, "50 j"]].map(([h, l]) => ({ h, l, r: D.rayon(h) }));
  { const p = [], a = []; AGES.forEach(({ r }) => { for (let i = 0; i < 360; i++) { const x = i * Math.PI / 180, y = (i + .62) * Math.PI / 180, q = (a, e = 0) => p.push(Math.cos(a) * (r + e), gauchi(Math.cos(a) * r, Math.sin(a) * r), Math.sin(a) * (r + e)); q(x); q(y); a.push(1, 1); if (i % 15 === 0) { q(x); q(x, .13); a.push(2.2, 2.2); } } });
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); g.setAttribute("aA", new THREE.Float32BufferAttribute(a, 1));
    sc.add(new THREE.LineSegments(g, new THREE.ShaderMaterial({ uniforms: U, transparent: true, depthTest: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, vertexShader: "attribute float aA;varying float a;void main(){a=aA;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}", fragmentShader: "uniform vec3 uCendre;uniform float uNait,uFoc;varying float a;void main(){gl_FragColor=vec4(uCendre*.085*a*uNait*(1.-uFoc),0.);}" }))); }

  // Liens de l'étoile choisie : des filets de lumière en arc, jamais tous les liens à la fois.
  const gt = new THREE.BufferGeometry(), NF = 56, ML = 220, lp = new Float32Array(NF * ML * 3), la = new Float32Array(NF * ML * 2), gl = new THREE.BufferGeometry(); gl.setAttribute("position", new THREE.BufferAttribute(lp, 3)); gl.setAttribute("aF", new THREE.BufferAttribute(la, 2)); gl.setDrawRange(0, 0);
  const ml = new THREE.ShaderMaterial({ uniforms: U, transparent: true, depthTest: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, vertexShader: `attribute vec2 aF;uniform float uT,uPx,uH,uFoc;uniform vec3 uOr,uBlanc;varying vec3 vC;void main(){vec4 p=modelViewMatrix*vec4(position,1.);gl_Position=projectionMatrix*p;float q=fract(aF.x-uT*.22+aF.y),pa=smoothstep(.72,1.,q);vC=mix(uOr*.34,uBlanc,pa*.8)*(.42+1.5*pa)*uFoc*smoothstep(0.,.06,aF.x)*smoothstep(uFoc*1.05,uFoc*1.05-.08,aF.x);gl_PointSize=uPx*(uH/900.)*(1.1+1.7*pa)*clamp(6./-p.z,.8,2.2);}`, fragmentShader: "varying vec3 vC;void main(){float d=length(gl_PointCoord-.5)*2.;gl_FragColor=vec4(vC*smoothstep(1.,.1,d),0.);}" });
  const filets = new THREE.Points(gl, ml); filets.frustumCulled = false; sc.add(filets);

  { const id = new Uint16Array((NF - 1) * ML * 2); for (let k = 0, o = 0; k < ML; k++) for (let q = 0; q < NF - 1; q++) { id[o++] = k * NF + q; id[o++] = k * NF + q + 1; } gt.setAttribute("position", gl.attributes.position); gt.setAttribute("aF", gl.attributes.aF); gt.setIndex(new THREE.BufferAttribute(id, 1)); gt.setDrawRange(0, 0); }
  const mt = new THREE.ShaderMaterial({ uniforms: U, transparent: true, depthTest: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, vertexShader: "attribute vec2 aF;uniform float uFoc,uLi;uniform vec3 uOr;varying vec3 vC;void main(){gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);vC=uOr*.60*uLi*uFoc*smoothstep(0.,.04,aF.x)*(1.-.6*aF.x)*smoothstep(uFoc*1.05,uFoc*1.05-.08,aF.x);}", fragmentShader: "varying vec3 vC;void main(){gl_FragColor=vec4(vC,0.);}" });
  const fils = new THREE.LineSegments(gt, mt); fils.frustumCulled = false; sc.add(fils);

  // De près, un souvenir est un soleil : surface en ébullition, bord assombri, couronne et protubérances.
  const astre = (US, ordre) => { const m = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({ uniforms: US, transparent: true, depthTest: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor, vertexShader: "uniform float uRay;varying vec2 q;void main(){q=position.xy*3.2;vec4 p=modelViewMatrix*vec4(0,0,0,1);p.xy+=position.xy*uRay*3.2;gl_Position=projectionMatrix*p;}",
    fragmentShader: (petit ? BRUIT.replaceAll("i<7", "i<4") : BRUIT) + `uniform vec3 uTon,uBlanc,uBraise,uOr;uniform float uT,uAl,uVif,uFort;varying vec2 q;
      void main(){float d=length(q),a=atan(q.y,q.x);vec3 c=vec3(0.);float al=0.;vec3 chaud=mix(uTon,uBlanc,.45+.3*uVif);
        if(d<1.){float z=sqrt(1.-d*d);vec3 n=vec3(q,z);float w=uT*.05;vec2 s=vec2(atan(n.x,n.z)+w,asin(clamp(n.y,-1.,1.)))*vec2(2.4,3.);float gros=fbm(s*2.2+fbm(s*3.+uT*.03)*1.2),gran=crete(s*7.+gros*1.5+uT*.04),tache=smoothstep(.20,.30,fbm(s*1.1+13.));
          float l=(.40+.85*gros)*(.55+.75*gran)*mix(.30,1.,tache);c=mix(uBraise*.22,mix(uTon,chaud,.22)*1.15,pow(clamp(l*.95,0.,1.),1.7))*(.22+.85*z)+uTon*pow(1.-z,3.)*.8;c+=chaud*pow(clamp(gran*gros*1.5,0.,1.),4.)*.8*z;al=smoothstep(1.,.985,d);c*=al;}
        vec2 di=q/max(d,1e-3);float x=max(d-1.,0.),ray=fbm(di*3.4+di*uT*-.04+d*.5),ray2=crete(di*2.6+3.+d*.45-di*uT*.03);float bord=smoothstep(.97,1.01,d);
        c+=uTon*bord*(exp(-x*9.)*(.45+1.0*ray2)+exp(-x*2.6)*.36*ray*ray*1.7)*smoothstep(3.2,1.9,d);float arc=exp(-pow((x-.12-.10*ray)*16.,2.))*smoothstep(.62,.85,fbm(di*2.3+9.+uT*.02));c+=mix(uBraise,uOr,.4)*arc*1.6*bord;
        gl_FragColor=vec4(c*uAl*uFort,al*uAl);}` })); m.frustumCulled = false; m.renderOrder = ordre; sc.add(m); return m; };
  const US = { ...U, uTon: u(C("#fff")), uRay: u(.1), uVif: u(0), uAl: U.uFoc, uFort: u(1) }, soleil = astre(US, 5); soleil.visible = false;

  // Au cœur, Hermes Agent : un soleil, et des boucles de braises qui suivent son champ magnétique, dans tout l'espace autour de lui.
  const UC = { ...U, uTon: u(C(couleurs.braise ?? "#c8501a").lerp(C(couleurs.or ?? "#e68e0d"), .75)), uRay: u(.44), uVif: u(-.6), uAl: u(1), uFort: u(2.3) }, coeur = astre(UC, 4);
  { const nb = petit ? 7000 : 18000, L = petit ? 26 : 40, p = new Float32Array(nb * 3), a = new Float32Array(nb * 2); for (let i = 0; i < nb; i++) { const k = i % L; p.set([k, h01(i + .2), h01(i + .6)], i * 3); a.set([h01(k + .5), h01(k + .9)], i * 2); }
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(p, 3)); g.setAttribute("aB", new THREE.BufferAttribute(a, 2));
    const m = new THREE.ShaderMaterial({ uniforms: UC, transparent: true, depthTest: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, vertexShader: `attribute vec2 aB;uniform float uT,uPx,uH,uAl,uRay,uNait;uniform vec3 uBraise,uOr,uBlanc;varying vec3 vC;float h(float n){return fract(sin(n*91.7)*4753.5);}
      void main(){float k=position.x,q=fract(position.y+uT*(.035+.05*aB.y)),R=uRay,z=aB.x*2.-1.,an=k*2.39996+uT*.06;vec3 n=vec3(sqrt(1.-z*z)*vec2(cos(an),sin(an)),z).xzy,t=normalize(cross(n,vec3(h(k)-.5,h(k+3.)-.5,h(k+7.)-.5)));
        float ouv=.16+.42*h(k+11.),ht=.25+1.5*pow(h(k+5.),1.6),ph=(q-.5)*2.,vie=.55+.45*sin(uT*(.25+.3*aB.y)+k*2.);float monte=1.-ph*ph;
        vec3 P=normalize(n+t*ph*ouv*(1.+.55*monte))*R*(1.0+ht*vie*monte);float ep=R*(.008+.022*monte);P+=(vec3(h(position.z*7.+k),h(position.z*13.+k),h(position.z*19.+k))-.5)*ep*2.;
        vec4 p=modelViewMatrix*vec4(P,1.),o=modelViewMatrix*vec4(0.,0.,0.,1.);gl_Position=projectionMatrix*p;float b=length(cross(p.xyz,normalize(o.xyz))),cache=p.z<o.z?smoothstep(R*.97,R*1.05,b):1.,pa=pow(h(position.z*31.+k),6.);
        vC=mix(mix(uBraise,uOr,.25+.5*monte),uBlanc,pa*.55)*(1.3+4.2*pa)*cache*vie*uAl*uNait*smoothstep(0.,.06,q)*smoothstep(1.,.94,q);float s=uPx*(uH/900.)*(1.1+1.9*pa)*clamp(7./-p.z,.55,3.);float f=min(1.,s/1.2);vC*=f*f;gl_PointSize=max(1.2,s);}`, fragmentShader: "varying vec3 vC;void main(){float d=length(gl_PointCoord-.5)*2.;gl_FragColor=vec4(vC*smoothstep(1.,.1,d),0.);}" });
    const o = new THREE.Points(g, m); o.frustumCulled = false; o.renderOrder = 5; sc.add(o); }

  // Constellations : une figure mythologique par famille, au-dessus de son bras. Poussière d'étoiles pour le corps, étoiles d'attache et traits.
  // Leur éclat dit la part de la famille active depuis 24 h. Elles font face au regard et s'effacent quand elles passeraient devant la galaxie.
  const compter = () => D.vol.map((_, k) => { let c = 0; for (let i = 0; i < D.n; i++) if (D.fam[i] === k && D.age[i] < 240) c++; return c; });
  let actifs = compter();
  const add = { transparent: true, depthTest: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor }, disque_ = "float d=length(gl_PointCoord-.5)*2.;";
  const cons = figures.map((f, k) => {
    const oc = Uint8Array.from(atob(f.pts), c => c.charCodeAt(0)), n = Math.round(f.n * (!lueur ? .3 : petit ? .8 : 1)), v = new DataView(oc.buffer), p = new Int16Array(n * 4), nn = new Int8Array(n * 4); let om = f.n * 4; for (let i = 0; i < n; i++) { const m = v.getUint32(i * 4, true), t = m >>> 30; p[i * 4] = ((m & 2047) / 2047 * 2 - 1) * 20000; p[i * 4 + 1] = ((m >>> 11 & 2047) / 2047 * 2 - 1) * 20000; p[i * 4 + 2] = ((m >>> 22 & 255) / 255 * 2 - 1) * 20000; if (t === 1) nn[i * 4] = 38; if (t < 2) continue; const o = oc[om++] - 1, y = Math.floor(o / 17) / 7 - 1, w = (o % 17) / 17 * 2 * Math.PI, r = Math.sqrt(1 - y * y); nn[i * 4] = r * Math.cos(w) * 127; nn[i * 4 + 1] = y * 127; nn[i * 4 + 2] = r * Math.sin(w) * 127; } for (let i = 0; i < n; i++) p[i * 4 + 3] = h01(i) * 32767;
    
    const an = k * 2 * Math.PI / NB + ENROULE * Math.log(10.9 / R0), G = new THREE.Group(), base = V(Math.cos(an) * 14.6, 5.3, Math.sin(an) * 14.6), W_ = { ...U, uVis: u(0), uFig: u(.62 + .5 * Math.min(1, 12 * actifs[k] / Math.max(1, D.vol[k]))), uK: u(k * 9.7) }; G.position.copy(base); G.scale.setScalar(3.1); G.renderOrder = 2; sc.add(G);
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(p, 4)); g.setAttribute("normal", new THREE.BufferAttribute(nn, 4, true));
    const corps = new THREE.Points(g, new THREE.ShaderMaterial({ uniforms: W_, ...add, vertexShader: `uniform float uT,uPx,uH,uVis,uFig,uK,uNait;uniform vec3 uBraise,uOr,uBlanc,uCendre;varying vec3 vC;float h(float n){return fract(sin(n*91.7+uK)*4753.5);}
      void main(){vec3 P=position/20000.;float s=h(P.x*7.+P.y*13.+P.z*3.),s2=h(s*31.),q=dot(normal,normal),plat=step(q,.2),trait=plat*step(.04,q);vec3 nm=normalize(normalMatrix*(plat>.5?vec3(0.,0.,1.):normal));
        // une braise sur neuf se détache et retombe en poussière ; à l'arrivée, la figure s'assemble
        float lib=step(mix(.93,.985,plat),s2),cy=fract(uT*(.05+.06*s)+s2*7.),nu=1.-uVis;P+=lib*cy*cy*vec3(.10*sin(s*40.),-.16,.10*cos(s*40.))+nu*nu*(vec3(h(s*3.),h(s*5.),h(s*9.))-.5)*1.1;
        vec4 p=modelViewMatrix*vec4(P,1.);vec3 v=normalize(-p.xyz);float f=dot(nm,v),bord=pow(1.-abs(f),2.4),cle=max(0.,dot(nm,normalize(vec3(-.5,.6,.55))));float dos=mix(smoothstep(-.10,.12,f),1.,plat);
        float l=mix(.13+.62*cle*cle+1.25*bord,mix(.42,.95,trait),plat);vC=mix(mix(uCendre,uOr,.22+.5*s),uBlanc,.45*cle)*${petit ? '2.7' : '2.0'}*l*dos*uFig*uVis*uNait*mix(1.,1.-cy,lib)*(.72+.45*s2);
        float z=-p.z,t=uPx*(uH/900.)*mix(1.,.82,plat)*(${petit ? '1.7' : '1.25'}+.85*s*s)*clamp(17./z,.55,2.4);vC*=min(1.,t*t*.75);gl_Position=uVis<.01?vec4(9.,9.,9.,1.):projectionMatrix*p;gl_PointSize=max(1.15,t);}`, fragmentShader: `varying vec3 vC;void main(){${disque_}gl_FragColor=vec4(vC*smoothstep(1.,.15,d),0.);}` }));
    const E = f.etoiles.length, ep = new Float32Array(E * 3), es = new Float32Array(E); f.etoiles.forEach((e, i) => { ep.set(e, i * 3); es[i] = f.eclat[i] * (f.rouges.includes(i) ? -1 : 1); });
    const ge = new THREE.BufferGeometry(); ge.setAttribute("position", new THREE.BufferAttribute(ep, 3)); ge.setAttribute("aM_", new THREE.BufferAttribute(es, 1));
    const et = new THREE.Points(ge, new THREE.ShaderMaterial({ uniforms: W_, ...add, vertexShader: `attribute float aM_;uniform float uT,uPx,uH,uVis,uFig,uNait;uniform vec3 uOr,uBlanc,uBraise;varying vec3 vC;varying float vM;void main(){vec4 p=modelViewMatrix*vec4(position,1.);gl_Position=uVis<.01?vec4(9.,9.,9.,1.):projectionMatrix*p;float aM=abs(aM_);vM=aM;vC=(aM_<0.?mix(uOr,uBraise,.45)*1.5:mix(uOr,uBlanc,.35+.6*min(aM,1.)))*(.7+1.5*aM)*(1.+.18*sin(uT*(1.1+aM)+position.x*30.))*uVis*uNait*(.6+.5*uFig);gl_PointSize=uPx*(uH/900.)*(9.+27.*aM)*clamp(17./-p.z,.6,2.2);}`,
      fragmentShader: `varying vec3 vC;varying float vM;void main(){vec2 q=(gl_PointCoord-.5)*2.;float d=length(q),r=d*6.5;vec2 a=abs(q);float k=(exp(-a.y*34.)*exp(-a.x*4.)+exp(-a.x*34.)*exp(-a.y*4.))*step(.9,vM);gl_FragColor=vec4(vC*(exp(-r*r)*1.6+.13/(1.+r*r*.7)+k*.8)*smoothstep(1.,.6,d),0.);}` }));
    const lp_ = new Float32Array(f.traits.length * 6), lt = new Float32Array(f.traits.length * 2); f.traits.forEach(([a, b], i) => { const A = V(...f.etoiles[a]), B = V(...f.etoiles[b]), j = Math.min(.05, A.distanceTo(B) * .2), s = B.clone().sub(A).normalize().multiplyScalar(j); lp_.set([...A.add(s).toArray(), ...B.sub(s).toArray()], i * 6); lt.set([i / f.traits.length, (i + 1) / f.traits.length], i * 2); });
    const gt_ = new THREE.BufferGeometry(); gt_.setAttribute("position", new THREE.BufferAttribute(lp_, 3)); gt_.setAttribute("aT", new THREE.BufferAttribute(lt, 1));
    const tr = new THREE.LineSegments(gt_, new THREE.ShaderMaterial({ uniforms: W_, ...add, vertexShader: "attribute float aT;uniform float uVis;varying float t;void main(){t=aT;gl_Position=uVis<.01?vec4(9.,9.,9.,1.):projectionMatrix*modelViewMatrix*vec4(position,1.);}", fragmentShader: "uniform vec3 uOr,uBlanc;uniform float uVis,uT,uK,uNait,uFig;varying float t;void main(){float e=fract(uT*.07+uK)*1.4-.2,p=exp(-pow((t-e)*13.,2.));gl_FragColor=vec4(mix(uOr,uBlanc,.25+.5*p)*(.30+1.1*p)*smoothstep(.55,1.,uVis)*uNait*(.6+.5*uFig),0.);}" }));
    // voile : les mêmes points, larges et très pâles, donnent une masse au corps
    const gv = new THREE.BufferGeometry(); gv.setAttribute("position", g.attributes.position); gv.setAttribute("normal", g.attributes.normal); gv.setDrawRange(0, lueur ? Math.min(n, 1500) : 0);
    const voile = new THREE.Points(gv, new THREE.ShaderMaterial({ uniforms: W_, ...add, vertexShader: corps.material.vertexShader.replace("gl_PointSize=max(1.15,t);", "vC*=.024;gl_PointSize=t*13.;"), fragmentShader: corps.material.fragmentShader }));
    for (const o of [voile, corps, tr, et]) { o.frustumCulled = false; o.renderOrder = 3; G.add(o); } return { G, U: W_, base, an, f };
  });

  // Image : tout s'ajoute dans une cible à 4 octets par point, puis lueur, courbe de film et grain.
  const scene = new THREE.WebGLRenderTarget(4, 4, compact), pyr = Array.from({ length: lueur ? 5 : 0 }, () => new THREE.WebGLRenderTarget(4, 4, compact)), uB = { t: u(null), d: u(new THREE.Vector2()), seuil: u(0) }, uH = { t: u(null), d: u(new THREE.Vector2()) }, uI = { t: u(null), l: u(null), uT: U.uT, uExp: U.uExp };
  const copie = plein("uniform sampler2D t;void main(){vec2 d=1./vec2(textureSize(t,0));gl_FragColor=vec4((texture2D(t,v+d*vec2(.5,1.5)).rgb+texture2D(t,v+d*vec2(-1.5,.5)).rgb+texture2D(t,v+d*vec2(-.5,-1.5)).rgb+texture2D(t,v+d*vec2(1.5,-.5)).rgb)*.25,1.);}", { t: u(cibleGaz.texture) });
  const descend = plein("uniform sampler2D t;uniform vec2 d;uniform float seuil;vec3 s(vec2 o){vec3 c=min(texture2D(t,v+o*d).rgb,vec3(6.));return seuil>0.?c*smoothstep(seuil,seuil+.5,max(c.r,max(c.g,c.b))):c;}void main(){gl_FragColor=vec4((s(vec2(0))*4.+s(vec2(-1,-1))+s(vec2(1,-1))+s(vec2(-1,1))+s(vec2(1,1)))/8.,1.);}", uB);
  const remonte = plein("uniform sampler2D t;uniform vec2 d;vec3 s(vec2 o){return texture2D(t,v+o*d).rgb;}void main(){gl_FragColor=vec4(.86*(s(vec2(-2,0))+s(vec2(2,0))+s(vec2(0,2))+s(vec2(0,-2))+2.*(s(vec2(-1,1))+s(vec2(1,1))+s(vec2(-1,-1))+s(vec2(1,-1))))/12.,1.);}", uH, { transparent: true, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor });
  const finale = plein("uniform sampler2D t,l;uniform float uT,uExp;vec3 aces(vec3 x){return clamp(x*(2.51*x+.03)/(x*(2.43*x+.59)+.14),0.,1.);}void main(){vec3 c=texture2D(t,v).rgb" + (lueur ? "+texture2D(l,v).rgb*.16" : "") + ";vec2 q=v-.5;c*=1.-dot(q,q)*.55;c=pow(aces(c*uExp),vec3(1./2.2));c+=(fract(sin(dot(gl_FragCoord.xy,vec2(12.9898,78.233))+fract(uT)*7.)*43758.5453)-.5)*.018;gl_FragColor=vec4(max(c,vec3(.036,.032,.030)),1.);}", uI);

  // La sphère englobante est donnée d'avance : three la recalculerait sur un tableau déjà rendu.
  const rends = function () { this.array = null; }; sc.traverse(o => { const g = o.geometry; if (!g || g === gs || g === gl || g === gt) return; g.boundingSphere = new THREE.Sphere(V(), 14); for (const a of Object.values(g.attributes)) a.onUpload(rends); });
  let mh = 0, mb = 0, W = 1, H = 1, t = 0, rot = -.75, tilt = .62, dist = 34, prise = false, repos = 9, vr = 0, vt = 0, choix = -1, tour = 0, larg = 1, haut = 1; const but = { rot: null, tilt: .50, dist: 29, c: V(0, 1.8, 0) }, centre = V(), tmp = V();
  const ecran = (x, y, z) => { tmp.set(x, y, z).project(cam); return [(tmp.x + 1) / 2 * W, (1 - tmp.y) / 2 * H, tmp.z < 1]; }, P = i => [D.pos[i * 3], D.pos[i * 3 + 1], D.pos[i * 3 + 2]];
  const voisins = i => { const s = new Set(); for (let k = 0; k < D.liens.length; k += 2) { if (D.liens[k] === i) s.add(D.liens[k + 1]); else if (D.liens[k + 1] === i) s.add(D.liens[k]); } s.delete(i); return [...s].sort((a, b) => D.age[a] - D.age[b]); };
  const ages = i => D.age[i] === 65535 ? null : D.age[i] / 10;
  let vise = -1;
  // Tourne la caméra, par le plus court, jusqu'à voir la constellation k au fond.
  const face = k => { let r = Math.atan2(-cons[k].base.x, -cons[k].base.z); while (r - rot > Math.PI) r -= 2 * Math.PI; while (r - rot < -Math.PI) r += 2 * Math.PI; but.rot = r; vr = 0; };
  return {
    /** Nouveau graphe : mêmes souvenirs à la même place, les nouveaux apparaissent. */
    donnees(d) { D = placer(d, D.rayon); semer(); if (choix >= D.n) choix = -1; actifs = compter(); cons.forEach((c, k) => { c.U.uFig.value = .62 + .5 * Math.min(1, 12 * actifs[k] / Math.max(1, D.vol[k])); }); },
    /** Un poids par souvenir : 0 caché, 0,1 en retrait, 1 normal, 1 à 2 mis en avant. */
    eclaire(p) { poids.set(p); this.relever(); },
    relever() { if (choix < 0) allume.set(poids); else { const v = new Set(voisins(choix)); for (let k = 0; k < D.n; k++) allume[k] = !poids[k] ? 0 : k === choix || v.has(k) ? Math.max(1, poids[k]) : Math.min(.4, poids[k]); } gs.attributes.aL.needsUpdate = true; },
    actifs: () => actifs, cons, visee: () => vise, astre: (k, i) => ecran(...cons[k].G.localToWorld(V(...figures[k].etoiles[i])).toArray()),
    figure(k) { if (choix >= 0) this.choisir(-1); vise = k; const c = cons[k]; but.c.copy(c.base); but.c.y -= W < H ? 1.8 : .35; but.dist = W < H ? 10 : 13.6; but.tilt = -.03; face(k); },
    figureSous(x, y) { let m = -1; cons.forEach((c, k) => { if (c.U.uVis.value < .4) return; const [a, b, ok] = ecran(...c.base.toArray()), [, h] = ecran(c.base.x, c.base.y + 3.1, c.base.z), R = Math.abs(h - b); if (ok && Math.hypot(a - x, b - y) < R * .95) m = k; }); return m; },
    D: () => D, AGES, voisins, ages, ecran, P,
    choisir(i) {
      choix = i; vise = -1; but.rot = null; if (i < 0) { but.c.set(0, 1.8, 0); but.dist = 29; but.tilt = .50; this.relever(); return []; }
      this.relever(); const v = voisins(i).filter(k => poids[k] > 0), a = V(...P(i)); const nb = Math.min(ML, v.length);
      for (let k = 0; k < nb; k++) { const b = V(...P(v[k])), m = a.clone().lerp(b, .5), L = a.distanceTo(b); m.y += .10 + L * .24; for (let q = 0; q < NF; q++) { const s = q / (NF - 1), e = (1 - s) ** 2, f = 2 * s * (1 - s), g = s * s, o = k * NF + q; lp[o * 3] = a.x * e + m.x * f + b.x * g; lp[o * 3 + 1] = a.y * e + m.y * f + b.y * g; lp[o * 3 + 2] = a.z * e + m.z * f + b.z * g; la[o * 2] = s; la[o * 2 + 1] = h01(k); } }
      gl.setDrawRange(0, nb * NF); gt.setDrawRange(0, nb * (NF - 1) * 2); gl.attributes.position.needsUpdate = gl.attributes.aF.needsUpdate = true; soleil.position.copy(a); const b = eclat(ages(i)), g = Math.log2(1 + D.deg[i]) / 9.8; U.uLi.value = 1.6 / Math.sqrt(3 + nb); US.uRay.value = .045 + .11 * g; US.uVif.value = b; US.uTon.value.copy(b > .66 ? U.uOr.value.clone().lerp(U.uBlanc.value, .38) : b > .33 ? U.uOr.value : U.uBraise.value.clone().lerp(U.uOr.value, .35 + .4 * g)); U.uChoix.value = i;
      but.c.copy(a); but.dist = .95 + 1.0 * g; but.tilt = .30; return v;
    },
    vue(n) { const v = { galaxie: [.50, 29, 0, 1.8, 0], ciel: [.10, 30, 0, 3.1, 0], tranche: [.09, 22, 0, 0, 0], dessus: [1.47, 30, 0, 0, 0], coeur: [.36, 4.4, 0, 0, 0] }[n]; if (choix >= 0) this.choisir(-1); vise = -1; but.rot = null; but.tilt = v[0]; but.dist = v[1]; but.c.set(v[2], v[3], v[4]); if (n === "ciel") face(1); },
    nova(i) { U.uNova.value.set(...P(i), 0); },
    toucher(x, y) { let m = -1, s = 0; for (let i = 0; i < D.n; i++) { if (poids[i] < .2) continue; const [a, b, ok] = ecran(D.pos[i * 3], D.pos[i * 3 + 1], D.pos[i * 3 + 2]); if (!ok) continue; const d = Math.hypot(a - x, b - y); if (d > 16) continue; const n = (1 - d / 18) * (.35 + E[i * 3] + E[i * 3 + 1]) * (choix >= 0 && allume[i] < 1 ? .2 : 1); if (n > s && i !== choix) { s = n; m = i; } } return m; },
    tourne(dx, dy) { prise = true; but.rot = null; repos = 0; rot += dx * .005; vr = dx * .005 * 40; but.tilt = Math.max(-1.5, Math.min(1.5, but.tilt + dy * .005)); tilt = but.tilt; }, lache() { prise = false; }, zoome(f) { repos = 0; but.dist = Math.max(choix >= 0 ? .35 : 1.2, Math.min(42, but.dist * f)); },
    choix: () => choix, distance: () => dist, foc: () => U.uFoc.value,
    pas(dt, calme) {
      t += dt; repos += dt; U.uT.value = t; U.uNait.value = Math.min(1, U.uNait.value + dt * (calme ? 9 : .8)); U.uNova.value.w += dt; const k = 1 - Math.exp(-dt * (calme ? 30 : 2.6)); if (but.rot !== null) { rot += (but.rot - rot) * k; vr = 0; } else if (!prise) { rot += vr * dt; vr *= Math.exp(-dt * 3); if (!calme) rot += dt * (choix >= 0 ? .035 : .018); }
      tilt += (but.tilt - tilt) * k; dist *= Math.pow(but.dist / dist, k); centre.lerp(but.c, k); const f = U.uFoc.value, cf = choix >= 0 && centre.distanceTo(but.c) < 1.6 ? 1 : 0; UC.uAl.value = 1 - U.uFoc.value; coeur.visible = UC.uAl.value > .01; U.uFoc.value = calme ? cf : f + (cf - f) * (1 - Math.exp(-dt * 2.4)); soleil.visible = U.uFoc.value > .01; if (choix < 0 && U.uFoc.value < .02) { gl.setDrawRange(0, 0); gt.setDrawRange(0, 0); U.uChoix.value = -1; }
      const pr = Math.min(1, Math.max(0, (dist - 4) / 18)); UG.uSol.value = .42 + .58 * pr; U.uExp.value = (.50 + .80 * pr) * (1 - U.uFoc.value) + 1.05 * U.uFoc.value; // l'œil se ferme en approchant du cœur
      const z = dist * Math.max(H / Math.max(120, H - mh - mb), 1.12 * H / W); cam.position.set(centre.x + Math.sin(rot) * Math.cos(tilt) * z, centre.y + Math.sin(tilt) * z, centre.z + Math.cos(rot) * Math.cos(tilt) * z); cam.setViewOffset(W, H, 0, (mb - mh) / 2 + (W < 820 ? H * .10 * U.uFoc.value : 0), W, H); cam.up.set(0, 1, 0); cam.lookAt(centre); cam.updateMatrixWorld();
      const haut_ = 1 - Math.min(1, Math.max(0, (Math.abs(tilt) - .85) / .3)); cons.forEach((c, k) => { const x = c.base.x - cam.position.x, y = c.base.z - cam.position.z, L = Math.hypot(x, y) || 1, d = (x * c.base.x + y * c.base.z) / (L * 14.6), vu = Math.min(1, Math.max(0, (d + .10) / .45)), but_ = choix >= 0 || dist < 6 ? 0 : vu * haut_ * (vise >= 0 && vise !== k ? .35 : 1); c.U.uVis.value += (but_ - c.U.uVis.value) * (1 - Math.exp(-dt * (calme ? 30 : 2.2))); c.G.visible = c.U.uVis.value > .012;
        c.G.rotation.y = Math.atan2(-x, -y) + (calme ? 0 : .20 * Math.sin(t * .23 + k)); c.G.position.y = c.base.y + .10 * Math.sin(t * .4 + k * 2); }); this.rendre();
    },
    rendre() {
      UG.uInv.value.multiplyMatrices(cam.matrixWorld, cam.projectionMatrixInverse); UG.uOeil.value.copy(cam.position); const vif = this.vif = prise || Math.abs(vr) > .05 || Math.abs(but.dist - dist) > dist * .02 || centre.distanceToSquared(but.c) > .001 || U.uNova.value.w < 3; if (vif || !(tour++ & 1)) { rd.setRenderTarget(cibleGaz); gaz.render(rd); } rd.setRenderTarget(scene); copie.render(rd); rd.render(sc, cam);
      pyr.forEach((p, i) => { const de = i ? pyr[i - 1] : scene; uB.t.value = de.texture; uB.d.value.set(1 / de.width, 1 / de.height); uB.seuil.value = i ? 0 : .55; rd.setRenderTarget(p); descend.render(rd); });
      for (let i = pyr.length - 1; i > 0; i--) { uH.t.value = pyr[i].texture; uH.d.value.set(.7 / pyr[i].width, .7 / pyr[i].height); rd.setRenderTarget(pyr[i - 1]); remonte.render(rd); } rd.setRenderTarget(null); uI.t.value = scene.texture; if (lueur) uI.l.value = pyr[0].texture; finale.render(rd);
    },
    qualite(q) { px = q.px; echelleGaz = q.gaz; UG.uPas.value = q.pas; fond.setDrawRange(0, Math.round(decor * q.fond)); tour = 0; this.taille(W, H); },
    /** Bandes couvertes par l'interface en haut et en bas : la scène se cadre entre les deux. */
    marges(h, b) { mh = h; mb = b; },
    taille(w, h) { W = w; H = h; U.uPx.value = px; rd.setPixelRatio(px); rd.setSize(w, h, false); cam.aspect = w / h; cam.updateProjectionMatrix(); const L = Math.floor(w * px), Q = Math.floor(h * px); U.uH.value = Math.max(430, Math.min(1000, h, w * 1.25)); const k = px > 1 ? Math.max(.75, px * echelleGaz) : Math.min(1, echelleGaz * 1.4); scene.setSize(L, Q); cibleGaz.setSize(Math.ceil(w * k), Math.ceil(h * k)); pyr.forEach((x, i) => x.setSize(Math.max(1, L >> i + (petit ? 2 : 1)), Math.max(1, Q >> i + (petit ? 2 : 1)))); },
    detruire() { sc.traverse(o => { o.geometry?.dispose(); o.material?.dispose(); }); [scene, cibleGaz, disque, ...pyr].forEach(c => c.dispose()); bruit.dispose(); rd.dispose(); rd.forceContextLoss(); },
  };
}

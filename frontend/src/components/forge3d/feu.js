// Le feu, les braises qui montent et le métal en fusion : tout se calcule sur la carte.
import { THREE, V, U, rnd, QUAL } from "./kit.js";
const nuage = (n, u, vs, ordre = 4) => { const g = new THREE.BufferGeometry(), a = new Float32Array(n * 4); for (let i = 0; i < a.length; i++) a[i] = rnd(); g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 3), 3)); g.setAttribute("a", new THREE.BufferAttribute(a, 4));
  const o = new THREE.Points(g, new THREE.ShaderMaterial({ uniforms: u, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, vertexShader: "attribute vec4 a;uniform float uT,uPx,uH;varying vec3 vC;" + vs, fragmentShader: "varying vec3 vC;void main(){float d=length(gl_PointCoord-.5)*2.;if(d>1.)discard;gl_FragColor=vec4(vC*pow(1.-d,1.8),1.);}" })); o.frustumCulled = false; o.renderOrder = ordre; return o; };
const TAILLE = "vec4 m=viewMatrix*modelMatrix*vec4(p,1.);gl_Position=projectionMatrix*m;gl_PointSize=T*uPx*(uH/800.)*9./-m.z;}";
/** Une flamme tournante : rayon, hauteur, force réglables à chaque image. */
export function flamme(n, r0) {
  const u = { ...U, uR: { value: r0 }, uHt: { value: 1 }, uF: { value: .5 }, uV: { value: 1 }, uTe: { value: V(1, 1, 1) } };
  const o = nuage(Math.round(n * QUAL.d), u, `uniform float uR,uHt,uF,uV;uniform vec3 uTe;void main(){float v=fract(uT*(.30+.42*a.x)*uV+a.y),R=uR*sqrt(a.z);float langue=.55+.45*sin(a.w*6.283*3.+uT*2.1+sin(uT*1.3+a.w*12.)*1.4);float ht=uHt*(.35+.75*langue)*(1.-.45*a.z);
   float an=a.w*6.283+v*(1.1+.8*uF)+sin(uT*.7+v*3.)*.25;R*=(1.-v*.82)*(1.+.22*sin(v*9.-uT*5.+a.w*6.283*2.));vec3 p=vec3(sin(an)*R,v*ht,cos(an)*R);p.xz+=vec2(sin(uT*3.1+v*7.+a.x*2.),cos(uT*2.7+v*6.+a.x*3.))*.07*v*uHt;
   float c=smoothstep(0.,.08,v)*pow(1.-v,1.3)*uF;vC=mix(vec3(1.,.62,.22),vec3(1.,.13,.02),smoothstep(.05,.75,v))*c*uTe;float T=(6.+20.*(1.-v)*a.x)*(.6+uR);` + TAILLE);
  o.v = u; return o;
}
/** Braises de la salle : elles montent en spirale jusqu'au ciel. */
export function montee(n) {
  const u = { ...U, uF: { value: .5 } };
  const o = nuage(Math.round(n * QUAL.d), u, `uniform float uF;void main(){float v=fract(uT*(.030+.05*a.x)+a.y);float R=mix(.5+5.6*a.z,1.2+2.8*a.z,v),an=a.w*6.283+v*(2.2+2.*a.x)+uT*.05;vec3 p=vec3(sin(an)*R,-.2+v*8.5,cos(an)*R);p.x+=sin(uT*.9+a.w*40.)*.16;p.z+=cos(uT*.8+a.x*40.)*.16;
   float k=smoothstep(0.,.05,v)*(1.-smoothstep(.6,1.,v))*(.5+.5*sin(uT*(2.+5.*a.x)+a.w*50.))*(.25+.9*uF);vC=vec3(1.,.46,.13)*k;float T=2.2+3.2*pow(a.x,4.);` + TAILLE); o.v = u; return o;
}
/** Une coulée du foyer vers un poste : croûte sombre, veines vives ; `uF` de 0 (figée) à 1 (en crue). */
export function coulee(L, l) {
  const g = new THREE.PlaneGeometry(l, L, 1, 1).rotateX(-Math.PI / 2).translate(0, 0, L / 2), u = { ...U, uF: { value: 0 }, uL: { value: L }, uTon: { value: V(1, 1, 1) } };
  const m = new THREE.Mesh(g, new THREE.ShaderMaterial({ uniforms: u, vertexShader: "varying vec2 q;void main(){q=vec2(position.x,position.z);gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}", fragmentShader: `uniform float uT,uF,uL;uniform vec3 uTon;varying vec2 q;float h(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5);}float b(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h(i),h(i+vec2(1,0)),f.x),mix(h(i+vec2(0,1)),h(i+vec2(1,1)),f.x),f.y);}
   void main(){float x=q.x/${(l / 2).toFixed(3)},v=q.y;vec2 p=vec2(q.x*9.+b(vec2(v*2.,uT*.3))*1.2,v*3.4-uT*(.25+1.5*uF));float n=b(p)*.6+b(p*2.3+4.)*.3+b(p*5.)*.1;float bord=1.-pow(abs(x),3.),front=smoothstep(0.,.35,uF*1.25*uL-v+.2*n);
   float ch=smoothstep(.62-.42*uF,.86-.25*uF,n)*bord*(.10+.9*front*uF);vec3 c=mix(vec3(.030,.010,.006),vec3(1.,.20,.03),ch);c=mix(c,vec3(1.35,.80,.30),smoothstep(.55,1.,ch));c+=vec3(1.,.28,.05)*pow(max(bord,0.),2.)*.20*uF*front;gl_FragColor=vec4(c*uTon,1.);}` })); m.renderOrder = 0; m.v = u; return m;
}

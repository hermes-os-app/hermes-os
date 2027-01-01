/**
 * La Nuée : Hermès en braises. Chaque braise est un point simulé sur la carte graphique (position, vitesse, chaleur),
 * rappelé par un ressort vers une forme cible. Les formes ne se fondent pas l'une dans l'autre : la cible change, la
 * matière suit. Trois états de matière portent le sens : nuée (il travaille), statue (vérifié), cendre (échec).
 */
import * as THREE from "three";
import { FullScreenQuad } from "three/examples/jsm/postprocessing/Pass.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";

export const ETATS = {
  repos: "Repos", ecoute: "T'écoute", reflechit: "Réfléchit", cherche: "Cherche", lit: "Lit", forge: "Construit", parle: "Répond", verifie: "Vérifié", alerte: "Échec",
};
const FORME = { repos: 0, ecoute: 0, parle: 0, verifie: 0, alerte: 0, reflechit: 1, cherche: 2, lit: 3, forge: 4 };
//            ailes  bouche yeux  turb  chaleur bloom
const REGLAGE = {
  repos: [.18, .5, .10, .25], ecoute: [.85, 1, .12, .45], reflechit: [.4, .10, .15, .6], cherche: [.4, 1, .06, .5], lit: [.4, 1, .05, .45],
  forge: [.4, 1, .05, .6], parle: [.5, 1, .12, .55], verifie: [1, .8, .04, .3], alerte: [-.25, 1, .10, .5],
};
const COMMUN = /* glsl */`
uniform float uDepart,uTps,uDt,uAile,uAileP,uBouche,uBoucheP,uYeux,uFrappe,uFrappeP,uPage,uPageP,uM,uMP,uFige,uVie;uniform mat3 uTete,uTeteP;uniform vec3 uPos,uPosP;
float gT,gAile,gBouche,gFrappe,gPage,gM;mat3 gTete;vec3 gPos;
void present(){gT=uTps;gAile=uAile;gBouche=uBouche;gFrappe=uFrappe;gPage=uPage;gM=uM;gTete=uTete;gPos=uPos;}
/** L'image d'avant : la braise vise aussi la vitesse de sa cible, sinon tout ce qui bouge vite arrive en retard. */
void passe(){gT=uTps-uDt;gAile=uAileP;gBouche=uBoucheP;gFrappe=uFrappeP;gPage=uPageP;gM=uMP;gTete=uTeteP;gPos=uPosP;}
float h1(float n){return fract(sin(n*91.345)*47453.5453);}
vec3 h31(float n){return vec3(h1(n),h1(n+7.13),h1(n+19.7));}
vec3 boule(float s){float z=2.*h1(s*3.1)-1.,a=6.2832*h1(s*5.7);return vec3(sqrt(1.-z*z)*vec2(cos(a),sin(a)),z);}
mat2 rot(float a){float c=cos(a),s=sin(a);return mat2(c,s,-s,c);}
vec3 mod289(vec3 x){return x-floor(x*(1./289.))*289.;}vec4 mod289(vec4 x){return x-floor(x*(1./289.))*289.;}vec4 perm(vec4 x){return mod289(((x*34.)+1.)*x);}
float sn(vec3 v){const vec2 C=vec2(1./6.,1./3.);vec3 i=floor(v+dot(v,C.yyy)),x0=v-i+dot(i,C.xxx);vec3 g=step(x0.yzx,x0.xyz),l=1.-g,i1=min(g.xyz,l.zxy),i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx,x2=x0-i2+C.yyy,x3=x0-.5;i=mod289(i);vec4 p=perm(perm(perm(i.z+vec4(0,i1.z,i2.z,1))+i.y+vec4(0,i1.y,i2.y,1))+i.x+vec4(0,i1.x,i2.x,1));
  vec4 j=p-49.*floor(p*(1./49.)),x_=floor(j*(1./7.)),y_=floor(j-7.*x_),x=x_*(2./7.)+.5/7.-1.,y=y_*(2./7.)+.5/7.-1.,h=1.-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy),b1=vec4(x.zw,y.zw),s0=floor(b0)*2.+1.,s1=floor(b1)*2.+1.,sh=-step(h,vec4(0));vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy,a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x),p1=vec3(a0.zw,h.y),p2=vec3(a1.xy,h.z),p3=vec3(a1.zw,h.w);vec4 nr=1.79284291400159-.85373472095314*vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3));
  p0*=nr.x;p1*=nr.y;p2*=nr.z;p3*=nr.w;vec4 m=max(.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.);m=m*m;return 42.*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));}
float machoire(vec3 p){return smoothstep(-.745,-.80,p.y)*smoothstep(-1.75,-1.15,p.y)*smoothstep(-.45,.05,p.z)*(1.-.45*smoothstep(.12,.42,abs(p.x)));}
/** Pose d'un point du buste : aile, crête, mâchoire, puis rotation de la tête. */
vec3 pose(vec3 p,float part,inout vec3 n){
  if(part>2.5&&part<4.5){float s=part<3.5?1.:-1.;vec3 c=vec3(.75*s,.30,-.46);vec3 q=p-c;float r=length(q);
    float a=(gAile-.3)*-.62*s+sin(gT*1.5-r*1.4)*.045*s*(.4+r);float b=(gAile-.3)*.45*s;
    q.xy=rot(a)*q.xy;n.xy=rot(a)*n.xy;q.xz=rot(b)*q.xz;n.xz=rot(b)*n.xz;p=q+c;}
  else if(part>5.5){float h=max(0.,length(p-vec3(0,.30,-.45))-1.02)*(1.-uFige);p.x+=sin(gT*3.1-h*4.5+p.z*2.)*.13*h;p.y+=sin(gT*4.3-h*5.+p.z*4.)*.05*h;p.z-=.10*h*(1.+sin(gT*2.1+p.y));}
  else if(part<.5){float m=machoire(p);p.y-=.15*gBouche*m;p.z-=.05*gBouche*m;float lev=smoothstep(-.60,-.70,p.y)*smoothstep(-.79,-.73,p.y)*step(.1,p.z);p.y+=.025*gBouche*lev;}
  p.y+=.012*sin(gT*1.1)*smoothstep(-.9,-1.6,p.y);
  vec3 c=vec3(0,-1.1,-.6);float k=smoothstep(-1.95,-1.0,p.y);vec3 q=gTete*(p-c);p=mix(p-c,q,k)+c;n=mix(n,gTete*n,k);return p+gPos;}
/** Le cycle de vie d'une braise : elle naît sur la forme, s'en détache, s'éteint, renaît. x : phase, y : ampleur, z : cadence. */
vec3 cycle(float f,vec4 a,vec4 b,float s){float r=.15+.20*h1(s*41.3),q=fract(gT*r+s*13.);
  if(a.w<9.&&f<1.5){vec3 p=a.xyz;float A=0.;
    if(a.w<.5){float trou=smoothstep(.02,.55,sn(p*1.25+vec3(3.,-gT*.13,gT*.09)));float trait=smoothstep(.62,.30,length((p-vec3(0,-.33,.35))*vec3(1.,.62,1.)));
      A=mix(.20+.75*trou,.07+.50*trou,trait)+.75*smoothstep(-.95,-1.5,p.y);}
    else if(a.w<1.5)A=.03+.42*smoothstep(.25,.7,sn(p*1.1+vec3(9.,-gT*.10,gT*.06)));
    else if(a.w<2.5)A=.012;else if(a.w<4.5)A=.03+.62*smoothstep(.9,2.3,length(p-vec3(.75*sign(p.x),.3,-.46)));else if(a.w>5.5)A=.35+.75*smoothstep(1.1,1.9,length(p-vec3(0,.3,-.45)));
    return vec3(q,A*uVie,r);}
  if(f>.5&&f<1.5&&abs(a.w-10.6)<.05){r=.38;return vec3(fract(gT*r+a.x),1.,r);}
  if(f>2.5&&f<3.5&&a.w>12.9){r=.24;return vec3(fract(gT*r+b.w),1.,r);}
  return vec3(.3,0.,0.);}
/** Où doit être la braise, selon la forme. a : donnée de forme, b : normale et occultation. */
vec3 forme(float f,vec4 a,vec4 b,float s,out vec3 n){
  n=b.xyz;
  if(a.w<9.&&f<1.5)return pose(a.xyz,a.w,n);
  if(f<1.5){vec3 c=vec3(0,.98,-.62);
    if(a.w>10.9){vec3 d=normalize(a.xyz);float r=.185+.045*sn(d*2.2+gT*.7)+.012*sin(gT*4.);n=d;return c+d*r+gPos;}
    if(abs(a.w-10.6)<.05){float q=fract(gT*.38+a.x),r=.52*(1.-q)*(1.-q)+.02,an=a.y+q*5.;n=vec3(0,0,1);return c+vec3(cos(an)*r,-.72*(1.-q),sin(an)*r)+gPos;}
    float i=b.x,v=i<.5?1.1:i<1.5?-.74:i<2.5?.52:-.36;float an=a.x+gT*v;vec3 p=vec3(cos(an)*a.y,a.z,sin(an)*a.y);if(a.w>10.7)p+=boule(s)*.055*pow(h1(s*9.),.4);
    p.yz=rot(.35+i*1.05+gT*.13*(i<1.5?1.:-.8))*p.yz;p.xy=rot(.25+i*.8+sin(gT*.3+i)*.22)*p.xy;n=normalize(p*.6+vec3(-.2,.3,.6));return c+p+gPos;}
  if(f<2.5){float an=(gT-uDepart)*.30+.75;vec3 p=a.xyz;p.xz=rot(an)*p.xz;n=normalize(p);p.xy=rot(-.38)*p.xy;n.xy=rot(-.38)*n.xy;return p+vec3(0,.25,-.3)+gPos;}
  if(f<3.5){float u=a.x,v=a.y;float t=a.w<11.5||a.w>12.9?(a.z>0.?0.:1.):fract(gPage+a.z);t=smoothstep(0.,1.,smoothstep(.08,.92,t));float an=mix(.13,3.01,t);float bo=sin(t*3.1416);
    float l=u*1.62;float cv=.30*sin(u*3.1416)*(1.-2.*t)*(1.-.5*bo)+sin(6.2832*t)*(.42*u*u-.20*u)*.9;vec3 p=vec3(cos(an)*l-sin(an)*cv,sin(an)*l+cos(an)*cv,v*1.08+bo*.10*u*sin(gT*2.+v*2.));
    if(a.w<10.5&&a.w>10.15)p.y-=b.w;n=normalize(vec3(-sin(an)*(1.-2.*t),abs(cos(an))+.2,.1));p.yz=rot(.66)*p.yz;n.yz=rot(.66)*n.yz;
    if(a.w>12.9){float q=fract(gT*.24+b.w);p.x=p.x*(1.-.86*q)+sin(q*7.+b.y*6.3)*.30*q;p.y+=2.5*q*q+.5*q;p.z+=cos(q*7.+b.y*6.3)*.30*q;}
    return p+vec3(0,-.55,-.2)+gPos;}
  vec3 p=a.xyz;if(a.w>10.5&&a.w<12.5){vec3 c=vec3(1.85,-.02,0);p-=c;p.xy=rot(-gFrappe)*p.xy;n.xy=rot(-gFrappe)*n.xy;p+=c;}
  p.xz=rot(.46)*p.xz;n.xz=rot(.46)*n.xz;p.yz=rot(.10)*p.yz;return p*.92+vec3(0,.10,0)+gPos;}
vec3 cible(float f,vec4 a,vec4 b,float s,out vec3 n){vec3 p=forme(f,a,b,s,n);vec3 c=cycle(f,a,b,s);
  if(a.w<9.&&c.y>.001&&f<1.5){vec3 d;if(a.w>5.5)d=vec3(sin(s*60.)*.25,.85,-.75);else{vec3 g=a.xyz*1.15+vec3(0,-gT*.10,0);d=vec3(sn(g),sn(g+17.3)*.7,sn(g+41.7))*1.1+vec3(a.x*.55,.42,-.75)+n*.25;}p+=d*c.y*c.x*c.x;}
  return p;}`;
const LIRE = /* glsl */`
uniform sampler2D tA,tAn,tB,tBn;uniform float uFA,uFB;
float graine(vec2 u){return h1(dot(u,vec2(311.7,127.1))+u.x*17.);}
/** Où en est une braise dans le passage d'une forme à l'autre : le bas s'enroule d'abord. */
float avance(float s,float ya){return clamp(gM*1.75-.25*h1(s*71.)-.5*clamp(.5+ya*.22,0.,1.),0.,1.);}
/** Le passage : la matière s'écoule en double hélice, le caducée, de l'ancienne forme vers la nouvelle. */
vec3 but(vec2 u,float s,out vec3 n,out float w,out float q){vec4 a=texture2D(tA,u),b=texture2D(tB,u),an=texture2D(tAn,u),bn=texture2D(tBn,u);q=avance(s,a.w>9.?h1(s*5.)*4.-2.:a.y);w=0.;
  if(q>.9995)return cible(uFB,b,bn,s,n);if(q<.0005)return cible(uFA,a,an,s,n);
  vec3 n2;vec3 A=cible(uFA,a,an,s,n2),B=cible(uFB,b,bn,s,n);w=smoothstep(0.,.24,q)*(1.-smoothstep(.76,1.,q));
  float br=step(.5,h1(s*29.))*3.14159,y=mix(A.y,B.y,smoothstep(.15,.85,q))*1.12,ang=y*2.35+br-gT*3.4,R=.66*mix(.35,1.,smoothstep(-2.4,.6,y))*smoothstep(3.1,1.9,y);
  vec3 H=vec3(cos(ang)*R,y,sin(ang)*R-.35)+boule(s)*(.075+.10*pow(h1(s*7.7),3.))+gPos;
  n=normalize(mix(n,boule(s)*vec3(1,.6,1)+vec3(cos(ang),0,sin(ang))*.5,w));return mix(mix(A,B,smoothstep(.3,.7,q)),H,w);}`;
const MVT = /* glsl */`
uniform float uTurb,uVoix,uCendre,uParle,uJ,uJn,uEtincelle,uNaissance,uReveil,uEclat;uniform vec3 uVent,uVentV,uJet,uTexte;
vec3 tourb(vec3 p){vec3 q=p*1.1+vec3(0,-uTps*.18,uTps*.07);return vec3(sn(q),sn(q+vec3(31.4,7.,3.)),sn(q+vec3(-9.,17.,41.)));}
void main(){vec2 u=gl_FragCoord.xy/resolution.xy;vec4 P=texture2D(tPos,u),W=texture2D(tVit,u);vec3 p=P.xyz,v=W.xyz;float s=graine(u),s2=h1(s*913.7+2.),s3=h1(s*377.1+5.);
  vec3 n;float w,q;passe();vec3 T0=but(u,s,n,w,q);present();vec3 T=but(u,s,n,w,q);float f=q>.5?uFB:uFA;vec4 a=q>.5?texture2D(tB,u):texture2D(tA,u);
  vec3 vT=(T-T0)/max(uDt,1e-4);float lt=length(vT);if(lt>40.)vT*=40./lt;vec3 cy=cycle(f,a,q>.5?texture2D(tBn,u):texture2D(tAn,u),s);if(cy.x<uDt*cy.z*2.5&&cy.y>0.)vT=vec3(0);if(f>2.5&&f<3.5&&a.w>11.6&&a.w<12.9&&fract(uPage+a.z)<uDt*.6)vT=vec3(0);
  // lib : 1 = la braise vole librement, 0 = elle tient sa place. Tout ce qui est lancé redevient peu à peu forme.
  float lib=max(0.,W.w-uDt*mix(.75,1.25,s3));
  float tenue=pow(1.-lib,2.6);vec3 d=T-p;float l=length(d);d*=min(1.,1.1/max(l,1e-4));float k=mix(170.,300.,s2)*tenue,c=mix(1.4,mix(20.,27.,s3),tenue);
  vec3 F=d*k+tourb(p)*(uTurb*4.+lib*4.5);vec3 rep=vT*tenue;
  if(f>3.5&&lib>.02)F.y-=6.5*lib;
  bool mot=s2>.980&&f<.5&&q>.99;if(mot&&uParle>.02){float z=fract(uTps*(.42+.2*s3)+s*9.);float cot=s3>.5?1.:-1.;vec3 V=z<.34?vec3(cot*(.9+1.3*h1(s*51.)),-.9+1.7*h1(s*83.),.7+.6*h1(s*23.))-p:uTexte-p;F=V*(z<.34?7.:3.4)+tourb(p*1.6)*2.6;c=z<.34?2.6:2.;rep=vec3(0);}
  vec3 r=p-uVent;r.z*=.5;float g=exp(-dot(r,r)*3.2)*min(1.,length(uVentV)*1.3);F+=(uVentV*46.+normalize(r+1e-4)*length(uVentV)*16.)*g;lib=max(lib,g*.75);
  // l'échec : tout se défait, du panache vers le cou, et rien ne reste debout. Les yeux s'éteignent en dernier.
  if(uCendre>0.){float ordre=a.w>9.?clamp(1.1-a.y*.5,0.,2.)*.6+s*.7:a.w>5.5?.0:(a.w>4.5?2.35:clamp(2.35-a.y*.85,.25,3.6)*.56+s*.62+.42*sn(a.xyz*1.9));if(uCendre*4.6>ordre){float e=uCendre*4.6-ordre;float sol=-1.92+.42*exp(-dot(p.xz,p.xz)*.42)*s2+.06*sn(vec3(p.xz*1.7,2.));rep=vec3(0);
    F=vec3(0,-5.2-1.6*s3,0)*smoothstep(0.,.35,e)+tourb(p*1.2)*2.2*exp(-e*.8);c=.7;if(s3>.9){F=vec3(sin(s*50.)*.4,1.5,-.3)+tourb(p*1.1)*2.6;c=1.1;}else if(p.y<=sol+.012){F=vec3(0);v*=.4;v.y=max(0.,sol-p.y)*8.;c=14.;}}lib=0.;}
  if(uReveil>.5){lib=1.;v+=vec3((s2-.5)*1.4-p.x*.6,2.4+2.2*s3,(s3-.5)*1.2);}
  v+=F*uDt;v=rep+(v-rep)*exp(-c*uDt);float vm=length(v);if(vm>42.)v*=42./vm;
  if(uJn>0.&&fract(s-uJ)<uJn){vec3 z=h31(s*77.)-.5;v=vec3(z.x*2.6,3.2+z.y*4.2,1.2+z.z*1.6);lib=1.;}
  if(mot&&uParle>.02&&fract(uTps*(.42+.2*s3)+s*9.)<uDt*(.42+.2*s3)*1.5)v=vec3((s3>.5?.7:-.7),-.3,1.9);
  if(f>3.5&&s2<.055&&uEtincelle<uDt*1.01){vec3 z=h31(s*31.+uTps)-.5;v=vec3(z.x*9.,1.6+abs(z.y)*9.,z.z*7.+.8);lib=1.;}
  if(uEclat<uDt*1.01&&s2<.06){v=normalize(p-vec3(0,.4,-.7)+(h31(s*3.)-.5)*.7)*(1.8+3.6*s3);lib=1.;}
  if(uNaissance<1.){float z=smoothstep(s*.5,s*.5+.5,uNaissance);lib=max(lib,1.-z);}
  gl_FragColor=vec4(v,lib>0.?lib:-w);}`;
const PLACE = /* glsl */`
uniform float uJ,uJn,uParle,uEtincelle,uVoix,uCendre,uTenu;uniform vec3 uJet;
void main(){vec2 u=gl_FragCoord.xy/resolution.xy;vec4 P=texture2D(tPos,u),W=texture2D(tVit,u);float s=graine(u),s2=h1(s*913.7+2.),s3=h1(s*377.1+5.);vec3 p=P.xyz+W.xyz*uDt;float ch=P.w;
  present();vec3 n;float w,q;vec3 T=but(u,s,n,w,q);float f=q>.5?uFB:uFA;vec4 a=q>.5?texture2D(tB,u):texture2D(tA,u);vec3 cy=cycle(f,a,q>.5?texture2D(tBn,u):texture2D(tAn,u),s);
  if(cy.y>.001&&cy.x<uDt*cy.z*1.2&&W.w<.05&&uCendre<=0.&&(q>.99||q<.01))p=T;
  // un outil est rigide : une fois formé, il suit sa trajectoire sans aucun retard
  if(uTenu>0.&&W.w<.02&&q>.99&&uFB>1.5&&!(uFB<3.5&&cy.y>.5))p=mix(p,T,uTenu);
  float vise=max(smoothstep(1.2,6.,length(W.xyz))*smoothstep(0.,.25,W.w),w*.40);ch+=(vise-ch)*(1.-exp(-uDt*(vise>ch?10.:2.2)));
  if(uJn>0.&&fract(s-uJ)<uJn){vec3 z=h31(s*77.)-.5;p=uJet+vec3(z.x*.7,z.y*.75,z.z*.3);ch=1.;}
  if(s2>.980&&f<.5&&uParle>.02&&fract(uTps*(.42+.2*s3)+s*9.)<uDt*(.42+.2*s3)*1.5){vec3 m=vec3(0,0,1);p=pose(vec3((s3-.5)*.22,-.77,.36),2.,m);ch=1.;}
  if(f>3.5&&s2<.055&&uEtincelle<uDt*1.01){vec3 z=h31(s*31.+uTps)-.5;vec3 m;p=forme(4.,vec4(-.72+z.x*.34,-.36,z.y*.3,10.),vec4(0),s,m);ch=1.5;}
  gl_FragColor=vec4(p,ch);}`;

/** Couleur et taille, une fois par braise : le sommet les relit, au lieu de tout recalculer aux quatre coins. */
const COULEUR = /* glsl */`
uniform float uChaleur,uSolide,uCendre,uVoix,uOnde,uParle,uMine;uniform vec3 uT,uChaud,uTexte;
void main(){vec2 ref=gl_FragCoord.xy/resolution.xy;vec4 P=texture2D(tPos,ref),W=texture2D(tVit,ref);float s=graine(ref),s2=h1(s*913.7+2.),s3=h1(s*377.1+5.);present();
      vec3 n;float w,q0;vec3 T=but(ref,s,n,w,q0);float f=q0>.5?uFB:uFA;vec4 a=q0>.5?texture2D(tB,ref):texture2D(tA,ref),nn=q0>.5?texture2D(tBn,ref):texture2D(tAn,ref);vec3 cy=cycle(f,a,nn,s);
      bool buste=a.w<9.;float loin=clamp(W.w*1.4,0.,1.);n=normalize(mix(n,vec3(0,.2,1),loin));float ao=buste?nn.w*nn.w:1.;float ch=P.w,joint=4.*w*(1.-w);float usure=cy.y*cy.x*cy.x;
      vec3 cle=normalize(vec3(-.62,.62,.62));float dif=max(0.,dot(n,cle));dif=dif*.9+.1*max(0.,n.z);float cont=pow(1.-clamp(n.z,0.,1.),2.4);float dr=max(0.,dot(n,normalize(vec3(.95,.1,-.12))));
      vec3 cendre=vec3(.74,.655,.56);vec3 alb=cendre;float em=0.;
      if(buste){if(a.w<.5)alb=mix(uT*.85,cendre,smoothstep(.05,.75,dif));else if(a.w<1.5)alb=mix(cendre*.34,uT*.60,.66);else if(a.w<2.5){alb=uT*1.1;em=.8;}else if(a.w<4.5){float r=length(a.xy-vec2(sign(a.x)*.75,.3));alb=mix(cendre*.95,uT,smoothstep(.8,2.3,r)*.8);em=smoothstep(1.3,2.3,r)*.4;}else if(a.w>5.5){float h=smoothstep(1.0,1.95,length(a.xyz-vec3(0,.3,-.45)));alb=mix(uChaud,uT,smoothstep(0.,.5,h))*.8;em=1.35-h*.9;}}
      vec3 c=alb*dif*1.3*mix(.35,1.,ao)+uT*(cont*.42+dr*.95)*mix(.4,1.,ao)+uT*.07*(1.-ao)+uT*em*.55;
      if(buste){float veine=smoothstep(.16,.0,abs(sn(a.xyz*vec3(1.5,1.1,1.5)+vec3(0,-uTps*.10,uTps*.05))))*smoothstep(-.2,.5,sn(a.xyz*.8+vec3(4.,uTps*.07,0)));c+=uT*veine*uChaleur*1.05;
        c=mix(c,uT*(.55+.5*s3),smoothstep(.02,.30,usure)*.85);}
      else if(f<1.5){float i=nn.x;c=uT*(.38+.75*dif);if(a.w>10.9)c=mix(uT,uChaud,.75)*(1.5+.9*sn(a.xyz*3.+uTps*.9));else if(a.w>10.7)c=uChaud*(.55+1.5*dif);else if(a.w>10.5)c=mix(uT,uChaud,cy.x)*(.3+1.4*cy.x);else{float arc=fract((a.x*(i<.5?-1.:1.))/6.2832+uTps*(.16+.05*i)+i*.37);c=uT*(.30+.30*dif)+uChaud*pow(arc,9.)*1.5;if(a.w>10.2)c+=uT*.45;}}
      else if(f<2.5){float av=smoothstep(-.75,.75,P.z+.3);float bal=atan(P.z+.3,P.x);float fa=pow(.5+.5*cos(bal-uTps*1.7),40.);c=uT*(.03+.30*av);if(a.w>10.9)c=mix(uT*.95,cendre,.35*dif)*(.10+(.42+.85*dif)*av)+uChaud*fa*av*.55;if(a.w>11.2)c*=1.45;
        if(a.w>10.5&&a.w<10.7){float t=fract(uTps*.30+h1(nn.y+3.)),z=t*1.35-nn.x;c=(uT*.35+uChaud*2.2*smoothstep(.30,0.,z)*step(0.,z))*(.12+av);}if(a.w>10.7&&a.w<10.9)c=uChaud*(.2+1.5*av);}
      else if(f<3.5){float enc=(abs(a.w-11.)<.1||abs(a.w-12.5)<.1)?1.:0.;c=mix(cendre*(.07+.42*dif),uT*(.45+.35*dif)+uChaud*.9*pow(.5+.5*sin(a.y*4.5+a.x*1.2+uTps*2.4),14.),enc);if(a.w<10.5&&a.w>10.15)c=mix(cendre,uT,.45)*(.22+.75*dif);if(a.w>12.9)c=mix(uT,uChaud,.5)*(1.3-.7*cy.x);}
      else{float ig=step(12.9,a.w);float coup=exp(-uOnde*2.6);c=mix(cendre*.36,uT*.4,.35)*(.10+1.5*dif)+uT*dr*.75+uT*cont*.25;if(a.w>10.9&&a.w<12.9)c=a.w>11.9?mix(cendre*.6,uT*.7,.5)*(.12+1.0*dif)+uT*dr*.5:mix(cendre*.55,uT*.35,.25)*(.14+1.6*dif)+uT*dr*.9;if((a.w>11.3&&a.w<11.5)||(a.w>12.2&&a.w<12.4))c+=uT*.55;
        c=mix(c,uT*1.1+uChaud*(.35+1.5*coup),ig);vec3 e=P.xyz-forme(4.,vec4(-.72,-.36,0,10),vec4(0),s,T);c+=mix(uT,uChaud,.6)*exp(-dot(e,e)*3.2)*(.16+1.5*coup)*(1.-ig);}
      if(a.w>4.5&&a.w<5.5){vec2 e=vec2(abs(a.x)-.31,a.y-.01);float ir=smoothstep(.115,.03,length(e));c=mix(uT*.5,uChaud*3.2,ir)*uYeux;}
      if(a.w<.5){float bo=exp(-pow((a.y+.765)*9.,2.)-a.x*a.x*14.)*step(.1,a.z);c+=uChaud*bo*uBouche*.45;float r=length(a.xyz-vec3(0,-.77,.4));c+=uT*uParle*.7*pow(max(0.,sin(r*7.-uTps*7.)),10.)*exp(-r*1.3)*(.4+uVoix);}
      c=mix(c,mix(uT*(h1(s*29.)>.5?1.:.42),uChaud,smoothstep(.45,1.2,ch)*.55+.25*pow(.5+.5*sin(q0*40.-uTps*5.),6.)*w)*(.42+.45*ch)*(1.-.35*joint),clamp(max(w,ch*.85),0.,1.)*.9);
      if(w>0.){vec3 se=h1(s*29.)>.5?mix(uT*.5,cendre*1.15,smoothstep(.1,.8,dif))*(.12+1.35*dif)+uT*dr*.8:uT*(.10+.95*dif)+uT*cont*.35+uChaud*dr*.25;c=mix(c,se,w*w);}
      if(uCendre>0.){float pose=smoothstep(2.4,.2,length(W.xyz))*smoothstep(-1.2,-1.6,P.y);vec3 mort=vec3(.20,.18,.17)*(.45+.5*s2)+uT*step(.955,s3)*(.9+.8*sin(uTps*1.7+s*60.));float t=clamp(uCendre*4.6-.2-s,0.,1.);c=mix(c,mix(s2<.30?mix(uT,uChaud,.3)*.95:mix(vec3(.30,.26,.24),uT*.5,.35)*(.5+.6*dif),mort,pose),t*((a.w>4.5&&a.w<5.5&&uCendre<.68)?0.:1.));}
      float fr=uSolide*5.3-2.1-a.y;float pris=smoothstep(0.,.12,fr)*step(a.w,8.)*(1.-smoothstep(.02,.2,W.w));c+=uChaud*exp(-pow(fr*7.,2.))*step(a.w,8.)*step(-.1,uSolide)*2.;
      float ta=(.0074+.0088*s2*s2)*uMine;if(buste)ta*=a.w>1.5&&a.w<2.5?.92:a.w<.5?.86:1.;else ta*=a.w>10.5&&f<1.5?1.05:.95;
      float vie=cy.y>.0?smoothstep(0.,.08,cy.x)*(1.-smoothstep(.45,1.,cy.x)*smoothstep(.03,.22,cy.y)):1.;ta*=mix(vie,1.,clamp(max(w,uCendre*3.),0.,1.));ta*=1.+.55*ch*step(.9,s3);ta*=1.-pris;if(uCendre>0.&&s3>.9)ta*=1.-smoothstep(.55,.95,uCendre);ta*=mix(1.,.80,w)*(1.-.45*joint);
      if(s2>.980&&f<.5)ta*=mix(1.,smoothstep(.25,.75,length(P.xy-uTexte.xy)),uParle);
      if(f>2.5&&f<3.5&&a.w>11.6&&a.w<12.9){float t=fract(uPage+a.z);ta*=smoothstep(0.,.05,t)*(1.-smoothstep(.95,1.,t));}
      gl_FragColor=vec4(min(c,vec3(2.4)),ta);}`;

async function maillage(b64) {
  const o = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
  const d = await new Response(new Blob([o]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer(), v = new DataView(d);
  const nv = v.getUint32(0, true), nf = v.getUint32(4, true), e = v.getFloat32(8, true); let k = 12;
  const pos = Float32Array.from(new Int16Array(d.slice(k, k += nv * 6)), x => x * e), ix = new Uint16Array(d.slice(k, k += nf * 6)), ao = new Uint8Array(d.slice(k, k += nv)), part = new Uint8Array(d.slice(k));
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.setIndex(new THREE.BufferAttribute(ix, 1)); g.computeVertexNormals();
  g.setAttribute("ao", new THREE.BufferAttribute(Float32Array.from(ao, x => x / 255), 1)); g.setAttribute("part", new THREE.BufferAttribute(Float32Array.from(part, x => x % 8), 1)); g.trait = Float32Array.from(part, x => (x >> 3) / 15); return g;
}
const ad = (a, b, k) => a + (b - a) * k, R = Math.random;

/** Données de chaque forme : deux textures (position + pièce, normale + occultation). */
function formes(geo, N, cote) {
  const demi = a => Uint16Array.from(a, THREE.DataUtils.toHalfFloat);
  const cree = f => { const a = new Float32Array(N * 4), b = new Float32Array(N * 4); for (let i = 0; i < N; i++) { const [p, q] = f(i, a, b); a.set(p, i * 4); b.set(q, i * 4); } return { a: demi(a), b: demi(b), ra: a, rb: b }; };
  const P = geo.attributes.position, Nn = geo.attributes.normal, AO = geo.attributes.ao, PT = geo.attributes.part, ix = geo.index.array, nf = ix.length / 3, cum = new Float64Array(nf);
  const A = new THREE.Vector3(), B = new THREE.Vector3(), C = new THREE.Vector3(); let S = 0;
  for (let f = 0; f < nf; f++) { const [i, j, k] = [ix[f * 3], ix[f * 3 + 1], ix[f * 3 + 2]]; A.fromBufferAttribute(P, i); B.fromBufferAttribute(P, j); C.fromBufferAttribute(P, k); const y = (A.y + B.y + C.y) / 3, z = (A.z + B.z + C.z) / 3, x = Math.abs(A.x);
    let w = [1.9, .95, 1.05, 2.7, 2.7, 2.6, .95][PT.getX(i)]; if (PT.getX(i) === 0) { // clair-obscur : les braises vont où tombe la lumière, l'ombre reste vide
      const nx = Nn.getX(i), ny = Nn.getY(i), nz = Nn.getZ(i), jour = Math.max(0, -.50 * nx + .55 * ny + .67 * nz), contre = Math.max(0, .93 * nx + .1 * ny - .1 * nz) ** 2; w *= .10 + 1.25 * jour ** 1.6 + .75 * contre;
      if (z > -.15 && y > -1.2) w *= 1.5; if (z > .05 && x < .34 && y < .16 && y > -1) w *= 1.5; w *= THREE.MathUtils.smoothstep(y, -2.05, -1.0) ** 1.3; }
    if (z < -1) w *= .45;
    S += B.sub(A).cross(C.sub(A)).length() * w; cum[f] = S; }
  const buste = cree(() => { for (;;) { const r = R() * S; let lo = 0, hi = nf - 1; while (lo < hi) { const m = lo + hi >> 1; cum[m] < r ? lo = m + 1 : hi = m; } let u = R(), v = R(); if (u + v > 1) { u = 1 - u; v = 1 - v; } const w = 1 - u - v, t = [ix[lo * 3], ix[lo * 3 + 1], ix[lo * 3 + 2]];
    const m = (at, d) => at.getComponent(t[0], d) * w + at.getComponent(t[1], d) * u + at.getComponent(t[2], d) * v; const p = PT.getX(t[0]), tr = geo.trait[t[0]] * w + geo.trait[t[1]] * u + geo.trait[t[2]] * v; if (p > 2 && p < 5 && R() > .10 + tr ** 5) continue; let n = [0, 1, 2].map(d => m(Nn, d)); if (p > 2 && p < 5 && n[2] < 0) n = n.map(q => -q); const L = Math.hypot(...n) || 1;
    return [[m(P, 0), m(P, 1), m(P, 2), p], [...n.map(q => q / L), m(AO, 0)]]; } });
  // Réfléchit : le casque s'ouvre en sphère armillaire. Anneaux gradués, astres, noyau, et les idées qui montent du crâne.
  const V3 = () => { const z = 2 * R() - 1, a = R() * 6.283, s = Math.sqrt(1 - z * z); return new THREE.Vector3(s * Math.cos(a), z, s * Math.sin(a)); }, RG = 1.4;
  const pensee = () => cree(i => { const p = buste.ra[i * 4 + 3]; if (p < .5 || p === 5) return [buste.ra.slice(i * 4, i * 4 + 4), buste.rb.slice(i * 4, i * 4 + 4)];
    const q = R(); if (q < .13) { const v = V3(); return [[v.x, v.y, v.z, 11], [0, 0, 1, 1]]; } if (q < .21) return [[R(), R() * 6.283, 0, 10.6], [0, 0, 0, 1]];
    if (q < .29) { const j = R() * 6 | 0, k = [0, 1, 1, 2, 3, 3][j]; return [[j * 1.9, [.60, .90, 1.18, 1.46][k], 0, 10.8], [k, 0, 0, 1]]; }
    const j = q < .39 ? 0 : q < .53 ? 1 : q < .73 ? 2 : 3, r = [.60, .90, 1.18, 1.46][j]; let a = R() * 6.283, o = (R() < .5 ? 1 : -1) * [.018, .028, .045, .07][j] + (R() - .5) * .012, w = 10, d = (R() - .5) * .014;
    if (R() < .30) { const n = [24, 36, 48, 72][j]; a = Math.round(a / 6.283 * n) / n * 6.283 + (R() - .5) * .008; o = (R() - .5) * [.036, .056, .09, .14][j]; w = 10.3; } return [[a, r + d, o, w], [j, 0, 0, 1]]; });
  // Cherche : la Terre, ses côtes, et les routes du messager
  const TERRES = [[[-168,66],[-156,71],[-125,70],[-95,72],[-82,68],[-94,60],[-80,55],[-78,62],[-64,60],[-56,52],[-66,45],[-75,39],[-81,31],[-81,25],[-90,30],[-97,26],[-97,20],[-88,21],[-84,10],[-78,8],[-92,14],[-105,20],[-113,30],[-124,41],[-125,49],[-140,60],[-158,57]],
    [[-55,60],[-45,60],[-22,70],[-20,81],[-60,82],[-68,76],[-54,69]],[[-78,8],[-62,10],[-50,1],[-35,-6],[-39,-18],[-48,-26],[-58,-38],[-66,-46],[-70,-54],[-75,-48],[-71,-30],[-70,-18],[-81,-5]],
    [[-17,15],[-16,24],[-6,35],[10,37],[20,32],[32,31],[43,12],[51,12],[40,-4],[40,-16],[33,-27],[26,-34],[18,-34],[12,-17],[13,-5],[9,4],[-7,4]],[[-9,37],[-9,43],[-2,44],[-4,48],[4,52],[9,54],[11,58],[5,60],[14,68],[28,71],[42,67],[68,69],[80,73],[105,77],[140,73],[178,69],[178,64],[162,58],[157,51],[150,59],[137,54],[140,47],[130,42],[127,35],[121,40],[122,30],[114,22],[108,20],[109,12],[104,9],[100,14],[103,2],[98,9],[92,21],[80,15],[77,8],[72,20],[66,25],[57,26],[60,22],[52,16],[43,13],[35,28],[36,36],[27,37],[26,40],[40,41],[30,46],[23,38],[18,41],[12,45],[17,39],[12,42],[8,44],[0,40]],
    [[-6,50],[1,51],[-2,56],[-5,58],[-4,54]],[[131,31],[141,37],[145,43],[141,45],[139,38],[131,34]],[[114,-22],[122,-18],[131,-12],[137,-12],[141,-17],[143,-11],[153,-26],[150,-37],[140,-38],[131,-32],[115,-34]],[[96,5],[106,-6],[118,-8],[114,-7],[104,-2]],[[109,2],[118,6],[117,-3],[110,-3]],[[131,-1],[141,-3],[150,-10],[140,-8]],[[44,-16],[50,-15],[47,-25],[44,-22]],[[167,-46],[174,-41],[178,-38],[173,-35],[172,-43]]];
  const dans = (P, x, y) => { let d = false; for (let i = 0, j = P.length - 1; i < P.length; j = i++) if ((P[i][1] > y) !== (P[j][1] > y) && x < (P[j][0] - P[i][0]) * (y - P[i][1]) / (P[j][1] - P[i][1]) + P[i][0]) d = !d; return d; };
  const geoV = (lon, lat, r = RG) => { const a = lon * Math.PI / 180, b = lat * Math.PI / 180; return new THREE.Vector3(Math.cos(b) * Math.cos(a) * r, Math.sin(b) * r, -Math.cos(b) * Math.sin(a) * r); };
  const villes = [[2, 48], [-74, 40], [139, 35], [-46, -23], [37, -1], [151, -33], [77, 28], [-122, 37], [23, 38], [31, 30], [116, 40], [103, 1], [-99, 19], [18, -33]].map(v => geoV(...v)), arcs = [[0, 1], [0, 2], [1, 7], [8, 9], [0, 4], [6, 11], [11, 5], [1, 3], [2, 10], [9, 6], [4, 13], [7, 12], [8, 0], [10, 6]];
  const globe = () => cree(() => { const q = R(); let v;
    if (q < .54) { for (;;) { const lat = Math.asin(R() * 1.95 - .95) * 180 / Math.PI, lon = R() * 360 - 180; if (TERRES.some(P => dans(P, lon, lat))) { v = geoV(lon, lat, RG * (1 + R() * .012)); return [[v.x, v.y, v.z, 11], [0, 0, 1, 1]]; } } }
    if (q < .66) { const P = TERRES[Math.min(12, R() * R() * 13 | 0)], i = R() * P.length | 0, a = P[i], b = P[(i + 1) % P.length], t = R(); v = geoV(ad(a[0], b[0], t), ad(a[1], b[1], t), RG * 1.012); return [[v.x, v.y, v.z, 11.3], [0, 0, 1, 1]]; }
    if (q < .78) { const lat = R() < .5; v = lat ? geoV(R() * 360, [-60, -30, 0, 30, 60][R() * 5 | 0]) : geoV((R() * 12 | 0) * 30, R() * 180 - 90); return [[v.x, v.y, v.z, 10], [0, 0, 1, .8]]; }
    if (q < .93) { const k = R() * arcs.length | 0, [a, b] = arcs[k].map(i => villes[i]), t = R(), h = .10 + .24 * a.distanceTo(b) / RG; v = a.clone().lerp(b, t).normalize().multiplyScalar(RG * (1 + Math.sin(t * Math.PI) * h)).addScaledVector(V3(), .006); return [[v.x, v.y, v.z, 10.6], [t, k, 1, 1]]; }
    v = villes[R() * villes.length | 0].clone().multiplyScalar(1 + R() * R() * .10).addScaledVector(V3(), .022 * R()); return [[v.x, v.y, v.z, 10.8], [0, 0, 1, 1]]; });
  // Lit : la tranche, les lignes d'écriture, trois pages en vol, et les lettres qui s'envolent
  const mots = Array.from({ length: 16 }, (_, l) => { const m = []; let x = .13; while (x < .88 - (l % 5 === 4 ? .3 : 0)) { const w = .04 + ((l * 37 + m.length * 23) % 9) * .012; m.push([x, Math.min(.92, x + w)]); x += w + .025; } return m; });
  const ligne = () => { const l = R() * 16 | 0, m = mots[l][R() * mots[l].length | 0]; return [m[0] + R() * (m[1] - m[0]), (l - 7.5) / 9 + (R() - .5) * .032]; };
  const livre = () => cree(() => { const q = R(), cote = R() < .5 ? 1 : -1; let u, v;
    if (q < .16) { u = R() < .55 ? 1 : R(); v = u === 1 ? R() * 2 - 1 : R() < .5 ? 1 : -1; return [[u * 1.015, v * 1.015, cote, 10.3], [0, 1, 0, .02 + (R() * 6 | 0) * .028]]; }
    if (q < .50) { [u, v] = ligne(); return [[u, v, cote, 11], [0, 1, 0, 1]]; } if (q < .64) { u = Math.sqrt(R()); v = R() * 2 - 1; return [[u, v, cote, 10], [0, 1, 0, 1]]; }
    if (q < .90) { const p = (R() * 3 | 0) / 3, r = R(); if (r < .5) { [u, v] = ligne(); return [[u, v, p, 12.5], [0, 1, 0, 1]]; } if (r < .75) { u = R() < .6 ? 1 : R(); v = u === 1 ? R() * 2 - 1 : R() < .5 ? 1 : -1; } else { u = Math.sqrt(R()); v = R() * 2 - 1; } return [[u, v, p, 12], [0, 1, 0, 1]]; }
    [u, v] = ligne(); return [[u, v, cote, 13], [0, R(), 0, R()]]; });
  // Construit : enclume à corne, marteau de forgeron, lingot
  const EN = [[-2.15, -.47], [-1.75, -.62], [-1.2, -.74], [-.95, -.80], [-.80, -1.0], [-.84, -1.22], [-1.12, -1.36], [-1.18, -1.58], [.42, -1.58], [.36, -1.36], [.10, -1.22], [.06, -1.0], [.22, -.84], [.62, -.74], [.80, -.72], [.80, -.46], [-1.25, -.46], [-1.32, -.50]];
  const prof = (x, y) => { let w = y > -.80 ? .34 : y > -1.25 ? .34 - .14 * Math.sin((y + .80) / -.45 * Math.PI) : ad(.30, .46, Math.min(1, (-1.25 - y) / .2)); if (x < -1.2 && y > -.84) w *= Math.max(.03, 1 - ((-1.2 - x) / .97) ** 1.6); return w; };
  const per = EN.map((p, i) => Math.hypot(EN[(i + 1) % EN.length][0] - p[0], EN[(i + 1) % EN.length][1] - p[1])), PT2 = per.reduce((a, b) => a + b);
  const cyl = (a, b, r1, r2) => { const t = R(), q = R() * 6.283, d = b.clone().sub(a), u = new THREE.Vector3(0, 0, 1), w = d.clone().cross(u).normalize(), r = ad(r1, r2, t), n = u.multiplyScalar(Math.cos(q)).addScaledVector(w, Math.sin(q)); return [a.clone().lerp(b, t).addScaledVector(n, r).toArray(), n.toArray()]; }, v2 = (x, y) => new THREE.Vector3(x, y, 0);
  const forge = () => cree(() => { const q = R(); let p, n;
    if (q < .20) { let r = R() * PT2, i = 0; while (r > per[i]) r -= per[i++]; const a = EN[i], b = EN[(i + 1) % EN.length], t = r / per[i], x = ad(a[0], b[0], t), y = ad(a[1], b[1], t), w = prof(x, y); return [[x, y, (R() * 2 - 1) * w, 10], [b[1] - a[1], a[0] - b[0], 0, 1].map((z, k) => k < 3 ? -z / per[i] : z)]; }
    if (q < .43) { let x, y; do { x = -2.15 + R() * 2.95; y = -1.58 + R() * 1.12; } while (!dans(EN, x, y)); const g = R() < .8 ? 1 : -1; return [[x, y, g * prof(x, y), 10], [0, 0, g, 1]]; }
    if (q < .52) { const a = R() * 6.283, x = (R() * 2 - 1); return [[-.72 + x * .36, -.405 + Math.sin(a) * .055, Math.cos(a) * .11, 13], [0, Math.sin(a), Math.cos(a), 1]]; }
    if (q < .84) { // tête du marteau : section octogonale, table plate en bas, panne en coin en haut
      const t = R(), y = ad(-.36, .62, t), k = t < .10 ? .92 : t < .16 ? 1 : t < .30 ? .80 : t < .62 ? 1 : 1 - (t - .62) * 1.9, o = Math.round(R() * 8) / 8 * 6.283 + .39, m = R() < .35 ? 0 : (R() - .5) * .75, a = o + m, rr = .30 / Math.cos(m) * .95; if (R() < .16) { const r = Math.sqrt(R()) * .27; return [[-.72 + Math.cos(a) * r, -.36, Math.sin(a) * r, 11], [0, -1, 0, 1]]; }
      const zz = t > .62 ? ad(1, .92, t) : k; return [[-.72 + Math.cos(a) * rr * k, y, Math.sin(a) * rr * zz, (t > .10 && t < .16) || (t > .30 && t < .34) ? 11.4 : 11], [Math.cos(a), 0, Math.sin(a), 1]]; }
    [p, n] = cyl(v2(-.5, .12), v2(1.85, .02), .058, .088); if (R() < .3) { const k = (R() * 9 | 0) / 9; p[0] = .95 + k * .85 + (R() - .5) * .02; return [[...p, 12.3], [...n, 1]]; } return [[...p, 12], [...n, 1]]; });
  return [() => buste, pensee, globe, livre, forge];
}

export async function nuee(toile, b64, { cote = 256, accent = "#e68e0d", bloom = true } = {}) {
  const N = cote * cote, geo = await maillage(b64), rd = new THREE.WebGLRenderer({ canvas: toile, antialias: false, alpha: false, depth: false, stencil: false, powerPreference: "low-power" });
  rd.toneMapping = THREE.ACESFilmicToneMapping; rd.toneMappingExposure = 1.0; rd.autoClear = false;
  const sc = new THREE.Scene(), cam = new THREE.PerspectiveCamera(27, 1, 6, 40); sc.background = null; // noir : la page incruste en « screen »
  const fab = formes(geo, N, cote), F = [fab[0]()], forme_ = i => F[i] ??= (() => { const f = fab[i](); return { a: f.a, b: f.b, ra: i === 4 ? f.ra : null }; })();
  const tx = d => { const t = new THREE.DataTexture(d, cote, cote, THREE.RGBAFormat, THREE.HalfFloatType); t.needsUpdate = true; return t; }, vide = () => tx(new Uint16Array(N * 4)), paires = [{ a: tx(F[0].a), b: tx(F[0].b) }, { a: vide(), b: vide() }];
  const cibleRT = type => new THREE.WebGLRenderTarget(cote, cote, { type, format: THREE.RGBAFormat, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, depthBuffer: false, generateMipmaps: false });
  const rP = [0, 1].map(() => cibleRT(THREE.FloatType)), rV = [0, 1].map(() => cibleRT(THREE.HalfFloatType)), rC = cibleRT(THREE.HalfFloatType); let tour = 0;
  const V3 = (x = 0, y = 0, z = 0) => ({ value: new THREE.Vector3(x, y, z) }), n0 = v => ({ value: v });
  const U = { uTps: n0(0), uAile: n0(.2), uAileP: n0(.2), uBouche: n0(0), uBoucheP: n0(0), uFrappeP: n0(0), uPageP: n0(0), uMP: n0(1), uTeteP: { value: new THREE.Matrix3() }, uPosP: V3(), uVie: n0(1), uEclat: n0(9), uDepart: n0(0), uTenu: n0(0), uYeux: n0(.4), uFrappe: n0(0), uPage: n0(0), uTete: { value: new THREE.Matrix3() }, uPos: V3(), tA: n0(paires[0].a), tAn: n0(paires[0].b), tB: n0(paires[0].a), tBn: n0(paires[0].b), uFA: n0(0), uFB: n0(0), uM: n0(1),
    uDt: n0(0), uTurb: n0(.1), uVoix: n0(0), uCendre: n0(0), uParle: n0(0), uJ: n0(0), uJn: n0(0), uEtincelle: n0(9), uNaissance: n0(0), uFige: n0(0), uReveil: n0(0), uVent: V3(0, 0, 9), uVentV: V3(), uJet: V3(0, -3, .4), uTexte: V3(0, -2.9, .6),
    uT: n0(new THREE.Color(accent)), uChaud: n0(new THREE.Color()), uChaleur: n0(.3), uSolide: n0(-.2), uPx: n0(1), uAsp: n0(1), uOnde: n0(9), uMine: n0(1) };
  Object.assign(U, { tPos: n0(null), tVit: n0(null) });
  const passeCalcul = src => new FullScreenQuad(new THREE.ShaderMaterial({ uniforms: U, defines: { resolution: `vec2(${cote}.,${cote}.)` }, depthTest: false, depthWrite: false, toneMapped: false, vertexShader: "void main(){gl_Position=vec4(position.xy,0.,1.);}", fragmentShader: "uniform highp sampler2D tPos,tVit;" + src }));
  const cV = passeCalcul(COMMUN + LIRE + MVT), cP = passeCalcul(COMMUN + LIRE + PLACE), cC = passeCalcul(COMMUN + LIRE + COULEUR);
  { const g = new FullScreenQuad(new THREE.ShaderMaterial({ vertexShader: "void main(){gl_Position=vec4(position.xy,0.,1.);}", fragmentShader: `${COMMUN.slice(COMMUN.indexOf("float h1"), COMMUN.indexOf("mat2 rot"))}void main(){vec2 u=gl_FragCoord.xy/${cote}.;float s=h1(dot(u,vec2(311.7,127.1))+u.x*17.);gl_FragColor=vec4(boule(s)*2.6*pow(h1(s*9.),.333)-vec3(0,0,.5),.9);}` })); rd.setRenderTarget(rP[0]); g.render(rd); g.material.dispose(); rd.setRenderTarget(rV[0]); rd.clear(); rd.setRenderTarget(null); }

  // Les braises : disques opaques étirés par la vitesse, éclairés par la normale de leur place
  const ig = new THREE.InstancedBufferGeometry(); ig.setAttribute("position", new THREE.BufferAttribute(new Float32Array([-1, -1, 0, 1, -1, 0, 1, 1, 0, -1, 1, 0]), 3)); ig.setIndex([0, 1, 2, 0, 2, 3]);
  const ref = new Float32Array(N * 2); for (let i = 0; i < N; i++) ref.set([(i % cote + .5) / cote, (Math.floor(i / cote) + .5) / cote], i * 2); ig.setAttribute("ref", new THREE.InstancedBufferAttribute(ref, 2)); ig.instanceCount = N;
  const uR = { tPos: n0(null), tVit: n0(null), tCoul: n0(null) };
  const mb = new THREE.ShaderMaterial({ uniforms: uR, vertexShader: /* glsl */`
    attribute vec2 ref;uniform highp sampler2D tPos,tVit,tCoul;varying vec3 vC;varying vec2 vQ;
    void main(){vec4 P=texture2D(tPos,ref),W=texture2D(tVit,ref),C=texture2D(tCoul,ref);float ta=C.a,w=max(0.,-W.w);
      vec4 q=modelViewMatrix*vec4(P.xyz,1.);vec2 dv=(modelViewMatrix*vec4(W.xyz,0.)).xy;
      float vm=length(dv);vec2 ax=vm>.001?dv/vm:vec2(1,0);float et=min(vm*.017,.17)*smoothstep(1.4,3.,vm)*(1.-.75*w);vec2 k=ax*position.x*(ta+et*step(.0008,ta))+vec2(-ax.y,ax.x)*position.y*ta*(1.-.35*smoothstep(1.,5.,vm));
      q.xy+=k;gl_Position=projectionMatrix*q;vC=C.rgb;vQ=position.xy;if(ta<.0008)gl_Position=vec4(2,2,2,1);}`,
    fragmentShader: `varying vec3 vC;varying vec2 vQ;void main(){float d=dot(vQ,vQ);if(d>1.)discard;gl_FragColor=vec4(min(vC,vec3(2.4))*(1.-.35*d),1.);\n#include <tonemapping_fragment>\n#include <colorspace_fragment>\n}` });
  const braises = new THREE.Mesh(ig, mb); braises.frustumCulled = false; sc.add(braises);

  // Le corps : masque de profondeur quand il est nuée, bronze quand il est pris
  const greffe = (m, frag, rentre = 0) => { m.defines = { ...m.defines, RENTRE: rentre.toFixed(3), ...(rentre ? { RECUL: ".060" } : {}) }; m.onBeforeCompile = s => { Object.assign(s.uniforms, U);
    s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nattribute float ao,part;varying vec3 vO;varying float vA,vPa;" + COMMUN).replace("#include <beginnormal_vertex>", "present();vec3 nP=normal;vec3 pP=pose(position,part,nP);vec3 objectNormal=nP;").replace("#include <project_vertex>", "#include <project_vertex>\n#ifdef RECUL\nmvPosition.z-=RECUL*(part>2.5?4.5:1.);gl_Position=projectionMatrix*mvPosition;\n#endif").replace("#include <begin_vertex>", "vec3 nQ=normal;vec3 transformed=pose(position,part,nQ);vO=position;vA=ao;vPa=part;transformed-=nQ*RENTRE;");
    s.fragmentShader = s.fragmentShader.replace("#include <common>", "#include <common>\nvarying vec3 vO;varying float vA,vPa;uniform float uSolide,uCendre,uCasque,uChair;uniform vec3 uT,uChaud;" + COMMUN).replace("#include <emissivemap_fragment>", frag).replace("#include <opaque_fragment>", "#include <opaque_fragment>\ngl_FragColor.rgb=min(gl_FragColor.rgb,vec3(1.5));"); }; return m; };
  U.uCasque = n0(1); U.uChair = n0(1);
  const masque = new THREE.Mesh(geo, greffe(new THREE.MeshStandardMaterial({ side: THREE.DoubleSide, colorWrite: false, }), `if(vO.y<-1.25+.3*sn(vO*3.)||uChair<.5||(vPa>.5&&uCasque<.5)||vPa>4.5)discard;`, .012)); masque.renderOrder = -1; masque.frustumCulled = false; sc.add(masque);
  const statue = new THREE.Mesh(geo, greffe(new THREE.MeshStandardMaterial({ color: 0xffffff, metalness: 1, roughness: .3, side: THREE.DoubleSide }), `float lim=uSolide*5.3-2.1+.10*sn(vO*4.);float de=lim-vO.y;if(de<0.||vO.y<-1.62+.28*sn(vO*2.7))discard;
    vec3 br=mix(uT,vec3(1.,.72,.40),.35)*.9;if(vPa<.5||(vPa>2.5&&vPa<4.6))br=mix(br,vec3(1.,.86,.66),.5);if(vPa>5.5)br=mix(uT,vec3(1.,.62,.25),.35);else if(vPa>4.5)br=vec3(.05);diffuseColor.rgb=br*mix(.25,1.,vA*vA);roughnessFactor=vPa<.5?.44:.30;totalEmissiveRadiance+=uChaud*3.*smoothstep(.09,0.,de)+uT*.9*smoothstep(.55,0.,de);if(vPa>5.5)totalEmissiveRadiance+=uT*.10;else if(vPa>4.5)totalEmissiveRadiance+=uChaud*1.1*uYeux;`)); statue.frustumCulled = false; statue.visible = false; sc.add(statue);
  // three.js garde UNE table d'éclairage partagée par tous les rendus de la page.
  let table = null; const tableDe = o => o.material && rd.properties.get(o.material).uniforms?.dfgLUT?.value;
  let env = null; const bronze = () => { if (env) return; const pm = new THREE.PMREMGenerator(rd), piece = new RoomEnvironment(); env = pm.fromScene(piece, .03, .1, 100, { size: 128 }); piece.traverse(o => { table ??= tableDe(o); }); piece.dispose(); pm.dispose(); sc.environment = env.texture; statue.visible = true; rd.compile(sc, cam); statue.visible = false; }; sc.environmentIntensity = .22; const cle = new THREE.DirectionalLight(0xfff0dd, 1.9); cle.position.set(-4, 4, 4); sc.add(cle); const co = new THREE.DirectionalLight(accent, 3); co.position.set(5, 1, -2); sc.add(co);
  // Image : une seule cible, 4 octets par point (R11G11B10), profondeur 16 bits ; la lueur descend et remonte une pyramide.
  const compact = { format: THREE.RGBFormat, type: THREE.UnsignedInt101111Type, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, generateMipmaps: false }, prof = new THREE.DepthTexture(4, 4, THREE.UnsignedShortType);
  const scene = new THREE.WebGLRenderTarget(4, 4, { ...compact, depthBuffer: true, depthTexture: prof }), pyr = Array.from({ length: bloom ? 5 : 0 }, () => new THREE.WebGLRenderTarget(4, 4, { ...compact, depthBuffer: false }));
  const plein = (frag, u, plus = {}) => new FullScreenQuad(new THREE.ShaderMaterial({ uniforms: u, depthTest: false, depthWrite: false, vertexShader: "varying vec2 v;void main(){v=position.xy*.5+.5;gl_Position=vec4(position.xy,0.,1.);}", fragmentShader: "varying vec2 v;uniform sampler2D t;uniform vec2 d;" + frag, ...plus }));
  const uB = { t: n0(null), d: { value: new THREE.Vector2() }, seuil: n0(0) }, uH = { t: n0(null), d: { value: new THREE.Vector2() }, g: n0(1) }, uI = { t: n0(null), d: { value: new THREE.Vector2() }, l: n0(null), force: n0(0), uTps: U.uTps };
  const descend = plein("uniform float seuil;vec3 s(vec2 o){vec3 c=min(texture2D(t,v+o*d).rgb,vec3(6.));return seuil>0.?c*smoothstep(seuil,seuil+.25,max(c.r,max(c.g,c.b))):c;}void main(){gl_FragColor=vec4((s(vec2(0))*4.+s(vec2(-1,-1))+s(vec2(1,-1))+s(vec2(-1,1))+s(vec2(1,1)))/8.,1.);}", uB, { toneMapped: false });
  const remonte = plein("uniform float g;vec3 s(vec2 o){return texture2D(t,v+o*d).rgb;}void main(){gl_FragColor=vec4(g*(s(vec2(-2,0))+s(vec2(2,0))+s(vec2(0,2))+s(vec2(0,-2))+2.*(s(vec2(-1,1))+s(vec2(1,1))+s(vec2(-1,-1))+s(vec2(1,-1))))/12.,1.);}", uH, { toneMapped: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, transparent: true });
  const finale = plein("uniform sampler2D l;uniform float force,uTps;void main(){vec3 c=texture2D(t,v).rgb"+(bloom ? "+texture2D(l,v).rgb*force" : "")+";gl_FragColor=vec4(c,1.);\n#include <tonemapping_fragment>\n#include <colorspace_fragment>\ngl_FragColor.rgb+=(fract(sin(dot(gl_FragCoord.xy,vec2(12.9898,78.233))+uTps)*43758.5453)-.5)/255.*step(.004,gl_FragColor.r);}", uI);
  const image = force => {
    rd.setRenderTarget(scene); rd.clear(); rd.render(sc, cam);
    if (bloom) { pyr.forEach((p, i) => { const src = i ? pyr[i - 1] : scene; uB.t.value = src.texture; uB.d.value.set(1 / src.width, 1 / src.height); uB.seuil.value = i ? 0 : .72; rd.setRenderTarget(p); descend.render(rd); });
      for (let i = pyr.length - 1; i > 0; i--) { uH.t.value = pyr[i].texture; uH.d.value.set(.5 / pyr[i].width, .5 / pyr[i].height).multiplyScalar(1.4); uH.g.value = .85; rd.setRenderTarget(pyr[i - 1]); remonte.render(rd); } uI.l.value = pyr[0].texture; }
    rd.setRenderTarget(null); uI.t.value = scene.texture; uI.force.value = force; finale.render(rd);
  };

  let nom = "repos", forme = 0, t = 0, dep = 0, r = [...REGLAGE.repos], teinte = new THREE.Color(accent), cT = new THREE.Color(accent), jets = 0, voix = 0, vCible = 0, coup = 9, cadr = { y: .46, z: 12.6 }, zz = 12.6, yy = .46, lacet = .38; const quat = new THREE.Quaternion(), port = new THREE.Quaternion(); const reg = { x: 0, y: 0, cx: 0, cy: 0 }, m4 = new THREE.Matrix4(), eu = new THREE.Euler(), ray = new THREE.Vector3(), vent = new THREE.Vector3(0, 0, 9), ventV = new THREE.Vector3();
  const blanc = new THREE.Color(1, .93, .8), ALARME = new THREE.Color("#e5392f");
  const poser = q => { if (q === nom) return; nom = q; dep = t; const f = q === "alerte" ? forme : FORME[q]; if (f !== forme) { U.tA.value = U.tB.value; U.tAn.value = U.tBn.value; U.uFA.value = forme; const lib = paires[0].a === U.tA.value ? paires[1] : paires[0], d = forme_(f); lib.a.image.data = d.a; lib.b.image.data = d.b; lib.a.needsUpdate = lib.b.needsUpdate = true; U.tB.value = lib.a; U.tBn.value = lib.b; U.uFB.value = f; U.uM.value = 0; forme = f; if (f === 2) U.uDepart.value = t; } if (q === "forge") coup = 0; if (q === "verifie") bronze(); };
  let sonReel = null, coupFait = -1, fini = false, revenu = 0; const lisse = (a, b, x) => { x = Math.min(1, Math.max(0, (x - a) / (b - a))); return x * x * (3 - 2 * x); };
  // Le marteau : élan ralenti, temps suspendu, chute accélérée, rebond. L'éclat part à l'image où la tête touche.
  const FORGE = 1.7, IMPACT = .70, marteau = q => q < .50 ? 1.02 * lisse(0, .50, q) : q < .58 ? 1.02 + .05 * Math.sin((q - .50) / .08 * Math.PI) : q < IMPACT ? 1.02 * (1 - ((q - .58) / (IMPACT - .58)) ** 2.4) : .13 * Math.sin(Math.min(1, (q - IMPACT) / .13) * Math.PI);
  const pas = dt => {
    U.uAileP.value = U.uAile.value; U.uBoucheP.value = U.uBouche.value; U.uFrappeP.value = U.uFrappe.value; U.uPageP.value = U.uPage.value; U.uMP.value = U.uM.value; U.uTeteP.value.copy(U.uTete.value); U.uPosP.value.copy(U.uPos.value);
    t += dt; const G = REGLAGE[nom], k = 1 - Math.exp(-dt * 3.2), te = t - dep; for (let i = 0; i < 4; i++) r[i] = ad(r[i], G[i], k);
    U.uTps.value = t; U.uDt.value = dt; U.uM.value = Math.min(1, U.uM.value + dt / 2.3); U.uNaissance.value = Math.min(1, U.uNaissance.value + dt * .5);
    // ailes : elles se replient d'abord, puis s'ouvrent (l'élan avant le geste)
    const elan = -.42 * Math.exp(-(((te - .16) / .13) ** 2)) + .30 * Math.exp(-(((te - .52) / .20) ** 2)); U.uAile.value = r[0] + elan * (forme < 2 ? 1 : 0) + .035 * Math.sin(t * 1.1);
    const cligne = (t % 4.7) < .13 || (t % 11.3) < .12 ? .08 : 1; U.uYeux.value = r[1] * cligne * (nom === "alerte" ? 1 - lisse(.70, .86, U.uCendre.value) : 1);
    if (nom === "parle") { const sy = Math.sin(t * 15.3) * .5 + .5, mot = Math.sin(t * 3.7) + Math.sin(t * 2.3 + 1) * .7 > -.55 ? 1 : 0; vCible = sy * mot * (.55 + .45 * Math.sin(t * 5.9) ** 2); } else vCible = 0; if (sonReel !== null) vCible = nom === "parle" ? Math.min(1, sonReel * 1.5) : 0;
    voix = ad(voix, vCible, 1 - Math.exp(-dt * 22)); U.uVoix.value = voix; U.uBouche.value = voix; U.uParle.value = ad(U.uParle.value, nom === "parle" ? 1 : 0, k);
    U.uTurb.value = r[2] + voix * .1; U.uChaleur.value = r[3] + .12 * Math.sin(t * .8) + voix * .25;
    U.uReveil.value = 0; if (nom === "alerte") U.uCendre.value = Math.min(1, U.uCendre.value + dt * .33); else if (U.uCendre.value > 0) { U.uCendre.value = 0; U.uReveil.value = 1; }
    U.uSolide.value = nom === "verifie" ? Math.min(1.12, U.uSolide.value + dt * (te > .45 ? .60 : 0)) : Math.max(-.2, U.uSolide.value - dt * 1.5); statue.visible = U.uSolide.value > -.05;
    if (U.uSolide.value > 1.05 && !fini) { fini = true; U.uEclat.value = 0; } else U.uEclat.value += dt; if (nom !== "verifie") fini = false;
    U.uFige.value = ad(U.uFige.value, nom === "verifie" ? 1 : 0, nom === "verifie" ? k : k * 2); U.uVie.value = (1 - U.uFige.value) * lisse(.6, 1, U.uNaissance.value);
    U.uTenu.value = forme > 1 && nom !== "alerte" ? lisse(2.2, 2.7, te) ** 2 : 0; U.uPage.value += dt * .19; const passage = U.uM.value < 1 && U.uFA.value !== forme; U.uCasque.value = forme >= 1 || passage ? 0 : 1; U.uChair.value = (forme < 2 && !passage && U.uCendre.value === 0 && t - revenu > 1.2 && U.uNaissance.value > .98) ? 1 : 0; if (U.uReveil.value) revenu = t;
    if (nom === "forge" && te > 2.7) { const x = te - 2.7, n = Math.floor(x / FORGE), q = x / FORGE - n; U.uFrappe.value = marteau(q); if (q >= IMPACT && coupFait !== n) { coupFait = n; coup = 0; } else coup += dt; } else { coupFait = -1; coup += dt; U.uFrappe.value = ad(U.uFrappe.value, 0, k); }
    U.uEtincelle.value = nom === "forge" ? coup : 9; U.uOnde.value = nom === "forge" ? coup : 9;
    const choc = nom === "forge" ? Math.exp(-coup * 9) * Math.cos(coup * 40) : 0; U.uPos.value.set(0, .035 * Math.sin(t * .75) * (nom === "forge" ? 0 : 1) - .035 * choc, 0);
    reg.x = ad(reg.x, reg.cx, 1 - Math.exp(-dt * 4)); reg.y = ad(reg.y, reg.cy, 1 - Math.exp(-dt * 4));
    // trois quarts par défaut : c'est l'angle qui montre la crête
    const quart = { repos: .38, ecoute: .16, reflechit: .34, parle: .20, verifie: .52, alerte: .30 }[nom] ?? .3; lacet = ad(lacet, quart, k * .55);
    eu.set((nom === "reflechit" ? .10 : nom === "repos" ? .05 : 0) + (nom === "ecoute" ? .10 : 0) - reg.y * .16 + voix * .012 + (nom === "verifie" ? -.07 : 0) + (nom === "alerte" ? .22 * lisse(0, .8, te) : 0), lacet + reg.x * .40 + Math.sin(t * .37) * .12, (nom === "ecoute" ? .10 : 0) + Math.sin(t * .29) * .025); quat.setFromEuler(eu); port.slerp(quat, 1 - Math.exp(-dt * 7)); U.uTete.value.setFromMatrix4(m4.makeRotationFromQuaternion(port));
    U.uJn.value = jets > 0 ? .0032 : 0; if (jets > 0) { jets--; U.uJ.value = (U.uJ.value + .1373) % 1; }
    ventV.multiplyScalar(Math.exp(-dt * 7)); U.uVent.value.copy(vent); U.uVentV.value.copy(ventV);
    cT.copy(nom === "alerte" ? ALARME : teinte); U.uT.value.lerp(cT, k); U.uChaud.value.copy(U.uT.value).lerp(blanc, .62); co.color.copy(U.uT.value);
    zz = ad(zz, cadr.z * (nom === "parle" ? .94 : forme > 1 ? .90 : 1), k * .6); yy = ad(yy, forme > 1 ? .02 : cadr.y, k * .6); cam.position.set(Math.sin(t * .13) * .25, yy - .02 * choc, zz); cam.lookAt(0, yy, -.4);
    // vitesse, puis place (avec la vitesse d'avant, comme mesuré), puis couleur
    const a = tour, b = tour = 1 - tour; U.tPos.value = rP[a].texture; U.tVit.value = rV[a].texture; rd.setRenderTarget(rV[b]); cV.render(rd); rd.setRenderTarget(rP[b]); cP.render(rd);
    U.tPos.value = rP[b].texture; U.tVit.value = rV[b].texture; rd.setRenderTarget(rC); cC.render(rd); uR.tPos.value = rP[b].texture; uR.tVit.value = rV[b].texture; uR.tCoul.value = rC.texture;
    image((nom === "verifie" ? .18 : .20) + voix * .06 + .11 * Math.exp(-coup * 6) + .25 * Math.exp(-U.uEclat.value * 3));
  };
  const monde = (x, y, z = .4) => { ray.set(x, y, .5).unproject(cam).sub(cam.position).normalize(); const k = (z - cam.position.z) / ray.z; return ray.clone().multiplyScalar(k).add(cam.position); };
  // Au premier affichage, la carte compile ces programmes, et le premier dessin attendait le résultat : toute la page restait figée, 25 s mesurées sur
  // une Radeon RX 6800 (2027-01-01). Compilés à part, ils laissent la page libre ; la figure arrive quand ils sont prêts. La cible compte dans le programme.
  const prets = [[cV, rV[0]], [cP, rP[0]], [cC, rC], [descend, pyr[0]], [remonte, pyr[0]], [finale, null]].filter(([, cible]) => cible !== undefined)
    .map(([q, cible]) => (rd.setRenderTarget(cible), rd.compileAsync(q._mesh, cam)));
  rd.setRenderTarget(scene); prets.push(rd.compileAsync(braises, cam, sc), rd.compileAsync(masque, cam, sc)); rd.setRenderTarget(null);
  await Promise.all(prets);
  return { pas, poser, etat: () => nom, accent(a) { teinte.set(a); },
    taille(w, h, px = Math.min(devicePixelRatio, 2)) { rd.setPixelRatio(px); rd.setSize(w, h, false); const W = Math.round(w * px), H = Math.round(h * px); scene.setSize(W, H); pyr.forEach((p, i) => p.setSize(Math.max(2, W >> i + 1), Math.max(2, H >> i + 1))); cam.aspect = w / h; cadr.z = Math.max(12.9, 12.9 * Math.min(2.2, .80 / (w / h))); U.uMine.value = Math.max(1, Math.sqrt(65536 / N) * .92); cam.updateProjectionMatrix(); },
    regard(x, y) { reg.cx = x; reg.cy = y; }, main(x, y) { const p = monde(x, y); if (vent.z < 5) ventV.add(p.clone().sub(vent).clampLength(0, .5).multiplyScalar(2.2)).clampLength(0, 1.6); vent.copy(p); }, partie() { vent.set(0, 0, 9); reg.cx = reg.cy = 0; },
    /** Niveau réel de la voix, de 0 à 1 ; null : syllabes simulées. */
    son(x) { sonReel = x; },
    /** Une frappe au clavier : des braises partent du champ de saisie. x,y en repère écran (-1..1). */
    frappe(x, y, n = 1) { U.uJet.value.copy(monde(x, y, .5)); jets = Math.min(12, jets + n); }, texte(x, y) { U.uTexte.value.copy(monde(x, y, .6)); },
    lire() { const b = new Float32Array(N * 4); rd.readRenderTargetPixels(rP[tour], 0, 0, cote, cote, b); return { b, a: F[forme].ra ?? fab[forme]().ra, frappe: U.uFrappe.value, coup }; },
    /** Prépare en temps mort ce qui servira plus tard : aucune attente au premier passage. */
    avance() { for (let i = 1; i < 5; i++) if (!F[i]) { forme_(i); return true; } if (!env) { bronze(); return true; } return false; },
    detruire() {
      // Son écouteur « dispose » retenait chaque rendu quitté, donc tout l'écran autour (1 194 éléments par visite du
      // Dialogue). La rendre le lâche ; un autre rendu vivant la renvoie seul à la carte à l'image suivante.
      (table ?? tableDe(masque) ?? tableDe(statue))?.dispose();
      // Même piège avec le rectangle plein écran, partagé par toutes les passes.
      for (const q of [cV, cP, cC, descend, remonte, finale]) { q.material.dispose(); q.dispose(); }
      for (const o of [...rP, ...rV, rC, scene, ...pyr, env].filter(Boolean)) o.dispose(); for (const p of paires) { p.a.dispose(); p.b.dispose(); } prof.dispose(); geo.dispose(); ig.dispose(); rd.dispose(); rd.forceContextLoss(); }, info: () => rd.getContext().getParameter(rd.getContext().getExtension("WEBGL_debug_renderer_info")?.UNMASKED_RENDERER_WEBGL ?? 0x1F01) };
}

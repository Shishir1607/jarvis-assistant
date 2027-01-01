// hologram.js:
//
// A white-hot core, some thousand frayed amber filaments and broken outer rings that move with
// his voice, in the spirit of the film hologram. 14,000 points of light in the core can fly out
// and form whatever is being talked about: a time, a chip, a globe (see topics.js).
// No library. How often it is drawn is decided in power.js, not here.
import { animate, pixelRatio } from "./power.js";

const N = 14000, TAU = Math.PI * 2, R = Math.random;
// What he is doing has a colour, the same as on the light strip: amber when quiet,
// blue listening, a darker ember thinking, bright gold speaking. Everything is drawn in amber and turned by one of
// these: what red, green and blue each become.
const HUES = {
  idle: [1, 0, 0, 0, 1, 0, 0, 0, 1],
  listening: [0, 0, 1, 0, .75, 0, .55, 0, 0],
  thinking: [.8, 0, 0, 0, .42, 0, 0, 0, .25],
  speaking: [1, .18, .05, 0, 1.1, 0, 0, 0, 1.1],
};
const calm = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/* ---------- what the light can become: every shape is N points ---------- */
const make=f=>{const a=new Float32Array(N*3);for(let i=0;i<N;i++){const p=f(i,i/N);a[i*3]=p[0];a[i*3+1]=p[1];a[i*3+2]=p[2]||0}return a};
const fib=(i,n,r)=>{const y=1-2*(i+.5)/n,q=Math.sqrt(1-y*y),t=i*2.39996;return[Math.cos(t)*q*r,y*r,Math.sin(t)*q*r]};
const seg=(l,j=.006)=>{let T=0;const c=l.map(s=>T+=Math.hypot(s[3]-s[0],s[4]-s[1],s[5]-s[2]));return()=>{const x=R()*T,k=c.findIndex(v=>v>=x),s=l[k],t=R();return[0,1,2].map(d=>s[d]+(s[d+3]-s[d])*t+(R()-.5)*j)}};
const rect=(x,y,w,h,z)=>[[x,y,z,x+w,y,z],[x+w,y,z,x+w,y+h,z],[x+w,y+h,z,x,y+h,z],[x,y+h,z,x,y,z]];
function text(s){const c=document.createElement('canvas');c.width=900;c.height=360;const g=c.getContext('2d');let f=300;do{g.font=`600 ${f}px Bahnschrift,"Segoe UI",sans-serif`;f-=10}while(g.measureText(s).width>860);g.textAlign='center';g.textBaseline='middle';g.fillText(s,450,190);const d=g.getImageData(0,0,900,360).data,p=[];for(let y=0;y<360;y+=2)for(let x=0;x<900;x+=2)if(d[(y*900+x)*4+3]>128)p.push([x,y]);return make(i=>{const q=p[R()*p.length|0];return[(q[0]-450)/390+R()*.006,(180-q[1])/390+R()*.006,(R()-.5)*.13]})}
const SH={
 home:make(i=>{const q=i/N,r=q<.45?.2*Math.pow(R(),.55):q<.8?.2+.42*R()*R():.55+.3*R();return fib(R()*4999|0,4999,r)}),
 chip:make((()=>{const l=[];for(const z of[-.07,.07])for(let k=0;k<3;k++)l.push(...rect(-.72,-.72,1.44,1.44,z));for(let k=0;k<12;k++){const p=-.6+k*.109;for(const s of[-1,1]){l.push([s*.72,p,0,s*.93,p,0],[s*.93,p,0,s*.97,p,-.14],[p,s*.72,0,p,s*.93,0],[p,s*.93,0,p,s*.97,-.14])}const t=(k%2?.33:.27);l.push([p*.5,-t,.1,p,-.7,.07],[p*.5,t,.1,p,.7,.07],[-t,p*.5,.1,-.7,p,.07],[t,p*.5,.1,.7,p,.07])}for(let k=0;k<4;k++)l.push(...rect(-.3,-.3,.6,.6,.12));for(let k=0;k<9;k++)l.push([-.3,-.27+k*.066,.12,.3,-.27+k*.066,.12]);const s=seg(l);return()=>s()})()),
 globe:make((()=>{const L=[[78,22],[77,13],[88,23],[73,19],[0,51],[2,48],[-74,41],[-122,37],[139,35],[116,40],[31,30],[151,-34],[-46,-23],[18,-34],[37,-1]];return i=>{let la,lo,r=1;if(i<N*.34){la=(Math.round(R()*12)*15-90)*Math.PI/180;lo=R()*TAU}else if(i<N*.7){lo=Math.round(R()*24)/24*TAU;la=(R()-.5)*Math.PI}else{const c=L[R()*L.length|0],s=R();la=c[1]*Math.PI/180+(R()-.5)*.05*(1-s);lo=c[0]*Math.PI/180+(R()-.5)*.05*(1-s);r=1+s*.3}return[Math.cos(la)*Math.sin(lo-1.3)*r,Math.sin(la)*r,Math.cos(la)*Math.cos(lo-1.3)*r]}})()),
 slides:make((()=>{const l=[];[[-.62,.2,-.55],[-.3,0,-.1],[.02,-.2,.35]].forEach(([x,y,z],n)=>{for(let k=0;k<3;k++)l.push(...rect(x-.55,y-.36,1.2,.72,z));l.push([x-.45,y+.22,z,x+.2,y+.22,z],[x-.45,y+.215,z,x+.2,y+.215,z]);if(n==2){[.12,.24,.18,.36].forEach((h,k)=>{for(let u=0;u<6;u++)l.push([x+.08+k*.13+u*.012,y-.26,z,x+.08+k*.13+u*.012,y-.26+h,z])});for(let k=0;k<4;k++)l.push([x-.45,y+.08-k*.1,z,x-.05-k%2*.1,y+.08-k*.1,z])}else for(let k=0;k<4;k++)l.push([x-.45,y+.05-k*.09,z,x+.45-k%2*.2,y+.05-k*.09,z])});const s=seg(l);return()=>s()})()),
 smile:make(i=>{const q=i/N;if(q<.55)return fib(i,N*.55,1).map((v,k)=>k==2?v*.35:v);if(q<.7){const s=R()<.5?-1:1,a=R()*TAU,r=.1*Math.sqrt(R());return[s*.34+Math.cos(a)*r,.24+Math.sin(a)*r*1.5+(s>0?.05:0),.42]}const a=Math.PI*(1.12+R()*.78),r=.56+R()*.06;return[Math.cos(a)*r,Math.sin(a)*r+.08,.42]})};
const WORDS = {};
const shape = (n) => SH[n] || WORDS[n] || (WORDS[n] = text(n));

/* ---------- the filaments, broken rings and drifting data ---------- */
const Q=[],V=[],SQ=[],SV=[];const g2=()=>(R()+R()+R()-1.5)/1.5;
for(let o=0;o<54;o++){const tx=R()*Math.PI,tz=R()*Math.PI,sp=(R()-.5)*.9;for(let k=0;k<24;k++){const r=.62+g2()*.19,a=R()*TAU,len=.12+Math.pow(R(),2)*1.5,n=12,sd=R();let y=g2()*.05,pr=r,j=(R()-.5)*.05;for(let i=0;i<n;i++){const r2=pr+(R()-.5)*.014,y2=y+(R()-.5)*.01;Q.push(pr,a+len*i/n,y,sd,r2,a+len*(i+1)/n,y2,sd);V.push(tx+j,tz,sp,0,tx+j,tz,sp,0);pr=r2;y=y2}}}
[[.12,.1,.5],[1.35,.25,-.4],[.75,1.1,.33],[2.2,.5,-.55],[1.7,1.4,.45],[.4,2.3,-.3],[1.1,2.7,.6]].forEach(([tx,tz,sp],o)=>{const r=.86+o*.03;let gap=0;for(let k=0;k<420;k++){const a=k/420*TAU;if(gap>0){gap--;continue}if(R()<.022)gap=8+R()*34|0;const h=R()<.12?.075:.014+R()*.034,sd=R();Q.push(r,a,0,sd,r+h,a,0,sd);V.push(tx,tz,sp,1,tx,tz,sp,1)}
 [-.018,0,.085,.1].forEach(e=>{for(let c=0;c<5;c++){const a=R()*TAU,len=.35+R()*1.1,sd=R(),n=22;for(let i=0;i<n;i++){Q.push(r+e,a+len*i/n,0,sd,r+e,a+len*(i+1)/n,0,sd);V.push(tx,tz,sp,1,tx,tz,sp,1)}}})});
for(let k=0;k<330;k++){const tx=R()*Math.PI,tz=R()*Math.PI;let a=R()*TAU,r=.1+R()*.08;const sd=R(),n=9,e=(.35+R()*.45-r)/n;for(let i=0;i<n;i++){const a2=a+(R()-.45)*.16,r2=r+e;Q.push(r,a,0,sd,r2,a2,0,sd);V.push(tx,tz,.2,2,tx,tz,.2,2);a=a2;r=r2}}
for(let k=0;k<900;k++){SQ.push(.7+R()*.55,R()*TAU,g2()*.12,R());SV.push(R()*Math.PI,R()*Math.PI,(R()-.5)*.8,3)}

/* ---------- shaders ---------- */
const CAM=`uniform mat3 hue;uniform vec2 rot;uniform float asp,t;vec3 turn(vec3 p){float c=cos(rot.x),q=sin(rot.x);p=vec3(p.x*c+p.z*q,p.y,p.z*c-p.x*q);c=cos(rot.y);q=sin(rot.y);return vec3(p.x,p.y*c-p.z*q,p.y*q+p.z*c);}
vec4 cam(vec3 p,vec2 o,float s){float z=3.6-p.z;return vec4(p.xy*s*2.6/z/vec2(asp,1.)+o,0.,1.);}`;
const VB=CAM+`attribute vec4 q,w;uniform float ph,v,open,boot,sq,sc,px,think;uniform vec2 off;varying vec4 col;
void main(){float k=w.w,b=clamp(boot*1.6-q.w*.6,0.,1.);b=1.-pow(1.-b,3.);float an=q.y+w.z*ph,r=q.x;
 if(k<.5)r*=1.+.10*v*sin(q.y*6.+t*5.+q.w*6.)+open*.5+think*.05*sin(t*5.+q.w*30.);else if(k<1.5)r*=1.+open*.16+v*.11*abs(sin(q.y*13.+t*7.)*sin(q.y*5.-t*4.))-.07*sq;else if(k>2.5)r*=1.+open*.12+.12*v*sin(t*3.+q.w*20.);else r*=1.+.25*v;
 r*=1.-.13*sq*(k<.5?1.:0.)+(1.-b)*2.6;vec3 p=vec3(cos(an)*r,q.z,sin(an)*r);
 float a=w.x+.16*sin(t*.35+q.w*2.),c=cos(a),s=sin(a);p=vec3(p.x,p.y*c-p.z*s,p.y*s+p.z*c);c=cos(w.y);s=sin(w.y);p=vec3(p.x*c-p.y*s,p.x*s+p.y*c,p.z);
 p=turn(p);gl_Position=cam(p,off,sc);float l=clamp((p.z+1.1)/2.,.08,1.);
 float f=.55+.45*sin(t*(1.+q.w*7.)+q.w*60.);float al=(k<.5?.36*(1.-open*.8):k<1.5?.78:k<2.5?.4*(1.-open):.9)*(.35+.65*f)*(.3+.9*l)*b*(1.+v*.45+think*.3)*clamp(sc*.62,.3,.62);
 col=vec4(mix(vec3(1.,.24,.02),vec3(1.,.62,.17),l*.55+q.w*.45),al);if(k>1.5&&k<2.5)col.rgb=vec3(1.,.72,.3);col.rgb=hue*col.rgb;gl_PointSize=px*(1.5+q.w*3.)*sc*(.6+l);}`;
const FB_=`precision mediump float;varying vec4 col;void main(){gl_FragColor=vec4(col.rgb*col.a,1.);}`;
const VP=CAM+`attribute vec3 a,b;attribute float s;uniform float m,v,px,toObj,sA,sB,boot,fl;uniform vec2 oA,oB;uniform vec3 obj;varying vec4 col;
void main(){float k=clamp(m*1.8-s*.8,0.,1.);k=k*k*(3.-2.*k);vec3 p=mix(a,b,k);float e=sin(k*3.14159),o=toObj>.5?k:1.-k;p+=e*.3*vec3(sin(s*40.+t*1.3),cos(s*57.+t),sin(s*23.-t));
 p*=1.+(1.-o)*v*.3*(.6+.4*sin(t*9.+s*20.));p+=.005*vec3(sin(t+s*90.),cos(t+s*70.),0.);p*=1.+(1.-boot)*(2.+s*3.);
 p=turn(p);gl_Position=cam(p,mix(oA,oB,k),mix(sA,sB,k));float l=clamp((p.z+1.2)/2.1,.15,1.);vec3 hot=mix(vec3(1.,.5,.12),vec3(1.,.93,.7),1.-clamp(length(p)*1.7,0.,1.));
 float w=step(.97,s);col=vec4(mix(hot,obj,o),mix((.07+.10*l)*(1.+v*.8),.42+.55*l+w*.6,o));col.rgb=hue*col.rgb;gl_PointSize=px*mix(2.1+s,2.+1.3*l+w*3.,o)*mix(sA,sB,k)*1.25;}`;
const FP=`precision mediump float;varying vec4 col;void main(){float d=length(gl_PointCoord-.5)*2.;gl_FragColor=vec4(col.rgb*col.a*exp(-d*d*2.6)*(1.-smoothstep(.8,1.,d)),1.);}`;
// The air around him: slow dust across the whole window, nearer motes bigger and faster, warm
// near him and cooler toward the corners. Placed by the graphics chip from the time alone.
const VD=`attribute vec4 a;uniform mat3 hue;uniform float t,asp,px,v,bt;uniform vec2 off,mouse;varying vec4 col;
void main(){float z=.25+a.z*a.z;vec2 p=vec2(a.x+t*.010*z*(a.w-.35)+.02*sin(t*.23+a.w*40.),a.y+t*.012*z+.02*sin(t*.31+a.z*50.));
 p=fract(p)*2.2-1.1;p+=mouse*.03*z;vec2 q=(p-off)*vec2(asp,1.);float d=length(q);p+=normalize(q+1e-4)*vec2(1./asp,1.)*v*.05*exp(-d*1.6);
 float w=.55+.45*sin(t*(.5+a.w*1.3)+a.z*60.);float edge=smoothstep(1.1,.95,max(abs(p.x),abs(p.y)));
 col=vec4(mix(hue*vec3(1.,.62,.24),vec3(.42,.62,1.),smoothstep(.7,1.9,d)*.8),w*(.16+.5*z)*edge*bt);gl_Position=vec4(p,0.,1.);gl_PointSize=px*(2.2+6.5*z);}`;
const DUST=260;
const VQ=`attribute vec2 a;varying vec2 u;void main(){u=a*.5+.5;gl_Position=vec4(a,0.,1.);}`;
const FBL=`precision mediump float;varying vec2 u;uniform sampler2D tx;uniform vec2 d;void main(){vec3 c=texture2D(tx,u).rgb*.2;for(int i=1;i<6;i++){float f=float(i),w=.17*exp(-f*f*.075);c+=(texture2D(tx,u+d*f).rgb+texture2D(tx,u-d*f).rgb)*w;}gl_FragColor=vec4(c*.86,1.);}`;
const FC=`precision mediump float;varying vec2 u;uniform sampler2D tx,t2;uniform vec2 off;uniform float asp,v,open,bt;uniform mat3 hue;
void main(){vec2 p=(u*2.-1.-off)*vec2(asp,1.);float d=length(p);vec3 g=vec3(.035,.018,.008);
 g+=hue*(vec3(.30,.115,.02)*exp(-d*d*1.5)*(.55+.6*v)*bt+vec3(1.,.55,.16)*exp(-d*d*26.)*(.42+.5*v)*(1.-open*.85)*bt);
 // a little blue in the far corners
 vec2 k=abs(u*2.-1.);g+=vec3(.012,.062,.165)*smoothstep(.75,1.95,k.x*k.x+k.y*k.y);vec3 b=texture2D(tx,u).rgb*.6+texture2D(t2,u).rgb*.75;g+=b;g=1.-exp(-g*1.25);float n=fract(sin(dot(u,vec2(12.9,78.2)))*43758.5);gl_FragColor=vec4(g+(n-.5)*.012,1.);}`;

/**
 * Start drawing on a canvas. `read()` is asked on every frame and returns
 *   { state, level, shape, x, y, size }   x, y: centre in -1..1; size: radius; plain: true keeps him amber
 * Returns { stop, hit(x, y) }, or null when WebGL is not available.
 */
export function createHologram(cv, read) {
  const gl = cv.getContext("webgl", { alpha: false, antialias: true });
  if (!gl) return null;
function prog(vs,fs){const P=gl.createProgram();[[gl.VERTEX_SHADER,vs],[gl.FRAGMENT_SHADER,'precision mediump float;'+fs]].forEach(([t,s])=>{const o=gl.createShader(t);gl.shaderSource(o,t===gl.VERTEX_SHADER?'precision highp float;'+s:s);gl.compileShader(o);if(!gl.getShaderParameter(o,gl.COMPILE_STATUS))console.error(gl.getShaderInfoLog(o));gl.attachShader(P,o)});gl.linkProgram(P);const u={};return{P,u:n=>u[n]===undefined?u[n]=gl.getUniformLocation(P,n):u[n],a:n=>gl.getAttribLocation(P,n)}}
  
  const set = (o, d) => { gl.bindBuffer(gl.ARRAY_BUFFER, o); gl.bufferData(gl.ARRAY_BUFFER, d, gl.DYNAMIC_DRAW); };
  const buf = (d) => { const o = gl.createBuffer(); set(o, d); return o; };
  const bind = (P, l) => {
    gl.useProgram(P.P);
    for (let i = 0; i < 6; i++) gl.disableVertexAttribArray(i);
    l.forEach(([n, o, k]) => {
      const a = P.a(n); if (a < 0) return;
      gl.enableVertexAttribArray(a); gl.bindBuffer(gl.ARRAY_BUFFER, o); gl.vertexAttribPointer(a, k, gl.FLOAT, false, 0, 0);
    });
  };
  const uni = (P, o) => { for (const n in o) { const v = o[n], l = P.u(n); if (v.length === 2) gl.uniform2fv(l, v); else if (v.length === 3) gl.uniform3fv(l, v); else if (v.length === 9) gl.uniformMatrix3fv(l, false, v); else gl.uniform1f(l, v); } };
  const PB = prog(VB, FB_), PP = prog(VP, FP), PL = prog(VQ, FBL), PC = prog(VQ, FC), PD = prog(VD, FP);
  const bd = buf(new Float32Array(DUST * 4).map(R));
  const seeds = new Float32Array(N).map(R);
  let from = SH.home, to = SH.home, name = "home", mix = 1;
  const bq = buf(new Float32Array(Q)), bv = buf(new Float32Array(V)), bs = buf(new Float32Array(SQ)), bw = buf(new Float32Array(SV));
  const quad = buf(new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1])), BA = buf(from), BB = buf(to), BS = buf(seeds);
  gl.enable(gl.BLEND);

  let tex = [], last = 0, clock = 0, voice = 0, think = 0, sq = 0, open = 0, boot = 0, ph = 0, off = null, sc = 1, moving = true, hue = HUES.idle;
  let rot = [0, 0], orot = [0, 0], drag = [0, 0], mouse = [0, 0], down = null, touched = 0;

  const target = (w, h) => {
    const t = gl.createTexture(), f = gl.createFramebuffer();
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER].forEach((k) => gl.texParameteri(gl.TEXTURE_2D, k, gl.LINEAR));
    [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T].forEach((k) => gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE));
    gl.bindFramebuffer(gl.FRAMEBUFFER, f);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
    return { t, f, w, h };
  };

  // Start flying to another shape from wherever each point is now, so it never jumps.
  const morph = (n) => {
    const cur = new Float32Array(N * 3);
    for (let i = 0; i < N; i++) {
      let k = Math.min(1, Math.max(0, mix * 1.8 - seeds[i] * 0.8)); k = k * k * (3 - 2 * k);
      for (let d = 0; d < 3; d++) cur[i * 3 + d] = from[i * 3 + d] + (to[i * 3 + d] - from[i * 3 + d]) * k;
    }
    from = cur; to = shape(n); set(BA, from); set(BB, to); mix = 0; name = n;
  };

  const scene = (d, h, gain, now) => {
    const big = name !== "home", c = { t: now, hue, asp: cv.width / cv.height, rot, boot, v: voice };
    const os = sc * (WORDS[name] ? 0.9 : name === "smile" ? 0.64 : 0.8);
    const b = { ...c, ph, open, sq, sc, think, off, px: d * h / 800 * gain };
    gl.blendFunc(gl.ONE, gl.ONE);
    bind(PB, [["q", bq, 4], ["w", bv, 4]]); uni(PB, b); gl.drawArrays(gl.LINES, 0, Q.length / 4);
    bind(PB, [["q", bs, 4], ["w", bw, 4]]); uni(PB, b); gl.drawArrays(gl.POINTS, 0, SQ.length / 4);
    bind(PP, [["a", BA, 3], ["b", BB, 3], ["s", BS, 1]]);
    uni(PP, { ...c, rot: orot, m: mix, toObj: big ? 1 : 0, oA: off, oB: off, sA: big ? sc : os, sB: big ? os : sc, px: d * h / 800 * gain, obj: [1, 0.86, 0.56] });
    gl.drawArrays(gl.POINTS, 0, N);
  };

  const draw = (ms, pace) => {
    const g = read(), dt = Math.min(0.05, (ms - last) / 1000 || 0); last = ms; clock += dt * pace;
    const t = calm ? 0 : clock, r = cv.getBoundingClientRect(), d = Math.min(window.devicePixelRatio || 1, pixelRatio());
    if (r.width < 2 || r.height < 2) return;
    const W = Math.round(r.width * d), H = Math.round(r.height * d);
    if (cv.width !== W || cv.height !== H || !tex.length) {
      cv.width = W; cv.height = H;
      tex.forEach((x) => { gl.deleteTexture(x.t); gl.deleteFramebuffer(x.f); });
      const w = Math.max(2, W >> 2), h = Math.max(2, H >> 2), w2 = Math.max(1, w >> 1), h2 = Math.max(1, h >> 1);
      tex = [target(w, h), target(w, h), target(w2, h2), target(w2, h2)];
    }
    const want = g.shape || "home";
    if (want !== name) morph(want);
    const e = (a, b, k) => a + (b - a) * Math.min(1, dt * k), st = g.state;
    mix = Math.min(1, mix + dt / (calm ? 0.01 : 1.35)); boot = Math.min(1, boot + dt / (calm ? 0.01 : 1.8));
    const heard = Math.min(1, g.level || 0);
    voice = e(voice, st === "speaking" ? Math.max(0.18, heard) : st === "listening" ? 0.15 + heard * 0.75 : st === "offline" ? 0 : 0.05, 9);
    const tone = (!g.plain && HUES[st]) || HUES.idle;
    hue = hue.map((h, i) => e(h, tone[i], 5));
    think = e(think, st === "thinking" ? 1 : 0, 4); sq = e(sq, st === "listening" ? 1 : 0, 4);
    open = e(open, name === "home" ? 0 : 1, 2.6);
    ph += dt * pace * (calm ? 0 : st === "offline" ? 0.12 : 0.55 + think * 4.2 + voice * 0.7);
    if (!down) { drag[1] = e(drag[1], 0, 0.8); drag[0] = e(drag[0], Math.round(drag[0] / TAU) * TAU, 0.5); }
    rot = [t * 0.16 + drag[0] + mouse[0] * 0.22, 0.18 + drag[1] - mouse[1] * 0.16];
    const tilt = name === "chip" ? -0.85 : name === "slides" ? 0.12 : 0.04;
    orot = [(name === "globe" ? t * 0.25 : 0.3 * Math.sin(t * 0.5) + (name === "slides" ? -0.45 : 0)) + drag[0] + mouse[0] * 0.25,
      e(orot[1], tilt + drag[1] - mouse[1] * 0.16, 5)];
    if (!off) { off = [g.x, g.y]; sc = g.size; }
    off = [e(off[0], g.x, 4), e(off[1], g.y, 4)]; sc = e(sc, g.size, 4);
    moving = Math.abs(off[0] - g.x) + Math.abs(off[1] - g.y) + Math.abs(sc - g.size) > 0.004;

    gl.bindFramebuffer(gl.FRAMEBUFFER, tex[0].f); gl.viewport(0, 0, tex[0].w, tex[0].h);
    gl.clearColor(0, 0, 0, 1); gl.clear(gl.COLOR_BUFFER_BIT); scene(d, r.height, 0.55, t);
    gl.blendFunc(gl.ONE, gl.ZERO); gl.activeTexture(gl.TEXTURE0); bind(PL, [["a", quad, 2]]);
    const blur = (s, o, x, y) => {
      gl.bindFramebuffer(gl.FRAMEBUFFER, o.f); gl.viewport(0, 0, o.w, o.h); gl.bindTexture(gl.TEXTURE_2D, s.t);
      uni(PL, { d: [x / s.w, y / s.h] }); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    };
    blur(tex[0], tex[1], 1, 0); blur(tex[1], tex[0], 0, 1); blur(tex[0], tex[2], 2.6, 0);
    blur(tex[2], tex[3], 0, 1.6); blur(tex[3], tex[2], 2.4, 0); blur(tex[2], tex[3], 0, 2.4);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, W, H); bind(PC, [["a", quad, 2]]);
    gl.bindTexture(gl.TEXTURE_2D, tex[0].t); gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, tex[3].t); gl.activeTexture(gl.TEXTURE0);
    gl.uniform1i(PC.u("tx"), 0); gl.uniform1i(PC.u("t2"), 1);
    uni(PC, { hue, off, asp: W / H, v: voice, open, bt: boot * (st === "offline" ? 0.35 : 1) });
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    if (r.width > 300) {                                  // not in the small Jarvis: there is no room around him
      gl.blendFunc(gl.ONE, gl.ONE); bind(PD, [["a", bd, 4]]);
      uni(PD, { hue, t, asp: W / H, px: d * r.height / 800, v: voice, off, mouse, bt: boot * (st === "offline" ? 0.4 : 1) });
      gl.drawArrays(gl.POINTS, 0, r.width < 600 ? DUST >> 1 : DUST);
    }
    scene(d, r.height, 1, t);
  };

  const busy = () => {
    const g = read();
    return ["listening", "thinking", "speaking"].includes(g.state) || (g.shape || "home") !== name || name !== "home"
      || mix < 1 || boot < 1 || moving || !!down || performance.now() - touched < 1200;
  };
  const stopLoop = animate(draw, busy);

  const at = (e) => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2, r]; };
  const hit = (e) => { const [x, y, r] = at(e); return !!off && Math.hypot((x - off[0]) * r.width / r.height, y - off[1]) < sc * 0.95; };
  const onMove = (e) => {
    const [x, y] = at(e); mouse = [x, y]; touched = performance.now();
    if (!down) { cv.style.cursor = hit(e) ? "pointer" : ""; return; }
    drag[0] += (e.clientX - down[0]) * 0.008;
    drag[1] = Math.max(-1.2, Math.min(1.2, drag[1] + (e.clientY - down[1]) * 0.006));
    down = [e.clientX, e.clientY, down[2] + Math.abs(e.movementX) + Math.abs(e.movementY)];
  };
  const onDown = (e) => { if (hit(e)) { down = [e.clientX, e.clientY, 0]; cv.setPointerCapture?.(e.pointerId); } };
  const onUp = () => { const tapped = down && down[2] < 6; down = null; if (tapped) read().onTap?.(); };
  cv.addEventListener("pointermove", onMove); cv.addEventListener("pointerdown", onDown); cv.addEventListener("pointerup", onUp);
  return {
    stop() {
      stopLoop();
      cv.removeEventListener("pointermove", onMove); cv.removeEventListener("pointerdown", onDown); cv.removeEventListener("pointerup", onUp);
    },
  };
}

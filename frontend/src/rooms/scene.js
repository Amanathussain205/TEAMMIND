// The opening scene: three glass rooms at night (three.js). Ported from the approved "Sealed rooms" prototype.
// It shows before login, so it holds no real document titles: the papers carry neutral names.
import * as THREE from 'three';
import { Reflector } from 'three/addons/objects/Reflector.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { FXAAPass } from 'three/addons/postprocessing/FXAAPass.js';


const TEAMS = [{ id: 'dev', name: 'Development', color: '#7fa8ff' }, { id: 'sales', name: 'Sales', color: '#ffb066' }, { id: 'social', name: 'Social Media', color: '#ff8fbe' }];
const DOCS = ['Team handbook', 'Meeting notes', 'Monthly report', 'Working rules', 'Planning record', 'Templates', 'Weekly update', 'Project plan', 'Checklist', 'Guidelines', 'Review notes'].map(name => [name, 'Team document', '2027']);

/** Draws the scene until destroy(). Calls onEnter(teamId) when a room is chosen. Throws if WebGL is missing. */
export function mountRooms({ canvas, tags, onEnter }) {
const calm = matchMedia('(prefers-reduced-motion: reduce)');
const W = 4, H = 4.4, D = 4, GAP = .5, FOV = 35, TAN = Math.tan(FOV * Math.PI / 360);
const damp = (a, b, k, dt) => b + (a - b) * Math.exp(-k * dt);
const clamp = THREE.MathUtils.clamp;
let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;

const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' }); // throws without WebGL
renderer.toneMapping = THREE.ACESFilmicToneMapping;
const scene = new THREE.Scene();
scene.background = new THREE.Color('#0b0c10');
scene.fog = new THREE.Fog('#0b0c10', 18, 46);
const camera = new THREE.PerspectiveCamera(FOV, 1, .1, 90);
scene.add(new THREE.AmbientLight('#8d94a8', 1.1)); { const l = new THREE.DirectionalLight('#aeb8d6', 1.6); l.position.set(-4, 9, 12); scene.add(l); }

/* ---------- shaders ---------- */
const NOISE = `float h3(vec3 p){p=fract(p*.3183+.1);p*=17.;return fract(p.x*p.y*p.z*(p.x+p.y+p.z));}
float n3(vec3 x){vec3 i=floor(x),f=fract(x);f=f*f*(3.-2.*f);return mix(mix(mix(h3(i),h3(i+vec3(1,0,0)),f.x),mix(h3(i+vec3(0,1,0)),h3(i+vec3(1,1,0)),f.x),f.y),mix(mix(h3(i+vec3(0,0,1)),h3(i+vec3(1,0,1)),f.x),mix(h3(i+vec3(0,1,1)),h3(i+vec3(1,1,1)),f.x),f.y),f.z);}`;
const VERT = `varying vec3 vP,vW,vN;varying vec2 vU;void main(){vP=position;vU=uv;vN=normal;vec4 w=modelMatrix*vec4(position,1.);vW=w.xyz;gl_Position=projectionMatrix*viewMatrix*w;}`;
const glassMat = color => new THREE.ShaderMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, vertexShader: VERT,
  uniforms: { uC: { value: color }, uHC: { value: new THREE.Color() }, uFrost: { value: 0 }, uOpen: { value: 0 }, uT: { value: 0 }, uHit: { value: new THREE.Vector3() }, uHT: { value: 99 }, uOn: { value: 0 }, uHold: { value: 0 } },
  fragmentShader: NOISE + `varying vec3 vP,vW,vN;varying vec2 vU;uniform vec3 uC,uHC,uHit;uniform float uHold,uFrost,uOpen,uT,uHT,uOn;
  void main(){vec3 V=normalize(cameraPosition-vW);float f=pow(1.-abs(dot(V,vN)),3.);
  vec2 e=min(vU,1.-vU);float edge=1.-smoothstep(0.,.012,min(e.x,e.y));
  float d=vU.x*.8+vU.y*.5;float streak=smoothstep(.42,.5,d)*smoothstep(.62,.54,d)+.6*smoothstep(.68,.71,d)*smoothstep(.77,.74,d);
  vec3 col=uC*(.25+.9*f)+vec3(.55,.6,.7)*streak*.35+uC*edge*.8;float a=.03+.42*f+streak*.045+edge*.4;
  if(uFrost>.002){float bl=n3(vP*1.1+vec3(0.,uT*.06,uT*.04)),gr=n3(vP*130.);
  vec3 fr=mix(vec3(.028,.032,.042),uC*.42,smoothstep(.35,.95,bl)*.42*uOn+.03)+gr*.009+uC*edge*.25;
  col=mix(col,fr,uFrost);a=mix(a,.94,uFrost);}
  a*=1.-uOpen*step(.5,vN.z);
  float q=distance(vW,uHit),ring=exp(-pow((q-uHT*2.6)*4.,2.))*exp(-uHT*1.3)+.55*exp(-pow((q-uHT*1.5)*5.,2.))*exp(-uHT*1.5),core=exp(-q*q*1.1)*exp(-uHT*2.2)+exp(-q*q*.9)*.6*uHold;
  col+=uHC*(ring*1.5+core*2.4);a=max(a,clamp(ring+core,0.,1.));
  gl_FragColor=vec4(col,a);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
  }` });
// Lit surfaces inside a room plus the band of the search light.
const airMat = color => new THREE.ShaderMaterial({ transparent: true, depthWrite: false, side: THREE.BackSide, blending: THREE.AdditiveBlending, vertexShader: VERT,
  uniforms: { uC: { value: color }, uOn: { value: 0 }, uS: { value: 0 }, uScan: { value: 0 }, uAx: { value: new THREE.Vector3(1, 0, 0) } },
  fragmentShader: `varying vec3 vP,vW,vN;varying vec2 vU;uniform vec3 uC,uAx;uniform float uOn,uS,uScan;
  void main(){float y=vP.y/${H.toFixed(1)}+.5;float r=length(vP.xz)/2.8;
  float lamp=vN.y<-.5?exp(-r*r*3.)*.42:(vN.y>.5?.04:pow(y,2.2)*.3+.03);
  float s=dot(vP,uAx)-uS;float band=exp(-s*s*60.)+.28*exp(-abs(s)*2.2);
  gl_FragColor=vec4(uC*(lamp*uOn*.62+band*uScan*.85),1.);}` });
const beamMat = color => new THREE.ShaderMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, blending: THREE.AdditiveBlending, vertexShader: VERT,
  uniforms: { uC: { value: color }, uScan: { value: 0 }, uT: { value: 0 } },
  fragmentShader: NOISE + `varying vec3 vP,vW,vN;varying vec2 vU;uniform vec3 uC;uniform float uScan,uT;void main(){vec2 e=min(vU,1.-vU);float m=smoothstep(0.,.12,min(e.x,e.y));float l=1.-smoothstep(0.,.02,min(e.x,e.y));gl_FragColor=vec4(uC*uScan*(m*(.12+.22*n3(vW*2.+uT))+l*.7),1.);}` });

/* ---------- paper ---------- */
const INK = '#23252b';
function wrap(g, text, x, y, max, lh, draw) { let line = '', n = 0; for (const w of text.split(' ')) { const t = line ? line + ' ' + w : w; if (g.measureText(t).width > max && line) { draw(line, x, y + n++ * lh); line = w; } else line = t; } draw(line, x, y + n++ * lh); return y + n * lh; }
function paint(cv, doc, i) {
  const g = cv.getContext('2d'), w = cv.width, h = cv.height, u = w / 100, x = 9 * u, m = 82 * u, F = '"Host Grotesk Variable",sans-serif';
  g.fillStyle = '#f1eee6'; g.fillRect(0, 0, w, h); g.fillStyle = INK; g.textBaseline = 'top';
  g.font = `600 ${7.2 * u}px ${F}`; let y = wrap(g, doc[0], x, 9 * u, m, 8.2 * u, (t, a, b) => g.fillText(t, a, b));
  g.font = `400 ${3.7 * u}px ${F}`; g.fillStyle = '#5d6069'; g.fillText(`${doc[1]}, ${doc[2]}`, x, y + 2 * u); y += 10 * u;
  g.fillStyle = INK; g.fillRect(x, y, m, .5 * u); y += 6 * u;
  let k = i * 31 + 5; const r = () => (k = (k * 137 + 41) % 997) / 997;
  const bars = to => { g.fillStyle = '#c9c5ba'; while (y < to) { g.fillRect(x, y, m * (r() < .2 ? .35 + r() * .3 : .86 + r() * .14), 1.7 * u); y += 4.6 * u; } };
  bars(h - 12 * u);
}
const makeTex = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t; };
const paperGeo = new THREE.PlaneGeometry(.64, .9, 8, 1);
{ const p = paperGeo.attributes.position; for (let i = 0; i < p.count; i++) p.setZ(i, -.35 * p.getX(i) ** 2); }
const papers = [];
function addPaper(doc, room, home, rot) {
  const tex = makeTex(256, 360); paint(tex.image, doc, papers.length);
  const mat = new THREE.MeshBasicMaterial({ map: tex, side: THREE.DoubleSide, fog: false });
  const mesh = new THREE.Mesh(paperGeo, mat); scene.add(mesh);
  const p = { doc, room, home, rot, mesh, mat, tex, glow: 0, seed: rnd() * 9 }; papers.push(p); return p;
}

/* ---------- rooms ---------- */
const metal = new THREE.MeshStandardMaterial({ color: '#23262e', roughness: .5, metalness: .6 });
const stone = new THREE.MeshStandardMaterial({ color: '#3a3d45', roughness: .85 });
const glowTex = (() => { const t = makeTex(128, 128), g = t.image.getContext('2d'), r = g.createRadialGradient(64, 64, 0, 64, 64, 64); r.addColorStop(0, '#fff'); r.addColorStop(.4, 'rgba(255,255,255,.35)'); r.addColorStop(1, 'rgba(255,255,255,0)'); g.fillStyle = r; g.fillRect(0, 0, 128, 128); return t; })();
const box = (w, h, d, m) => new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m);
const rooms = TEAMS.map((team, i) => {
  const color = new THREE.Color(team.color), g = new THREE.Group(); scene.add(g);
  const glass = new THREE.Mesh(new THREE.BoxGeometry(W, H, D), glassMat(color)), air = new THREE.Mesh(new THREE.BoxGeometry(W - .06, H - .06, D - .06), airMat(color));
  air.renderOrder = 1; glass.renderOrder = 3;
  const beam = new THREE.Mesh(new THREE.PlaneGeometry(D - .1, H - .1), beamMat(color)); beam.renderOrder = 2;
  const lampMat = new THREE.MeshBasicMaterial({ color: '#000' }), lamp = box(2.2, .05, .16, lampMat); lamp.position.y = H / 2 - .09;
  const top = box(W + GAP, .16, D + .5, stone), bot = box(W + GAP, .16, D + .5, stone); top.position.y = H / 2 + .1; bot.position.y = -H / 2 - .1;
  for (const [x, z] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) { const b = box(.055, H, .055, metal); b.position.set(x * W / 2, 0, z * D / 2); g.add(b); }
  const pool = new THREE.Mesh(new THREE.PlaneGeometry(9, 7), new THREE.MeshBasicMaterial({ map: glowTex, color, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, opacity: 0, fog: false })); pool.rotation.x = -Math.PI / 2;
  const light = new THREE.PointLight(color, 0, 9, 1.6); light.position.set(0, H / 2 - .5, 1.2);
  g.add(glass, air, beam, lamp, top, bot, light); scene.add(pool);
  const room = { team, i, color, g, glass, air, beam, lamp, lampMat, pool, light, on: 0, onTo: 0, frost: 0, open: 0, hover: false };
  DOCS.forEach((doc, n) => { const col = n % 4, row = Math.floor(n / 4); addPaper(doc, room, new THREE.Vector3(-1.35 + col * .9 + (rnd() - .5) * .3, 1.35 - row * 1.25 + (rnd() - .5) * .35, -1.1 + ((n * 7) % 5) * .55), new THREE.Euler((rnd() - .5) * .16, (rnd() - .5) * .9, (rnd() - .5) * .16)); });
  const b = document.createElement('button'); b.type = 'button'; b.className = 'tag'; b.style.setProperty('--c', team.color); b.innerHTML = `<b>${team.name}</b><span>Open this room</span>`;
  b.onclick = () => { enter(i); onEnter(team.id); }; b.onpointerenter = b.onfocus = () => room.hover = true; b.onpointerleave = b.onblur = () => room.hover = false; tags.append(b); room.tag = b;
  return room;
});
const mirror = new Reflector(new THREE.PlaneGeometry(90, 60), { textureWidth: 768, textureHeight: 480, multisample: 0, shader: { name: 'floor', uniforms: { color: { value: null }, tDiffuse: { value: null }, textureMatrix: { value: null } },
  vertexShader: `uniform mat4 textureMatrix;varying vec4 vUv;varying vec3 vW;void main(){vUv=textureMatrix*vec4(position,1.);vW=(modelMatrix*vec4(position,1.)).xyz;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
  fragmentShader: NOISE + `uniform sampler2D tDiffuse;varying vec4 vUv;varying vec3 vW;void main(){vec2 u=vUv.xy/vUv.w;float n=n3(vec3(vW.xz*vec2(1.2,3.),0.))-.5;u.x+=n*.0025;vec3 c=vec3(0.);float t=0.;for(int i=-2;i<=2;i++)for(int j=-1;j<=1;j++){float w=1./(1.+float(i*i)*.25);c+=texture2D(tDiffuse,u+vec2(float(j)*.0022,float(i)*.006)).rgb*w;t+=w;}c/=t;float d=smoothstep(34.,6.,length(vW.xz));gl_FragColor=vec4(vec3(.0032,.0036,.0048)+c*.36*d,1.);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
  }` } });
mirror.rotation.x = -Math.PI / 2; scene.add(mirror);

const dust = new THREE.Points(new THREE.BufferGeometry(), new THREE.PointsMaterial({ map: glowTex, size: .05, color: '#cfd4e2', transparent: true, opacity: .4, depthWrite: false, blending: THREE.AdditiveBlending }));
dust.geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(900).map((_, i) => (rnd() - .5) * [20, 9, 9][i % 3] + [0, 4, 1][i % 3]), 3)); scene.add(dust);

const composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType }));
const bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), .5, .7, .82);
composer.addPass(new RenderPass(scene, camera)); composer.addPass(bloom); composer.addPass(new OutputPass()); composer.addPass(new FXAAPass());

/* ---------- layout and camera ---------- */
let tower = false, asp = 1, vw = 1, vh = 1, axis = new THREE.Vector3(1, 0, 0), quality = 2;
const cam = { p: new THREE.Vector3(), l: new THREE.Vector3(), tp: new THREE.Vector3(), tl: new THREE.Vector3() }, mouse = { x: 0, y: 0, sx: 0, sy: 0 };
function layout() {
  vw = innerWidth; vh = innerHeight; asp = vw / vh; tower = asp < .9; axis.set(tower ? 0 : 1, tower ? 1 : 0, 0);
  camera.aspect = asp; camera.updateProjectionMatrix();
  const pr = Math.min(devicePixelRatio, quality > 1 ? 1.75 : 1); renderer.setPixelRatio(pr); renderer.setSize(vw, vh, false); composer.setPixelRatio(pr); composer.setSize(vw, vh);
  rooms.forEach((r, i) => {
    r.g.position.set(tower ? 0 : (i - 1) * (W + GAP), tower ? H / 2 + .2 + (2 - i) * (H + .42) : H / 2 + .2, 0); r.pool.position.set(r.g.position.x, .02, 1.4); r.pool.visible = !tower || i === 2;
    r.beam.rotation.set(tower ? Math.PI / 2 : 0, tower ? 0 : Math.PI / 2, 0); r.air.material.uniforms.uAx.value.copy(axis);
  });
  aim();
}
function aim() {
  const r = rooms[active];
  if (!r) {
    if (tower) { const span = 3 * H + 1.4, z = Math.max((W + 1.6) / (2 * TAN * asp), span / (2 * TAN) / .6) + 2; cam.tp.set(0, span / 2 + 1, z); cam.tl.set(0, span / 2 + span * .17, 0); }
    else { const z = Math.max((3 * W + 2 * GAP + 1.6) / (2 * TAN * asp), H / (2 * TAN) / .56) + 2; cam.tp.set(0, 2.5, z); cam.tl.set(0, H / 2 + .2 + z * .06, 0); }
  } else {
    const c = r.g.position, z = 2 + Math.max(H * 1.12 / (2 * TAN), tower ? W * 1.02 / (2 * TAN * asp) : 0);
    cam.tp.set(c.x - (tower ? 0 : .35), c.y + .1, z); cam.tl.set(c.x - (tower ? 0 : .35), c.y - (tower ? .9 : .32), 0);
  }
}

/* ---------- actions ---------- */
let active = -1, sweepTime = -1, clock = 0;
function enter(i) { active = i; sweepTime = calm.matches ? 9 : 0; rooms.forEach(o => { o.hover = false; }); aim(); }
function leave() { const i = active; active = -1; sweepTime = -1; aim(); if (i >= 0) requestAnimationFrame(() => rooms[i].tag.focus({ preventScroll: true })); }
const ray = new THREE.Raycaster(), v2 = new THREE.Vector2();
const pick = e => { v2.set(e.clientX / vw * 2 - 1, 1 - e.clientY / vh * 2); ray.setFromCamera(v2, camera); const h = ray.intersectObjects(rooms.map(r => r.glass))[0]; return h ? rooms.findIndex(r => r.glass === h.object) : -1; };
const onMove = e => { mouse.x = e.clientX / vw * 2 - 1; mouse.y = e.clientY / vh * 2 - 1; if (e.target === canvas && e.pointerType === 'mouse') { const i = pick(e); canvas.style.cursor = i >= 0 && i !== active ? 'pointer' : ''; if (active < 0) rooms.forEach((r, k) => r.hover = k === i); } };
addEventListener('pointermove', onMove);
canvas.onclick = e => { const i = pick(e); if (i >= 0 && i !== active) { enter(i); onEnter(TEAMS[i].id); } };

/* ---------- frame ---------- */
const A = new THREE.Vector3(), Q1 = new THREE.Quaternion(), Q2 = new THREE.Quaternion(), M = new THREE.Matrix4();
const ease = x => x * x * (3 - 2 * x);
function step(dt) {
  clock += dt; const still = calm.matches, k = still ? 60 : 1, half = (tower ? H : W) / 2;
  let s = -9, scan = 0;
  if (sweepTime >= 0) { // the light that crosses a room when someone steps in
    sweepTime += dt; const t = sweepTime, T = 1.7;
    s = -half + 2 * half * ease(clamp((t - .35) / T, 0, 1));
    scan = clamp(t * 4, 0, 1) * (1 - clamp((t - .35 - T) * 3, 0, 1));
  }
  mouse.sx = damp(mouse.sx, still ? 0 : mouse.x, 3, dt); mouse.sy = damp(mouse.sy, still ? 0 : mouse.y, 3, dt);
  const kc = (active < 0 ? 1.9 : 2.4) * k; cam.p.x = damp(cam.p.x, cam.tp.x, kc, dt); cam.p.y = damp(cam.p.y, cam.tp.y, kc, dt); cam.p.z = damp(cam.p.z, cam.tp.z, kc, dt); cam.l.x = damp(cam.l.x, cam.tl.x, kc * 1.2, dt); cam.l.y = damp(cam.l.y, cam.tl.y, kc * 1.2, dt); cam.l.z = damp(cam.l.z, cam.tl.z, kc, dt);
  const sway = active < 0 ? 1.5 : .45; camera.position.set(cam.p.x + mouse.sx * sway, Math.max(.5, cam.p.y - mouse.sy * sway * .45), cam.p.z); camera.lookAt(cam.l);
  rooms.forEach((r, i) => {
    const me = i === active, other = active >= 0 && !me; r.onTo = clock < .5 + i * .35 && !still ? 0 : other ? .4 : me ? 1.05 : r.hover ? 1.35 : .85;
    r.on = damp(r.on, r.onTo * (scan > .01 && me ? .55 : 1), 4 * k, dt); r.frost = damp(r.frost, other ? 1 : 0, 2.6 * k, dt); r.open = damp(r.open, me ? 1 : 0, 3 * k, dt);
    const u = r.glass.material.uniforms, a = r.air.material.uniforms, b = r.beam.material.uniforms; u.uFrost.value = r.frost; u.uOpen.value = r.open; u.uT.value = clock; u.uHT.value += dt; u.uHold.value = 0; u.uOn.value = r.on * 2;
    a.uOn.value = r.on; a.uS.value = s; a.uScan.value = me ? scan : 0; b.uScan.value = me ? scan : 0; b.uT.value = clock; r.beam.visible = me && scan > .01; r.beam.position.copy(axis).multiplyScalar(clamp(s, -half + .04, half - .04));
    r.lampMat.color.copy(r.color).lerp(new THREE.Color('#fff'), .5).multiplyScalar(r.on * 2.4); r.light.intensity = r.on * 9; r.pool.material.opacity = r.on * .17 * (1 - r.frost * .5);
  });
  for (const p of papers) {
    const r = p.room, on = r.on;
    A.copy(p.home).add(r.g.position); if (!still) A.y += Math.sin(clock * .5 + p.seed * 3) * .05;
    const q = A.clone().sub(r.g.position).dot(axis), hit = r.i === active && scan > .01 ? Math.exp(-((q - s) ** 2) * 7) * scan : 0;
    p.glow = damp(p.glow, hit, hit > p.glow ? 18 : 3.5, dt);
    Q1.setFromEuler(p.rot); if (!still) { M.makeRotationY(Math.sin(clock * .3 + p.seed) * .12); Q1.premultiply(Q2.setFromRotationMatrix(M)); }
    p.mesh.position.copy(A); p.mesh.quaternion.copy(Q1);
    const L = THREE.MathUtils.lerp(.06 + on * .36, .98, p.glow);
    p.mat.color.setScalar(L).lerp(r.color.clone().multiplyScalar(L), .42 * (1 - p.glow * .6)); p.mesh.visible = r.frost <= .97;
  }
  if (!still) { dust.rotation.y = Math.sin(clock * .04) * .2; dust.position.y = Math.sin(clock * .1) * .3; }
  rooms.forEach((r, i) => {
    const hide = active >= 0; A.copy(r.g.position); if (tower) A.y -= H / 2 - .75; else A.y -= H / 2 - .5; A.z = D / 2; A.project(camera);
    r.tag.classList.toggle('off', hide); r.tag.classList.toggle('on', r.hover); r.tag.style.transform = `translate(${((A.x + 1) / 2 * vw).toFixed(1)}px,${((1 - A.y) / 2 * vh).toFixed(1)}px) translate(-50%,-50%)`;
  });
}
let last = 0, acc = 0, cnt = 0, stopped = false;
function frame(now) {
  if (stopped) return;
  const raw = (now - last) / 1000, dt = Math.min(raw, .05); last = now; step(dt);
  mirror.visible = quality > 1 && (active < 0 || cam.p.distanceTo(cam.tp) > 1);
  if (quality > 0) composer.render(); else renderer.render(scene, camera);
  if (clock > 2 && raw < .5) { acc += raw; if (++cnt === 60) { if (acc / cnt > .028 && quality > 0) { quality--; layout(); } acc = cnt = 0; } }
  requestAnimationFrame(frame);
}
addEventListener('resize', layout); layout();
cam.p.copy(cam.tp).add(new THREE.Vector3(-3.5, -1.4, calm.matches ? 0 : 7)); cam.l.copy(cam.tl); if (calm.matches) cam.p.copy(cam.tp);
document.fonts.load('600 20px "Host Grotesk Variable"').then(() => { for (const [i, p] of papers.entries()) { paint(p.tex.image, p.doc, i); p.tex.needsUpdate = true; } });
requestAnimationFrame(t => { last = t; frame(t); });

return {
  leave,
  destroy() {
    stopped = true; removeEventListener('resize', layout); removeEventListener('pointermove', onMove); tags.replaceChildren();
    scene.traverse(o => { o.geometry?.dispose(); for (const m of [o.material].flat()) { m?.map?.dispose(); m?.dispose(); } });
    mirror.dispose(); composer.dispose(); renderer.dispose();
  },
};
}

import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { BakedCamera, ClipPlayer, aspectOf, clipTime } from './timeline.mjs';

const $ = id => document.getElementById(id);
const warning = message => {
  $('error').textContent = message;
  $('error').hidden = false;
};
const choice = (id, title, key) => $(id).add(new Option(title, key));

async function openScene(config) {
  const manager = new THREE.LoadingManager();
  const missing = [];
  manager.onError = url => missing.push(url);
  manager.setURLModifier(url => {
    if (/^(blob:|data:)/i.test(url)) return url;
    const local = new URL(url, location.href);
    if (local.origin !== location.origin || !local.pathname.startsWith('/model/')) {
      throw new Error('Only relative resources inside the model directory are supported');
    }
    return local.href;
  });
  const gltf = await new GLTFLoader(manager).loadAsync(config.model);
  if (missing.length) throw new Error('Missing scene resources · ' + missing.join(', '));
  const track = config.track;
  const baked = track && new BakedCamera(track);
  const rate = track?.rate || config.rate;
  const root = gltf.scene;
  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#161d2b');
  scene.add(root);
  const native = [];
  let hasLights = false;
  root.traverse(object => {
    if (object.isCamera) native.push(object);
    if (object.isLight) hasLights = true;
  });
  if (config.lights === 'studio' || (!hasLights && config.lights === 'auto')) {
    const key = new THREE.DirectionalLight(0xffdfbf, 2.9);
    key.position.set(-4, 8, 3);
    const rim = new THREE.DirectionalLight(0x9de9ff, 1.5);
    rim.position.set(5, 1, -3);
    scene.add(new THREE.HemisphereLight(0xdbecff, 0x9ea1c1, 1.85), key, rim);
  }
  const clips = new ClipPlayer(root, gltf.animations, config.clip);
  const canvas = $('screen');
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  if (config.exposure !== 1) {
    renderer.toneMapping = THREE.LinearToneMapping;
    renderer.toneMappingExposure = config.exposure;
  }
  const height = config.height;
  const aspect = baked ? aspectOf(track) : config.aspect || native[0]?.aspect || 16/9;
  const width = Math.max(2, Math.round(height * aspect / 2) * 2);
  renderer.setSize(width, height, false);
  const inspect = new THREE.PerspectiveCamera(42, width / height, .01, 10000);
  const controls = new OrbitControls(inspect, canvas);
  function fit() {
    const sphere = new THREE.Box3().setFromObject(root).getBoundingSphere(new THREE.Sphere());
    if (!(sphere.radius > 0)) throw new Error('The glTF default scene has no visible geometry');
    const distance = 1.12 * sphere.radius / Math.sin(THREE.MathUtils.degToRad(inspect.fov / 2));
    inspect.position.copy(sphere.center);
    inspect.position.addScaledVector(new THREE.Vector3(.75, .42, 1).normalize(),
      distance / Math.min(inspect.aspect, 1));
    inspect.near = sphere.radius * .001;
    inspect.far = Math.max(distance * 20, inspect.position.distanceTo(sphere.center) * 20);
    inspect.updateProjectionMatrix();
    controls.target.copy(sphere.center);
    controls.update();
  }
  fit();
  const first = track?.first ?? 0;
  let index = 0;
  let count = 1;
  let view = config.view || (baked ? 'track' : native.length ? '0' : 'orbit');
  if ((view !== 'track' || !baked) && view !== 'orbit' && !native[view]) {
    throw new Error('Requested camera is unavailable');
  }
  function setRange() {
    const duration = clips.action?.getClip().duration || 0;
    count = track?.samples.length ?? config.frames ?? Math.max(1, Math.ceil(duration * rate[0] / rate[1] - 1e-5));
    $('seek').max = count - 1;
    $('format').textContent = width + ' × ' + height + '  ·  ' + rate[0] +
      (rate[1] === 1 ? '' : '/' + rate[1]) + ' fps  ·  ' + (count * rate[1] / rate[0]).toFixed(3) + ' s';
    $('marks').replaceChildren();
    for (const cut of track?.cuts.slice(1) || []) {
      const tick = document.createElement('i');
      tick.style.left = 100 * (cut.frame - first) / (count - 1) + '%';
      $('marks').append(tick);
    }
  }
  let camera;
  function draw(next) {
    if (!Number.isInteger(next) || next < 0 || next >= count) throw new RangeError('Invalid frame ' + next);
    index = next;
    clips.seek(clipTime(index, rate, track));
    camera = view === 'track' ? baked.at(index) : view === 'orbit' ? inspect : native[view];
    if (camera === native[view] && camera.isPerspectiveCamera) {
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
    }
    renderer.render(scene, camera);
    $('seek').value = index;
    $('frame').textContent = (first + index) + ' / ' + (first + count - 1);
    const label = view === 'orbit' ? 'Inspect' : (camera.name || 'Camera ' + (Number(view) + 1));
    const lens = view === 'track' && track.samples[index].type === 'PERSP' ?
      '  ·  ' + track.samples[index].lensMm.toFixed(1) + ' mm' : '';
    $('shot').textContent = label + lens;
    return canvas;
  }
  function selectView(key) {
    view = key;
    controls.enabled = view === 'orbit';
    $('view').value = view;
    $('hint').textContent = controls.enabled ? 'Drag to orbit. Scroll to zoom.' :
      (baked ? track.cuts.length + ' camera segments' : 'Embedded camera');
    draw(index);
  }
  if (baked) choice('view', 'Blender cameras', 'track');
  native.forEach((cam, i) => choice('view', cam.name || 'Camera ' + (i+1), i));
  choice('view', 'Inspect in 3D', 'orbit');
  gltf.animations.forEach((clip, i) => choice('clip', clip.name || 'Clip ' + (i+1), i));
  choice('clip', 'Rest pose', -1);
  $('clip').value = clips.index;
  $('clip').disabled = !gltf.animations.length;
  $('name').textContent = track?.scene || config.name;
  document.title = $('name').textContent + ' · Scene review';
  $('view').onchange = () => selectView($('view').value);
  $('clip').onchange = () => {
    pause();
    clips.select(Number($('clip').value));
    setRange();
    draw(0);
  };
  setRange();
  selectView(view);
  controls.addEventListener('change', () => {
    if (controls.enabled) renderer.render(scene, inspect);
  });
  const resize = () => {
    const parent = canvas.parentElement;
    const scale = Math.min(parent.clientWidth / width, parent.clientHeight / height);
    canvas.style.width = width * scale + 'px';
    canvas.style.height = height * scale + 'px';
  };
  resize();
  new ResizeObserver(resize).observe(canvas.parentElement);
  let playing = false, origin = 0, request = 0;
  function pause() {
    playing = false;
    cancelAnimationFrame(request);
    $('play').textContent = 'Play';
  }
  function tick(now) {
    if (!playing) return;
    const i = Math.floor(Math.max(0, now - origin) * rate[0] / (1000 * rate[1])) % count;
    if (i !== index) draw(i);
    request = requestAnimationFrame(tick);
  }
  function play() {
    if (playing) return pause();
    origin = performance.now() - 1000 * index * rate[1] / rate[0];
    playing = true;
    $('play').textContent = 'Pause';
    request = requestAnimationFrame(tick);
  }
  function step(delta) {
    pause();
    draw(Math.max(0, Math.min(count - 1, index + delta)));
  }
  $('play').onclick = play;
  $('prev').onclick = () => step(-1);
  $('next').onclick = () => step(1);
  $('seek').oninput = event => { pause(); draw(Number(event.target.value)); };
  window.addEventListener('keydown', event => {
    if (event.target.tagName === 'SELECT' || event.repeat && event.code === 'Space') return;
    if (event.code === 'Space') play();
    else if (event.code === 'ArrowLeft') step(-1);
    else if (event.code === 'ArrowRight') step(1);
    else return;
    event.preventDefault();
  });
  return {
    draw, pause, selectView, root,
    get camera() { return camera; },
    info: () => ({ width, height, first, count, index, rate, camera: camera.name,
      clip: clips.index, clips: gltf.animations.length, view, triangles: renderer.info.render.triangles }),
  };
}

window.reviewReady = fetch('/config.json').then(r => r.json()).then(openScene).then(review => {
  window.review = review;
  return review.info();
}).catch(error => {
  warning(error.message);
  throw error;
});


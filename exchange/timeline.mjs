import * as THREE from 'three';

const vector = (v, n) => Array.isArray(v) && v.length === n && v.every(Number.isFinite);
const pair = v => vector(v, 2) && v.every(x => x > 0);

export function validateTrack(track) {
  if (track?.schema !== 'atlas.camera/1') throw new Error('Unknown camera sidecar format');
  const { first, last, samples, rate, resolution, pixelAspect, animationSpan } = track;
  if (!Number.isSafeInteger(first) || !Number.isSafeInteger(last) || last < first ||
      !Array.isArray(samples) || samples.length !== last - first + 1 ||
      !pair(rate) || !pair(resolution) || !pair(pixelAspect) ||
      (animationSpan != null && (!vector(animationSpan, 2) || animationSpan[1] < animationSpan[0]))) {
    throw new Error('Inconsistent camera frame range, output rate or aspect');
  }
  const matrix = new THREE.Matrix4();
  samples.forEach((s, i) => {
    if (!s || !['PERSP', 'ORTHO'].includes(s.type) || !(s.near > 0 && s.far > s.near) ||
        !vector(s.world, 16) || !vector(s.projection, 16) ||
        !matrix.fromArray(s.world).determinant() || !matrix.fromArray(s.projection).determinant()) {
      throw new Error('Invalid camera sample at source frame ' + (first + i));
    }
  });
  return track;
}

export function aspectOf(track) {
  return (track.resolution[0] * track.pixelAspect[0]) / (track.resolution[1] * track.pixelAspect[1]);
}

// Indices here are zero-based. A source frame is always track.first + index.
export function clipTime(index, rate, track) {
  if (!track?.animationSpan) return index * rate[1] / rate[0];
  const [start, stop] = track.animationSpan;
  return Math.fround(start + (stop - start) * index / Math.max(1, track.last - track.first));
}

export class BakedCamera {
  constructor(track) {
    this.track = validateTrack(track);
    this.cameras = { PERSP: new THREE.PerspectiveCamera(), ORTHO: new THREE.OrthographicCamera() };
  }

  at(index) {
    const s = this.track.samples[index];
    if (!s) throw new RangeError('Frame outside the camera track');
    const c = this.cameras[s.type];
    c.name = s.camera;
    c.near = s.near;
    c.far = s.far;
    c.matrixAutoUpdate = false;
    c.matrix.fromArray(s.world);
    c.matrix.decompose(c.position, c.quaternion, c.scale);
    c.updateMatrixWorld(true);
    // Blender has already applied fit, lens shift and pixel aspect.
    c.projectionMatrix.fromArray(s.projection);
    c.projectionMatrixInverse.copy(c.projectionMatrix).invert();
    if (c.isPerspectiveCamera) {
      c.fov = THREE.MathUtils.radToDeg(2 * Math.atan(1 / s.projection[5]));
      c.aspect = aspectOf(this.track);
    }
    return c;
  }
}

export class ClipPlayer {
  constructor(root, clips, initialClip = 0) {
    this.root = root;
    this.clips = clips;
    this.mixer = new THREE.AnimationMixer(root);
    this.select(clips.length ? initialClip : -1);
  }

  select(index) {
    if (!Number.isInteger(index) || index < -1 || index >= this.clips.length) {
      throw new RangeError('No such animation clip');
    }
    this.mixer.stopAllAction();
    this.action = null;
    this.index = index;
    if (index !== -1) {
      this.action = this.mixer.clipAction(this.clips[index]);
      this.action.setLoop(THREE.LoopOnce, 1);
      this.action.clampWhenFinished = true;
      this.action.reset().play();
    }
  }

  seek(seconds) {
    if (this.action) {
      // A prior visit to the end can leave a LoopOnce action paused.
      this.action.paused = false;
      this.action.enabled = true;
      this.mixer.setTime(seconds);
    }
    this.root.updateMatrixWorld(true);
  }
}


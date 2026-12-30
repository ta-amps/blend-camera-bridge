import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import * as THREE from 'three';
import { BakedCamera, ClipPlayer, aspectOf, clipTime } from '../timeline.mjs';

const json = path => JSON.parse(readFileSync(new URL(path, import.meta.url)));
const demo = json('./fixture/meridian.camera.json');

test('source frame boundaries, camera change, focal pull and exact time remapping', () => {
  assert.deepEqual(demo.rate, [24, 1]);
  assert.deepEqual(demo.cuts.map(c => c.frame), [101, 157]);
  assert.equal(demo.samples.length, 96);
  const cams = new BakedCamera(demo);
  assert.equal(cams.at(55).name, 'Through the gate');
  assert.equal(cams.at(56).name, 'At the meridian');
  assert.equal(cams.at(0).name, 'Through the gate');
  assert.ok(demo.samples[0].lensMm < demo.samples[50].lensMm);
  assert.throws(() => cams.at(96), RangeError);
  assert.throws(() => new BakedCamera({ ...demo, last: 1 }));
  assert.equal(aspectOf(demo), 16/9);
  assert.equal(clipTime(95, demo.rate, demo), Math.fround(demo.animationSpan[1]));
});

test('backward seeking from a clamped animation endpoint', () => {
  const root = new THREE.Object3D();
  const keyframes = new THREE.NumberKeyframeTrack('.position[x]', [0, 1, 2], [0, 4, 0]);
  const player = new ClipPlayer(root, [new THREE.AnimationClip('move', 2, [keyframes])]);
  for (const [t, x] of [[1,4], [2,0], [.25,1], [5,0], [.75,3], [0,0]]) {
    player.seek(t);
    assert.equal(root.position.x, x);
  }
  player.select(-1);
  player.seek(1);
  assert.equal(root.position.x, 0);
});

for (const [file, reference] of [['./fixture/meridian.camera.json', 'fixture/meridian.probe.json'],
                                 ['fixture/probe.camera.json', 'fixture/probe.json']]) {
  test('Three.js projection matches Blender world_to_camera_view · ' + file, () => {
    const track = json(file);
    const cameras = new BakedCamera(track);
    for (const point of json(reference)) {
      const i = point.frame - track.first;
      const camera = cameras.at(i);
      assert.equal(camera.name, point.camera);
      const [x, y, z] = point.world;
      const uv = new THREE.Vector3(x, z, -y).project(camera);
      assert.ok(Math.abs((uv.x + 1) * .5 - point.uv[0]) < 2e-5, 'X at frame ' + point.frame);
      assert.ok(Math.abs((uv.y + 1) * .5 - point.uv[1]) < 2e-5, 'Y at frame ' + point.frame);
    }
    if (file.includes('probe')) {
      assert.deepEqual(track.rate, [30000, 1001]);
      assert.equal(track.selectedOnly, true);
      assert.equal(cameras.at(0).isPerspectiveCamera, true);
      assert.equal(cameras.at(3).isOrthographicCamera, true);
      assert.equal(clipTime(6, track.rate, track), Math.fround(track.animationSpan[1]));
    }
  });
}


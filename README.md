# Blend Camera Bridge

Offline local video shot/camera-motion analyzer (OpenCV forward-reverse Lucas–Kanade optical flow + RANSAC) and Blender-to-Three.js evaluated camera timeline bridge verified directly against Blender's `world_to_camera_view`.

Verified on **2026-12-29** with Node.js 22, Three.js r180, Python 3.11, OpenCV, NumPy, and FFmpeg.

## What this solves

1. **Blender → Three.js evaluated camera parity (`exchange/`)**: Standard glTF exports drop Blender camera timeline markers, lens shifts, non-square pixel aspect, and NTSC `30000/1001` clock alignment. `export_blender.py` evaluates Blender's dependency graph per frame (with `--disable-autoexec`), converts the world basis once without local camera-axis permutation, and writes an `atlas.camera/1` JSON sidecar consumed by `BakedCamera` and `ClipPlayer` in Three.js.
2. **Video shot-cut & VFR motion extraction (`analysis/`)**: `analyze.py` decodes any authorized local video via FFmpeg `showinfo` presentation timestamps (`-fps_mode passthrough`), suppresses single-frame flashes, separates background camera motion from moving foreground subjects using forward-reverse Lucas–Kanade tracks + RANSAC, and emits `analysis.json` plus a self-contained HTML contact report.
3. **Bounded camera keyframe planning (`rebuild/`)**: `camera.py` validates contiguous shot ranges and strict monotonic variable-frame-rate `frameTimes`, assigns non-repeating camera rigs (`high`, `front`, `rear`, `chase`, `side`), damps weak tracks with `tanh` bounds, and applies interpolated per-shot overrides with safety limits (`height 0.18–40 m`, `FOV 16–100°`, `|roll| ≤ 0.65 rad`, `distance ≥ 2.8 m`).

## Verified 2026-12-29 benchmark & test results

```sh
npm ci --ignore-scripts
npm test
python3 -m pip install -r requirements.txt
(cd analysis && python3 -m unittest -v test_analysis.py)
(cd rebuild && python3 -m unittest -v test_camera.py)
```

All **18 / 18** tests pass across Node.js and Python (`0` failures):

| Suite | Tests passed | Measured accuracy / threshold (2026-12-29) |
| --- | ---: | --- |
| `exchange/tests/timeline.test.mjs` (Node + Three.js) | **4 / 4** | **96-frame** `24/1 fps` perspective track (`meridian`, cuts at frames `101` & `157`, lens pull + shift): max normalized UV error vs Blender `world_to_camera_view` = **1.065e-7** (pass threshold `< 2e-5`). **7-frame** `30000/1001` NTSC perspective→orthographic cut (`probe`): max UV error = **1.372e-7**. Backward seeking on clamped `LoopOnce` clips verified. |
| `analysis/test_analysis.py` (Python + OpenCV + FFmpeg) | **10 / 10** | **96-frame** 8-move synthetic MKV: cut detection **F1 = 1.00** (`7 / 7` exact cuts); pan, tilt, roll, and zoom recovered within **±0.009** normalized units (`confidence > 0.65`); foreground subject rejected (`pan = 0.044 ± 0.005`); single-frame flash suppressed; **VFR `96 × 160` portrait clip** places cut at **400 ms** exact (catching the **80 ms** error of naive `frame / nominal_fps = 320 ms`); camera response bounded to `±35%` pan, `±25%` tilt, `±0.21 rad` roll, `0.72–1.48×` zoom. |
| `rebuild/test_camera.py` (Python stdlib) | **4 / 4** | Validates monotonic VFR `frameTimes`, rejects VFR maps missing `frameTimes`, verifies non-repeating rig assignment, negated clockwise Three.js `+Z` roll (`|roll| ≤ 0.20 rad`), per-shot offset interpolation (`+0.2 m → +0.6 m`, `+2.0° → +4.0°` FOV), and `safe_view` collision guards. |

## Usage

```sh
# 1. Analyze an authorized local video into analysis.json + HTML report
python3 analysis/analyze.py path/to/video.mp4 --out work/shot-map

# 2. Export an authorized Blender .blend scene to GLB + evaluated .camera.json (autoexec disabled)
python3 exchange/convert.py path/to/scene.blend --out work/scene.glb
```

An agent skill guide for running this workflow is included in [skills/threejs-reference-studio/SKILL.md](skills/threejs-reference-studio/SKILL.md).

## License

MIT License — see [LICENSE](LICENSE). Third-party Three.js devDependency license notice is in [licenses/THREE-LICENSE.txt](licenses/THREE-LICENSE.txt).

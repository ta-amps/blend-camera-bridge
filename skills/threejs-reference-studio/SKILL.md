---
name: threejs-reference-studio
description: Measure an authorized local video, turn its shot timing and approximate camera cues into an original Three.js sequence, or render a supplied Blender, GLB or glTF scene with its authored cameras using `blend-camera-bridge`. Use for reference-driven edits, camera matching, silent comparisons and Blender handoffs.
---

# Three.js reference studio

Run all commands from the `blend-camera-bridge` repository root.

## Choose the source

- For an authorized local movie, record the desired time window, frame rate, aspect and purpose. Use its timing, camera language and lighting as reference. Preserve privacy by keeping the source and comparison sheets local. Treat the output as an interpretation. A single video cannot supply hidden geometry, exact camera intrinsics, surface shaders or game behavior.
- For an existing Blender, GLB or glTF file, prefer the scene route. It keeps actual geometry and can reproduce the evaluated source cameras. Use the supplied assets within the requested scope.
- The tools render silent studies. Keep reference music out of new films. Use the user's own supplied soundtrack or commission an original one in their chosen workflow when requested.

## Analyze and stage a movie

Pass an existing local file. Adjust the output folder when rerunning.

```sh
python3 analysis/analyze.py input.mp4 --out work/shot-map
```

For other material, `--at` and `--length` select an input time range in seconds. `--start` selects a separate world offset. A take plus offset must fit the 64-second drive. For longer footage, map the whole edit with `--analyze-only` and plan overlapping studies. Use `--plan-only` for JSON or `--stills-only` to review compositions cheaply. Before a large render, inspect `analysis/index.html` and `take/plan.json`. Validate cuts around flashes and low-contrast camera changes by comparing adjacent frames.

Choose an installed world from the project's `rebuild/scenes.json`. Use `cinematic` for moderate tracking, `kinetic` for stronger movement or `survey` for a wider high camera. Review `take/index.html`, check each shot’s start, middle and end, then export overrides and give them to another take with `--offsets`. An existing `analysis.json` or `plan.json` can replace the movie input.

Read `README.md` for timing and confidence limits. Read `README.md` for shot keys, the offset format and warning handling.

## Carry an authored scene across

```sh
python3 exchange/convert.py scene.blend --out work/scene.glb
```

The Blender conversion runs with automatic script execution disabled. Preserve the GLB and its matching camera sidecar. Check both sides of every camera cut, portrait framing, lens shifts, animation evaluation and imported materials. Use `--still` for one frame. Check `README.md` for unsupported shaders, simulation baking and the local interactive viewer.

## Finish and verify

Inspect the silent output for clipped subjects, broken reflections, discontinuities, frozen frames and missing textures. Read `take/qc.json` for timing error, frame count, stream count and warnings when using the movie workflow. Report what the tools measured separately from creative choices. Deliver the rendered file, edit plan, a local side-by-side comparison and required asset credits. Keep source images and private inputs out of public exports.

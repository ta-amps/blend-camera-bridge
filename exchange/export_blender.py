"""Run inside Blender in background mode. See README.md for invocation."""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile


def rate(fps, base):
    # Blender stores fps_base as a float32. Its 1.001 is really 1.0010000467...
    # Normalize the common broadcast divisor, retaining custom divisors.
    divisor = Fraction(str(round(base, 7)))
    return Fraction(fps) / divisor


def column_major(matrix):
    return [float(matrix[r][c]) for c in range(4) for r in range(4)]


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def animation_span(path):
    """Measure the actual GLB clock. Blender versions can handle fps_base differently."""
    with path.open("rb") as f:
        magic, version, length, size, kind = struct.unpack("<4sIII4s", f.read(20))
        if (magic, version, kind) != (b"glTF", 2, b"JSON") or length != path.stat().st_size:
            raise ValueError("Expected a complete binary glTF 2.0 scene")
        asset = json.loads(f.read(size))
    if not asset.get("meshes"):
        raise ValueError("The exported scene has no meshes. Check visibility and selection.")
    clips = asset.get("animations", [])
    if len(clips) > 1:
        raise ValueError("Expected one baked Scene animation. Check Blender's glTF exporter.")
    if not clips:
        return None
    times = [asset["accessors"][s["input"]] for s in clips[0]["samplers"]]
    return [min(t["min"][0] for t in times), max(t["max"][0] for t in times)]


def capture(bpy, scene):
    from mathutils import Matrix

    # Blender and Three cameras BOTH look down local -Z with local +Y up.
    # Convert the WORLD basis exactly once. No local camera-axis permutation.
    basis = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))
    render = scene.render
    width = max(1, render.resolution_x * render.resolution_percentage // 100)
    height = max(1, render.resolution_y * render.resolution_percentage // 100)
    px, py = render.pixel_aspect_x, render.pixel_aspect_y
    fps = rate(render.fps, render.fps_base)
    if render.use_border or render.use_multiview:
        raise ValueError("Render borders and multi-view output require a separate crop or eye pass.")
    markers = {m.frame: m for m in scene.timeline_markers if m.camera is not None}
    frames, cuts = [], []
    for frame in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(frame)
        dg = bpy.context.evaluated_depsgraph_get()
        # Blender resolves camera-bound markers, including markers outside this range.
        active = scene.camera
        if active is None:
            raise ValueError(f"No active camera at frame {frame}")
        camera = active.evaluated_get(dg)
        data = camera.data
        if data.type not in ("PERSP", "ORTHO"):
            raise ValueError(f"{active.name} uses unsupported projection {data.type} at {frame}")
        world = basis @ camera.matrix_world.normalized()
        if abs(world.determinant()) < 1e-8:
            raise ValueError(f"Degenerate camera transform at {frame}")
        projection = camera.calc_matrix_camera(dg, x=width, y=height, scale_x=px, scale_y=py)
        marker = markers.get(frame)
        if not cuts or active.name != cuts[-1]["camera"] or marker:
            cuts.append(dict(frame=frame, camera=active.name,
                             marker=marker.name if marker else None))
        frames.append(dict(
            camera=active.name, type=data.type, world=column_major(world),
            projection=column_major(projection), near=data.clip_start, far=data.clip_end,
            lensMm=data.lens, sensorMm=[data.sensor_width, data.sensor_height],
            fit=data.sensor_fit, shift=[data.shift_x, data.shift_y], orthoScale=data.ortho_scale,
        ))
    return dict(schema="atlas.camera/1", blender=bpy.app.version_string,
                scene=scene.name, source=Path(bpy.data.filepath).name,
                first=scene.frame_start, last=scene.frame_end,
                rate=[fps.numerator, fps.denominator],
                blenderRate=[render.fps, render.fps_base],
                resolution=[width, height], pixelAspect=[px, py], cuts=cuts, samples=frames)


def export_glb(bpy, path, selected):
    op = bpy.ops.export_scene.gltf
    props = op.get_rna_type().properties
    options = dict(
        filepath=str(path), export_format="GLB", check_existing=False,
        use_active_scene=True, use_selection=selected, use_renderable=True,
        export_yup=True, export_lights=True, export_cameras=False,
        export_animations=True, export_animation_mode="SCENE",
        export_anim_scene_split_object=False, export_anim_slide_to_zero=True,
        export_frame_range=True, export_frame_step=1, export_force_sampling=True,
        export_skins=True, export_morph=True, export_morph_animation=True,
        export_apply=False, export_optimize_animation_size=True,
    )
    unknown = set(options).difference(props.keys())
    if unknown:
        raise RuntimeError(f"The local glTF exporter lacks {sorted(unknown)}. Try Blender 4.5 LTS.")
    if "FINISHED" not in op(**options):
        raise RuntimeError("Blender's glTF exporter cancelled")


def main(argv):
    import bpy

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Destination .glb")
    parser.add_argument("--scene", help="Use this Blender scene instead of the active scene")
    parser.add_argument("--selected", action="store_true", help="Export selected renderable objects only")
    parser.add_argument("--replace", action="store_true", help="Replace an existing export pair")
    parser.add_argument("--numpy-dir", type=Path, help="Optional local directory with compatible NumPy")
    args = parser.parse_args(argv)
    if args.numpy_dir:
        numpy_dir = args.numpy_dir.expanduser().resolve()
        if not (numpy_dir / "numpy" / "__init__.py").is_file():
            parser.error("Expected a local directory containing numpy/")
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(numpy_dir))
        import numpy
        print(f"Using NumPy {numpy.__version__} from {numpy.__file__}")
    final = args.out.expanduser().resolve()
    if final.suffix.lower() != ".glb":
        parser.error("--out must end in .glb")
    sidecar = final.with_suffix(".camera.json")
    if not args.replace and (final.exists() or sidecar.exists()):
        parser.error("An output already exists. Choose a new name or pass --replace.")
    window = bpy.context.window
    original = window.scene
    if args.scene:
        window.scene = bpy.data.scenes[args.scene]
    scene = window.scene
    old_frame, old_sub, old_camera = scene.frame_current, scene.frame_subframe, scene.camera
    try:
        if args.selected and not bpy.context.selected_objects:
            parser.error("Nothing is selected in this scene's active view layer.")
        final.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=final.parent) as tmp:
            glb, json_path = Path(tmp) / final.name, Path(tmp) / sidecar.name
            meta = capture(bpy, scene)
            scene.frame_set(scene.frame_start)
            export_glb(bpy, glb, args.selected)
            meta.update(asset=final.name, sha256=digest(glb), animationSpan=animation_span(glb),
                        selectedOnly=args.selected)
            json_path.write_text(json.dumps(meta, allow_nan=False, separators=(",", ":")) + "\n",
                                 encoding="utf-8")
            glb.replace(final)
            json_path.replace(sidecar)
            print(f"Saved {final} and {sidecar} · {len(meta['samples'])} frames · {len(meta['cuts'])} shots")
    finally:
        scene.frame_set(old_frame, subframe=old_sub)
        scene.camera = old_camera
        window.scene = original


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])


"""Export one chosen Blender scene using Blender's background Python interpreter."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess

HERE = Path(__file__).resolve().parent


def executable(path=None):
    candidates = [
        shutil.which("blender"),
        Path.home() / "Applications/Blender.app/Contents/MacOS/Blender",
        Path("/Applications/Blender.app/Contents/MacOS/Blender"),
    ]
    if path:
        candidates = [path]
    for value in candidates:
        if value and Path(value).expanduser().is_file():
            return Path(value).expanduser().resolve()
    raise FileNotFoundError("No Blender found. Specify --blender /path/to/blender")


def local_numpy(blender):
    # This Intel Mac has Blender 4.5 on Monterey. Its bundled NumPy needs a newer
    # macOS Accelerate. The same version in the existing uv cache uses OpenBLAS.
    if platform.system() != "Darwin" or platform.machine() != "x86_64":
        return None
    if not platform.mac_ver()[0].startswith("12."):
        return None
    app_python = blender.parent.parent / "Resources/4.5/python/bin/python3.11"
    cached = Path.home() / ".cache/uv/wheels-v6/pypi/numpy/1.26.4-cp311-cp311-macosx_10_9_x86_64"
    if app_python.is_file() and (cached / "numpy/__init__.py").is_file():
        return cached
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path, help="Authorized .blend file")
    p.add_argument("--out", required=True, type=Path, help="Destination .glb")
    p.add_argument("--scene", help="Use this scene in the .blend")
    p.add_argument("--selected", action="store_true", help="Export selected renderable objects only")
    p.add_argument("--replace", action="store_true")
    p.add_argument("--blender", type=Path)
    fallback = p.add_mutually_exclusive_group()
    fallback.add_argument("--numpy-dir", type=Path, help="Local directory containing a matching NumPy build")
    fallback.add_argument("--bundled-numpy", action="store_true", help="Disable Monterey cache detection")
    args = p.parse_args()
    source = args.source.expanduser().resolve()
    dest = args.out.expanduser().resolve()
    if not source.is_file() or source.suffix.lower() != ".blend":
        p.error("Choose an existing .blend source")
    if dest.suffix.lower() != ".glb":
        p.error("Specify a .glb output")
    if not args.replace and (dest.exists() or dest.with_suffix(".camera.json").exists()):
        p.error("Output exists. Choose a new name or pass --replace.")
    blender = executable(args.blender)
    cmd = [str(blender), "--factory-startup", "--disable-autoexec", "-b", str(source), "-t", "2",
           "--python-exit-code", "1", "-P", str(HERE / "export_blender.py"), "--", "--out", str(dest)]
    if args.scene:
        cmd.extend(["--scene", args.scene])
    if args.selected:
        cmd.append("--selected")
    if args.replace:
        cmd.append("--replace")
    numpy_dir = None if args.bundled_numpy else args.numpy_dir or local_numpy(blender)
    if numpy_dir:
        print("Using the existing local NumPy at", numpy_dir, flush=True)
        cmd.extend(["--numpy-dir", str(numpy_dir.expanduser().resolve())])
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1")
    subprocess.run(cmd, check=True, env=env)
    if not dest.is_file() or not dest.with_suffix(".camera.json").is_file():
        raise RuntimeError("Blender did not complete the requested export")


if __name__ == "__main__":
    os.umask(0o077)
    main()


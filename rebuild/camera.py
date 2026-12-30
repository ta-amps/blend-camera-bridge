"""Convert a Reference Lab map to editable, frame-addressed Atlas camera keyframes."""
from __future__ import annotations

import json
import math
import os
import re
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FORMAT = "atlas.rebuild/1"
# x, height, z, vertical field of view, suggested screen height of the car centre.
RIGS = {"high": (2.65, 4.7, 10.7, 38., .60), "front": (-3., .81, -5.55, 34., .535),
        "rear": (-3.48, 1.25, 4.95, 35., .535), "chase": (.42, .72, 5.92, 34., .53),
        "side": (-5.8, 1.48, .68, 38., .545)}
# A physical camera treatment and a light treatment. Stage defaults keep each
# world's own materials, sky, exposure, reflections and car livery.
STYLES = {
    "cinematic": dict(gain=.84, distance=1., rise=0., grade=1, shutter=.48, diffusion=.76),
    "kinetic": dict(gain=1.2, distance=.94, rise=-.16, grade=2, shutter=.68, diffusion=.28),
    "survey": dict(gain=.48, distance=1.28, rise=2., grade=0, shutter=.29, diffusion=.87),
}
AXES = ("pan", "tilt", "roll", "zoom")
ZERO = [0.] * 8


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def worlds():
    return load(HERE / "scenes.json")


def number(x, label, lo=-1e6, hi=1e6):
    if type(x) not in (int, float) or not math.isfinite(x) or not lo <= x <= hi:
        raise ValueError(f"{label} must be a finite number in [{lo}, {hi}].")
    return x


def integer(x, label, lo=0, hi=1_000_000):
    if type(x) is not int or not lo <= x <= hi:
        raise ValueError(f"{label} must be an integer in [{lo}, {hi}].")
    return x


def vector(values, label="view"):
    if not isinstance(values, list) or len(values) != 8:
        raise ValueError(f"{label} needs [x,y,z,lookX,lookY,lookZ,fov,roll].")
    return [number(x, label, -150, 150) for x in values]


def safe_view(v):
    x, y, z, lx, ly, lz, fov, roll = vector(v)
    if (y < .18 or y > 40 or not 16 <= fov <= 100 or abs(roll) > .65
            or math.hypot(x-lx, z-lz) < .25 or math.hypot(x, z, y-.67) < 2.8):
        raise ValueError(f"Unsafe camera {v}. Check height, aim, distance, lens and roll.")
    return v


def rate(source):
    return Fraction(source["fps"]).limit_denominator(10000)


def clock(source):
    """One presentation time per frame, followed by the exclusive end."""
    n = integer(source["frameCount"], "frameCount", 1)
    number(source["fps"], "fps", .1, 240)
    duration = number(source["duration"], "duration", 1e-6, 1e6)
    for key in ("width", "height"):
        integer(source[key], key, 1, 65535)
    if source.get("frameTimes") is not None:
        pts = source["frameTimes"]
        if not isinstance(pts, list) or len(pts) != n:
            raise ValueError("source.frameTimes must have exactly one time per frame.")
        times = [number(t, "frameTimes", 0., duration) for t in pts] + [duration]
        if times[0] or any(round(b*1e6) <= round(a*1e6) for a, b in zip(times, times[1:])):
            raise ValueError("Frame times must start at zero and increase through duration.")
        return times
    if source.get("variableFrameRate") or source.get("adjustedTimestamps"):
        raise ValueError("Run the current analyzer again. Exact timing needs source.frameTimes.")
    fps = float(rate(source))
    if abs(n / fps - duration) > 2e-6:
        raise ValueError("Duration disagrees with frame count and fps. Reanalyze with frameTimes.")
    return [i / fps for i in range(n + 1)]


def validate(source, shots, times, *, planned=False):
    n, first = source["frameCount"], 0
    if not isinstance(shots, list) or not shots:
        raise ValueError("No shots to rebuild.")
    for i, s in enumerate(shots):
        if integer(s["index"], "index") != i or integer(s["startFrame"], "startFrame") != first:
            raise ValueError("Shots must have consecutive indices and contiguous frame ranges.")
        end = integer(s["endFrame"], "endFrame", first + 1, n)
        for field, expected in [("start", times[first]), ("end", times[end])]:
            if abs(number(s[field], field) - expected) > 2e-6:
                raise ValueError(f"Shot {i}: {field} disagrees with its frame time.")
        for axis in "xy":
            number(s["composition"][axis], "composition", 0, 1)
        number(s["motion"]["confidence"], "confidence", 0, 1)
        keys = s["keys" if planned else "samples"]
        last = first-1
        if not keys or keys[0]["frame"] != first or keys[-1]["frame"] != end-1:
            raise ValueError(f"Shot {i}: include the first and last displayed frame in the path.")
        for k in keys:
            last = integer(k["frame"], "key frame", last+1, end-1)
            if abs(number(k["t"], "sample time") - times[last]) > 2e-6:
                raise ValueError(f"Shot {i}: sample time disagrees at frame {last}.")
            if planned:
                safe_view(k["view"])
            else:
                for axis in AXES:
                    number(k[axis], axis, 1e-6 if axis == "zoom" else -1e6)
        if planned and s["rig"] not in RIGS:
            raise ValueError(f"Shot {i}: unrecognized rig.")
        previous = first-1
        for v in s.get("views", []):
            previous = integer(v["frame"], "view frame", previous+1, end-1)
            if abs(number(v.get("t", times[previous]), "view time")-times[previous]) > 2e-6:
                raise ValueError(f"Shot {i}: comparison timestamp disagrees with frame {previous}.")
            if not re.fullmatch(r"frames/shot-\d+-f\d+\.jpg", v["file"]):
                raise ValueError("Only local analyzer thumbnail paths are supported.")
        first = end
    if first != n:
        raise ValueError("Shot map ends before the final frame.")


def bounded(x, size):
    return size * math.tanh(x/size)


def rig_for(s, previous):
    """A shot suggestion, manually replaceable. 2D motion cannot identify a rig."""
    m = s["motion"]
    i = s["index"]
    values = {k: number(m[k], k) for k in AXES}
    turns = abs(values["pan"])
    if i == 0:
        pick = "high"
    elif turns > .28:
        pick = "chase"
    elif values["zoom"] < .90 and values["roll"] > 0:
        pick = "front"
    elif values["roll"] < -.12:
        pick = "rear"
    elif turns > .11:
        pick = "side"
    else:
        pick = ("chase", "front", "rear", "high", "side")[i % 5]
    choices = list(RIGS)
    if pick == previous:
        pick = choices[(choices.index(pick) + 1) % len(choices)]
    return pick


def settings(overrides, n):
    if not isinstance(overrides, dict) or set(overrides) - {"all", "shots"}:
        raise ValueError("Override file accepts all and shots.")
    shots = overrides.get("shots", {})
    if not isinstance(shots, dict) or set(shots) - {str(i) for i in range(n)}:
        raise ValueError("Unknown shot in overrides. Keys are zero-based indices.")
    for item in [overrides.get("all", {}), *shots.values()]:
        if not isinstance(item, dict) or set(item) - {"rig", "offset", "to", "motionGain"}:
            raise ValueError("Choose rig, offset, to or motionGain in each override.")
        if item.get("rig", "auto") not in ("auto", *RIGS):
            raise ValueError("Unknown rig in overrides.")
        for k in ("offset", "to"):
            if k in item:
                vector(item[k], k)
        number(item.get("motionGain", 1.), "motionGain", 0., 2.)
    return overrides.get("all", {}), shots


def rig_view(rig, sample, comp, strength, aspect, style):
    """Turn apparent motion into a bounded orbit, dolly, bank and screen aim."""
    base_x, base_y, base_z, focal, fy = RIGS[rig]
    pan = bounded(sample["pan"] * strength, .36)
    tilt = bounded(sample["tilt"] * strength, .24)
    roll = -bounded(sample["roll"] * strength, .20)  # Three rotates around local +Z
    mag = math.exp(bounded(math.log(sample["zoom"]) * strength, .38))
    # Split apparent magnification between real travel and the lens. The
    # horizontal fit also leaves space beside the car for portrait crops.
    factor = max(1., (16/9)/aspect)
    lens = math.tan(math.radians(focal/2)) * factor**.65 / mag**.4
    fov = math.degrees(2*math.atan(min(lens, math.tan(math.radians(47)))))
    lens = math.tan(math.radians(.5*fov))
    reach = max(1., factor*math.tan(math.radians(focal/2)) / lens / mag**.4)
    d = style["distance"] * reach / mag**.6
    a = math.atan2(base_x, base_z) + pan * .76
    radius = math.hypot(base_x, base_z) * d
    x, z = radius * math.sin(a), radius * math.cos(a)
    y = max(.36, .67 + (base_y-.67+style["rise"]) * d - tilt * min(2.8, radius*.36))
    # Right/up are the tangent-plane basis for the car-facing direction.
    dist = math.hypot(radius, y-.67)
    right = (z/radius, 0, -x/radius)
    up = (-x*(y-.67)/radius/dist, radius/dist, -z*(y-.67)/radius/dist)
    sx = bounded((comp["x"]-.5)*.58 - pan*.32, .105)
    sy = bounded(fy-.5 + (comp["y"]-.5)*.42 - tilt*.36, .13)
    dx, dy = -2*dist*lens*aspect*sx, 2*dist*lens*sy
    aim = [base + r*dx + u*dy for base, r, u in zip((0, .67, 0), right, up)]
    return [x, y, z, *aim, fov, roll]


def plan_shots(shots, aspect, style, default, overrides):
    common, local = settings(overrides, len(shots))
    result = []
    for s in shots:
        custom = local.get(str(s["index"]), {})
        rig = custom.get("rig", common.get("rig", default))
        if rig == "auto":
            rig = rig_for(s, result[-1]["rig"] if result else None)
        strength = min(1, s["motion"]["confidence"]/.55) * STYLES[style]["gain"]
        strength *= custom.get("motionGain", common.get("motionGain", 1.))
        row = {k: s[k] for k in ("index", "startFrame", "endFrame", "start", "end",
                                   "motion", "composition", "views") if k in s}
        row.update(rig=rig, keys=[])
        for p in s["samples"]:
            view = rig_view(rig, p, s["composition"], strength, aspect, STYLES[style])
            span = s["samples"][-1]["t"] - s["start"]
            u = (p["t"]-s["start"]) / span if span else 0
            for rule in (common, custom):
                offset = rule.get("offset", ZERO)
                to = rule.get("to", offset)
                view = [v + a + (b-a)*u for v, a, b in zip(view, offset, to)]
            row["keys"].append(dict(frame=p["frame"], t=p["t"],
                                    view=safe_view([round(v, 7) for v in view])))
        result.append(row)
    return result


def prepare(args):
    raw = load(args.input)
    if not isinstance(raw, dict):
        raise ValueError("Expected a JSON shot map or camera plan.")
    planned = raw.get("format") == FORMAT
    if not planned and raw.get("schemaVersion") != 1:
        raise ValueError("Use an analyzer v1 map or atlas.rebuild/1 plan.")
    source = raw["source"]
    times = clock(source)
    validate(source, raw["shots"], times, planned=planned)
    options = raw["render"].copy() if planned else {}
    for k, default in dict(world="alpine", style="cinematic", height=540, samples=2, start=0.).items():
        incoming = getattr(args, k)
        options[k] = options.get(k, default) if incoming is None else incoming
    w = options["world"]
    if w not in worlds() or options["style"] not in STYLES:
        raise ValueError("Choose a known Atlas world and camera style.")
    ep = worlds()[w]
    duration = ep["duration"]
    if number(options["start"], "start", 0., duration) + times[-1] > duration + 2e-6:
        raise ValueError(f"Choose a shorter excerpt or earlier start. {w} spans {duration:g} seconds.")
    h = integer(options["height"], "height", 64, 4096)
    aspect = source["width"] / source["height"]
    width = 2*round(h*aspect/2)
    if h % 2 or not 64 <= width <= 4096 or width*h > 8_847_360:
        raise ValueError("Choose an even height with both dimensions in 64–4096 and ≤8.85 MP.")
    options["width"] = width
    integer(options["samples"], "samples", 1, 12)
    if planned:
        if args.offsets or args.rig or (args.style and args.style != raw["render"]["style"]):
            raise ValueError("A plan has baked keys. Change style, offsets or rig on the original map.")
        shots = raw["shots"]
        analysis = (args.input.parent / raw["analysis"]).resolve()
    else:
        analysis = args.input.resolve()
        overrides = load(args.offsets) if args.offsets else {}
        shots = plan_shots(raw["shots"], aspect, options["style"], args.rig or "auto", overrides)
    return dict(format=FORMAT, source=source, render=options,
                analysis=os.path.relpath(analysis, args.out.resolve()), shots=shots)


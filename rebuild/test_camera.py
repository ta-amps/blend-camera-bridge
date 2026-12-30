"""Deterministic tests for shot-map validation, VFR timing, and bounded camera planning."""
from __future__ import annotations

import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import camera as cam


def synthetic_vfr_map():
    times = [0.0, 0.04, 0.12, 0.16, 0.185, 0.225]
    shots = []
    moves = [
        (0.18, 0.04, 0.05, 1.12),
        (-0.34, -0.06, -0.16, 0.86),
        (0.05, 0.02, 0.0, 1.04),
    ]
    for j, ((a, b), (pan, tilt, roll, zoom)) in enumerate(zip([(0, 2), (2, 3), (3, 5)], moves)):
        samples = []
        for idx in sorted({a, b - 1}):
            u = 0.0 if idx == a else 1.0
            samples.append(dict(
                frame=idx,
                t=times[idx],
                pan=pan * u,
                tilt=tilt * u,
                roll=roll * u,
                zoom=zoom ** u,
            ))
        shots.append(dict(
            index=j,
            startFrame=a,
            endFrame=b,
            start=times[a],
            end=times[b],
            motion=dict(confidence=0.82, pan=pan, tilt=tilt, roll=roll, zoom=zoom),
            composition=dict(x=0.54, y=0.46),
            samples=samples,
            views=[],
        ))
    return dict(
        schemaVersion=1,
        source=dict(
            name="portrait.mkv",
            frameCount=5,
            fps=25.0,
            width=1080,
            height=1920,
            duration=0.225,
            variableFrameRate=True,
            frameTimes=times[:-1],
        ),
        shots=shots,
    )


class CameraPlannerTest(unittest.TestCase):
    def test_vfr_clock_and_plan_generation(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            src = root / "analysis.json"
            src.write_text(json.dumps(synthetic_vfr_map()), encoding="utf-8")
            args = SimpleNamespace(
                input=src,
                out=root / "plan_out",
                world="alpine",
                style="cinematic",
                rig="auto",
                offsets=None,
                height=540,
                samples=2,
                start=4.0,
            )
            plan = cam.prepare(args)
            self.assertEqual(plan["format"], cam.FORMAT)
            self.assertEqual(plan["render"]["width"], 304)
            self.assertEqual(plan["render"]["height"], 540)
            self.assertEqual(len(plan["shots"]), 3)
            # Adjacent auto-selected rigs never repeat back-to-back.
            rigs = [s["rig"] for s in plan["shots"]]
            self.assertTrue(all(a != b for a, b in zip(rigs, rigs[1:])))
            for s in plan["shots"]:
                for k in s["keys"]:
                    self.assertEqual(len(k["view"]), 8)
                    cam.safe_view(k["view"])

    def test_bounded_response_and_roll_sign_convention(self):
        sample = dict(pan=10.0, tilt=-10.0, roll=10.0, zoom=10.0)
        view = cam.rig_view("chase", sample, {"x": 0.5, "y": 0.5}, 1.0, 16 / 9, cam.STYLES["cinematic"])
        # Clockwise source roll maps to negative Three.js local +Z roll and stays within 0.20 rad.
        self.assertLess(view[7], 0.0)
        self.assertGreaterEqual(view[7], -0.20 - 1e-9)
        self.assertTrue(16.0 <= view[6] <= 100.0)
        cam.safe_view(view)

    def test_override_interpolation_and_validation(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            src = root / "analysis.json"
            ovr = root / "offsets.json"
            src.write_text(json.dumps(synthetic_vfr_map()), encoding="utf-8")
            ovr.write_text(json.dumps({
                "all": {"motionGain": 1.0},
                "shots": {"0": {"rig": "side", "offset": [0, 0.2, 0, 0, 0, 0, 2.0, 0], "to": [0, 0.6, 0, 0, 0, 0, 4.0, 0]}},
            }), encoding="utf-8")
            base_args = SimpleNamespace(
                input=src, out=root / "out0", world="ocean", style="survey",
                rig="side", offsets=None, height=360, samples=1, start=0.0,
            )
            base_plan = cam.prepare(base_args)
            args = SimpleNamespace(
                input=src, out=root / "out", world="ocean", style="survey",
                rig="auto", offsets=ovr, height=360, samples=1, start=0.0,
            )
            plan = cam.prepare(args)
            self.assertEqual(plan["shots"][0]["rig"], "side")
            k0, k1 = plan["shots"][0]["keys"]
            b0, b1 = base_plan["shots"][0]["keys"]
            self.assertAlmostEqual(k0["view"][1] - b0["view"][1], 0.2, places=5)
            self.assertAlmostEqual(k1["view"][1] - b1["view"][1], 0.6, places=5)
            self.assertAlmostEqual(k1["view"][6] - b1["view"][6], 4.0, places=5)

    def test_rejects_vfr_without_frame_times_and_unsafe_camera(self):
        bad = synthetic_vfr_map()
        bad["source"].pop("frameTimes")
        with self.assertRaises(ValueError):
            cam.clock(bad["source"])
        with self.assertRaises(ValueError):
            cam.safe_view([0.0, 0.05, 3.0, 0.0, 0.6, 0.0, 35.0, 0.0])  # height < 0.18 m
        with self.assertRaises(ValueError):
            cam.safe_view([0.0, 2.0, 1.0, 0.0, 0.6, 0.0, 35.0, 0.0])  # distance < 2.8 m


if __name__ == "__main__":
    unittest.main(verbosity=2)

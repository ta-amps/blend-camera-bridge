#!/usr/bin/env python3
"""Compare two existing JSON files at zero-frame tolerance, after video analysis."""
import argparse
import json
import math
from pathlib import Path


def compare(analysis, qc):
    src = analysis["source"]
    if src["frameCount"] != qc["frames"] or not math.isclose(src["fps"],qc["fps"],abs_tol=.001):
        raise ValueError("Different video lengths or frame rates. Check both files.")
    shots = analysis["shots"]
    if not shots or shots[0]["startFrame"] or shots[-1]["endFrame"] != src["frameCount"]:
        raise ValueError("The shot list does not cover the whole video.")
    if any(a["endFrame"] != b["startFrame"] for a,b in zip(shots,shots[1:])):
        raise ValueError("Shot boundaries overlap or leave a gap.")
    predicted = [s["startFrame"] for s in shots[1:]]
    annotated = [c["frame"] for c in qc["cut_checks"]]
    for values in (predicted,annotated):
        if sorted(set(values)) != values or any(i<=0 or i>=src["frameCount"] for i in values):
            raise ValueError("Invalid or duplicate frame numbers.")
    found, known = set(predicted), set(annotated)
    hits = len(found & known)
    precision = hits/len(found) if found else float(not known)
    recall = hits/len(known) if known else 1.
    f1 = 2*hits/(len(found)+len(known)) if found or known else 1.
    return dict(source=src["name"],frames=src["frameCount"],toleranceFrames=0,
                detected=predicted,annotated=annotated,exact=hits,
                missed=sorted(known-found),unexpected=sorted(found-known),
                precision=round(precision,6),recall=round(recall,6),f1=round(f1,6))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("analysis",type=Path,help="Completed analysis.json")
    parser.add_argument("qc",type=Path,help="Independent QC with frame numbers in cut_checks")
    args = parser.parse_args()
    try:
        result = compare(json.loads(args.analysis.read_text(encoding="utf-8")),
                         json.loads(args.qc.read_text(encoding="utf-8")))
    except (ValueError,KeyError,TypeError,OSError) as error:
        parser.exit(1,f"Could not score these files. {error}\n")
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    main()

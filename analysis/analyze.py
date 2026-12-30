#!/usr/bin/env python3
"""Build a local shot map from a video. No audio, network or hardware acceleration."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass

for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
            "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[key] = "1"
import cv2 as cv
import numpy as np

cv.setNumThreads(1)
cv.ocl.setUseOpenCL(False)

AXES = ("pan", "tilt", "roll", "zoom")


def ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        exe = shutil.which("ffmpeg")
        if not exe:
            raise RuntimeError("Install imageio-ffmpeg or add FFmpeg to PATH.")
        return exe


@dataclass(slots=True)
class Step:
    change: float = 0.
    bridge: float = 0.
    hist: float = 0.
    correlation: float = 1.
    confidence: float = 0.
    delta: tuple = (0., 0., 0., 0.)  # pan, tilt, roll, log zoom
    offset: int = -1
    size: int = 0
    t: float = 0.
    relative: float = 0.
    dark_candidate: bool = False


def track_points(gray):
    """Strongest corner per cell. A busy foreground should not own every track."""
    h, w = gray.shape
    if min(h, w) < 24:
        return None
    nx, ny = max(4, round(13*w/max(w,h))), max(4, round(13*h/max(w,h)))
    dx, dy = (w-8)//nx, (h-8)//ny
    x0, y0 = (w-nx*dx)//2, (h-ny*dy)//2
    response = cv.cornerMinEigenVal(gray, blockSize=3)
    cells = response[y0:y0+ny*dy, x0:x0+nx*dx].reshape(ny,dy,nx,dx)
    cells = cells.transpose(0,2,1,3).reshape(ny*nx,-1)
    offsets = cells.argmax(axis=1)
    strengths = cells[np.arange(len(offsets)), offsets]
    ids, = np.nonzero(strengths > max(1e-6, float(strengths.max())*.0008))
    if len(ids) < 6:
        return None
    px = (ids % nx)*dx + offsets[ids] % dx + x0
    py = (ids // nx)*dy + offsets[ids] // dx + y0
    return np.column_stack((px,py)).astype(np.float32)


def estimate(previous, current, step):
    """Fit a similarity transform to mutually consistent sparse optical flow."""
    if previous.shape != current.shape:
        return
    p = track_points(previous)
    if p is None:
        return
    h, w = previous.shape
    unit = max(w,h) / 320
    lk = dict(winSize=(15,15), maxLevel=2,
              criteria=(cv.TERM_CRITERIA_COUNT | cv.TERM_CRITERIA_EPS, 14, .015))
    q, okay, err = cv.calcOpticalFlowPyrLK(previous, current, p, None, **lk)
    back, reverse, _ = cv.calcOpticalFlowPyrLK(current, previous, q, None, **lk)
    valid = ((okay[:,0] * reverse[:,0] > 0) & (err[:,0] < 32)
             & (np.sum((back-p)**2,axis=1) < max(.9,1.25*unit)**2)
             & (q[:,0] >= 0) & (q[:,0] < w) & (q[:,1] >= 0) & (q[:,1] < h))
    if valid.sum() < 6:
        return
    matrix, inlier = cv.estimateAffinePartial2D(
        p[valid], q[valid], method=cv.RANSAC, ransacReprojThreshold=max(.9,1.35*unit),
        maxIters=160, confidence=.995, refineIters=6)
    if matrix is None or not np.isfinite(matrix).all():
        return
    supports = p[valid][inlier[:,0] > 0]
    if len(supports) < max(6,len(p)*.13):
        return
    area = cv.contourArea(cv.convexHull(supports)) / (w*h)
    if area < .025:
        return
    confidence = len(supports)/max(len(p),18) * min(1., math.sqrt(area/.40))
    # Angles are clockwise in the raster. Invert image motion for the camera.
    a, b = matrix[0,0], matrix[1,0]
    scale, roll = math.hypot(a,b), -math.atan2(b,a)
    center = np.array([(w-1)*.5,(h-1)*.5])
    shift = center - matrix[:,:2] @ center - matrix[:,2]
    pan, tilt = shift / (w,h)
    if not (.75 < scale < 1.35 and abs(roll) < .35 and max(abs(pan),abs(tilt)) < .35):
        return
    step.confidence = confidence
    if confidence >= .10:
        step.delta = (float(pan),float(tilt),roll,math.log(scale))


def temporal_steps(frames, spool, progress=False):
    """Keep two small rasters resident. JPEG candidates live in a temporary file."""
    prev = before = last_gray = last_hist = None
    last_update = time.monotonic()
    for i, frame in enumerate(frames):
        if progress and (not i or time.monotonic()-last_update >= 15.):
            print(f"Processing frame {i+1:,}…",file=sys.stderr,flush=True)
            last_update = time.monotonic()
        step = Step()
        h, w = frame.shape[:2]
        gray = cv.cvtColor(frame, cv.COLOR_BGR2GRAY)
        small = cv.resize(frame, (max(8,round(104*w/max(w,h))), max(8,round(104*h/max(w,h)))),
                          interpolation=cv.INTER_AREA)
        hist = cv.calcHist([small],[0,1,2],None,[8]*3,[0,256]*3)
        hist /= hist.sum()
        if prev is not None and prev.shape == small.shape:
            step.change = sum(cv.mean(cv.absdiff(prev,small))[:3])/3
            step.hist = cv.compareHist(last_hist,hist,cv.HISTCMP_BHATTACHARYYA)
            step.correlation = float(cv.matchTemplate(small,prev,cv.TM_CCOEFF_NORMED)[0,0])
            if before is not None and before.shape == small.shape:
                step.bridge = sum(cv.mean(cv.absdiff(before,small))[:3])/3
            if not np.array_equal(gray,last_gray):
                estimate(last_gray, gray, step)
            elif gray.std() > 2:
                step.confidence = 1.
            if 2.5 <= step.change < 7 and step.correlation < .38 and step.confidence < .2:
                step.dark_candidate = sum(cv.mean(prev)[:3])+sum(cv.mean(small)[:3]) < 6*48
        elif prev is not None:
            step.change, step.bridge, step.hist, step.correlation = 255.,255.,1.,0.
        # Save enough candidates for every detected shot, including brief inserts.
        if i % 4 == 0 or step.change >= 7 or step.dark_candidate:
            ok, jpg = cv.imencode(".jpg", frame,[cv.IMWRITE_JPEG_QUALITY,89])
            if not ok:
                raise RuntimeError(f"Could not encode thumbnail for frame {i}.")
            step.offset, step.size = spool.tell(), spool.write(jpg)
        yield step
        before, prev, last_gray, last_hist = prev, small, gray, hist


def frame_stream(pipe):
    """FFmpeg writes one PPM per decoded video frame, in presentation order."""
    while True:
        header = pipe.readline()
        if not header:
            return
        if header.strip() != b'P6':
            raise RuntimeError("Expected a PPM frame from FFmpeg.")
        w,h = map(int, pipe.readline().split())
        if pipe.readline().strip() != b'255' or not 0 < w*h <= 1024*1024:
            raise RuntimeError("Unexpected frame geometry from FFmpeg.")
        raw = pipe.read(3*w*h)
        if len(raw) != 3*w*h:
            raise RuntimeError("FFmpeg stopped during a frame.")
        yield cv.cvtColor(np.frombuffer(raw,np.uint8).reshape(h,w,3),cv.COLOR_RGB2BGR)


def read_timing(log, steps):
    """Use integer presentation timestamps, including VFR, independent of audio."""
    log.seek(0)
    tick = fps = last_duration = None
    width = height = first_time = None
    seen = 0
    time_re = re.compile(rb'config in time_base: (\d+)/(\d+), frame_rate: (\d+)/(\d+)')
    pts_re = re.compile(rb'\bn:\s*\d+\s+pts:\s*(-?\d+)\s+pts_time:')
    for line in log:
        if b'Parsed_showinfo' not in line:
            continue
        m = time_re.search(line)
        if m:
            n, d, a, b = map(int,m.groups())
            tick = n / d if d else None
            fps = a / b if a and b else fps
            continue
        pts = pts_re.search(line)
        if pts and tick:
            if seen >= len(steps):
                raise RuntimeError("More timestamps than decoded frames.")
            ts = int(pts[1])*tick
            if not seen:
                width,height = map(int,re.search(rb'\bs:(\d+)x(\d+)',line).groups())
                first_time = ts
            steps[seen].t = ts-first_time
            duration = re.search(rb'\bduration:\s*(\d+)',line)
            last_duration = int(duration[1])*tick if duration else None
            seen += 1
    if not steps or seen != len(steps):
        raise RuntimeError(f"Decoded {len(steps)} frames and {seen} timestamps. Check FFmpeg.")
    gaps = [b.t-a.t for a,b in zip(steps,steps[1:])]
    positive = [x for x in gaps if x>0]
    typical = statistics.median(positive) if positive else 1. / (fps or 30.)
    adjusted = 0
    for i in range(1,seen):
        if steps[i].t <= steps[i-1].t:
            steps[i].t = steps[i-1].t+typical
            adjusted += 1
    duration = steps[-1].t + (last_duration or typical)
    timing = dict(width=width, height=height, fps=round(fps or 1./typical,8),
                frameCount=seen, duration=round(duration,9),
                variableFrameRate=any(abs(gap-typical)>max(.0011,typical*.025) for gap in gaps),
                adjustedTimestamps=adjusted)
    if (timing["variableFrameRate"] or adjusted or
        abs(duration - seen/timing["fps"])>1.e-6 or
        any(abs(step.t-i/timing["fps"])>1.e-6 for i,step in enumerate(steps))):
        # Even a nominally constant movie can have millisecond PTS rounding.
        timing["frameTimes"]=[round(step.t,9) for step in steps]
    return timing


def decode(video, spool, side=320, progress=False):
    scale = (f"scale=w='min({side},iw)':h='min({side},ih)'"
             ":force_original_aspect_ratio=decrease:flags=area")
    cmd = [ffmpeg(),"-hide_banner","-nostdin","-nostats","-loglevel","info","-xerror",
           "-threads","1","-filter_threads","1","-protocol_whitelist","file,pipe",
           "-hwaccel","none","-an","-sn","-dn","-i",str(video.resolve()),
           "-map","0:V:0","-an","-sn","-dn","-vf",f"showinfo=checksum=0,{scale}",
           "-threads","1","-fps_mode","passthrough","-c:v","ppm","-pix_fmt","rgb24",
           "-f","image2pipe","pipe:1"]
    with tempfile.TemporaryFile() as log, subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=log) as proc:
        try:
            steps = list(temporal_steps(frame_stream(proc.stdout),spool,progress))
        except BaseException:
            proc.kill()
            raise
        if proc.wait():
            log.seek(max(0, log.tell()-1400))
            raise RuntimeError("Video decode failed. " + log.read().decode(errors="replace").strip())
        return read_timing(log,steps),steps


def detect_cuts(steps):
    """Adaptive abrupt transitions. A one-frame flash returning to the prior view is ignored."""
    cuts = []
    changes = [s.change for s in steps]
    flashes = set()
    for i in range(2,len(steps)):
        a,b = changes[i-1:i+1]
        if min(a,b) >= 2.5 and steps[i].bridge < min(a,b)*.32:
            flashes.update((i-1,i))
    for i in range(1,len(steps)):
        s = steps[i]
        around = changes[max(1,i-6):i] + changes[i+1:i+7]
        baseline = statistics.median(around) if around else 0.
        s.relative = s.change / max(.6 if s.dark_candidate else 2.,baseline)
        if i in flashes:
            continue
        if s.change < 7:
            if s.dark_candidate and s.relative >= 4.:
                cuts.append(i)
            continue
        distinct = s.hist > .20 or s.correlation < .72
        abrupt = s.relative >= 2.7 and s.change > baseline+6.
        very_different = s.change > 32 and s.relative >= 1.85 and s.hist > .45
        # A match cut may preserve color and broad composition. Look for a
        # local loss of structure and tracking between two stable passages.
        if not distinct and abrupt and s.confidence < .1:
            adjoining = steps[max(1,i-4):i] + steps[i+1:i+5]
            if len(adjoining) >= 4:
                stable = statistics.median(n.confidence for n in adjoining) > .3
                residual = statistics.median(1.-n.correlation for n in adjoining)
                distinct = stable and 1.-s.correlation > max(.08,4.*residual)
        # Motion blur and lens zoom can change nearly every pixel without an edit.
        if distinct and (abrupt or very_different) and s.confidence < .45:
            cuts.append(i)
    return cuts


def centroid(weight):
    m = cv.moments(weight.astype(np.float32))
    h,w = weight.shape
    if m['m00'] <= 1e-5:
        return .5,.5
    return ((m['m10']/m['m00']+.5)/w, (m['m01']/m['m00']+.5)/h)


def visual_cues(views):
    """Estimate visual weight, lighting and five dominant swatches from sampled frames."""
    colors, cues = [], []
    for bgr in views:
        h,w = bgr.shape[:2]
        rgb = cv.resize(bgr[:,:,::-1],(max(6,round(100*w/max(w,h))),
                                      max(6,round(100*h/max(w,h)))),interpolation=cv.INTER_AREA)
        colors.append(rgb[::2,::2].reshape(-1,3))
        lum = (rgb @ np.array([.2126,.7152,.0722],np.float32))/255.
        contrast = lum.std()
        # Combine local edge strength and a wider luminance neighbourhood.
        gx = cv.Sobel(lum,cv.CV_32F,1,0)
        gy = cv.Sobel(lum,cv.CV_32F,0,1)
        energy = cv.magnitude(gx,gy) + 2*cv.absdiff(lum,cv.GaussianBlur(lum,(0,0),3.))
        x,y = centroid(energy)
        kx,ky = centroid(np.maximum(lum-lum.mean(),0.)**2)
        cues.append([float(lum.mean()),float(contrast),kx,ky,x,y])
    pixels = np.vstack(colors).astype(np.float32)
    cv.setRNGSeed(112)
    _,labels,centers = cv.kmeans(pixels,5,None,
        (cv.TERM_CRITERIA_EPS|cv.TERM_CRITERIA_COUNT,15,.6),1,cv.KMEANS_PP_CENTERS)
    order = np.argsort(-np.bincount(labels[:,0],minlength=5),kind='stable')
    palette = ['#%02x%02x%02x'%tuple(np.clip(centers[i].round(),0,255).astype(int)) for i in order]
    mean,contrast,kx,ky,x,y = [round(float(v),5) for v in np.mean(cues,axis=0)]
    return palette,dict(mean=mean,contrast=contrast,keyX=kx,keyY=ky),dict(x=x,y=y)


def axes(position):
    pan,tilt,roll,logzoom = map(float,position)
    return dict(zip(AXES, [round(x,7) for x in (pan,tilt,roll,math.exp(max(-9.,min(9.,logzoom))))]))


def path(steps, first, end):
    """Exclude each edit boundary from both shots. Samples retain in-shot reversals."""
    samples = []
    position = np.zeros(4)
    total_confidence = 0.
    last = -1e6
    for frame in range(first,end):
        s = steps[frame]
        if frame != first:
            position += s.delta
            total_confidence += s.confidence
        if s.t-last >= .1-1e-8 or frame == end-1:
            samples.append(dict(frame=frame,t=round(s.t,9),**axes(position)))
            last = s.t
    confidence = total_confidence/max(1,end-first-1)
    motion = dict(confidence=round(confidence,5),**axes(position))
    # Conservatively damp weak fits and cap the suggestion, preserving raw readings.
    strength = min(1., confidence/.55)
    low, high = (-.35,-.25,-.21,math.log(.72)),(.35,.25,.21,math.log(1.48))
    camera = axes(np.clip(position*strength,low,high))
    return motion,camera,samples


def choose_views(steps, first, end, spool, folder, number):
    available = [i for i in range(first,end) if steps[i].size]
    if not available:
        raise RuntimeError(f"No image retained for shot starting at {first}.")
    # Choose early, central and late frames without ever sampling across a cut.
    frames = sorted({min(available,key=lambda i:abs(i-first-(end-first-1)*u)) for u in (.08,.5,.92)})
    views, images = [], []
    for frame in frames:
        s = steps[frame]
        spool.seek(s.offset)
        encoded = spool.read(s.size)
        name = f'frames/shot-{number+1:04d}-f{frame:07d}.jpg'
        (folder/name).write_bytes(encoded)
        views.append(dict(frame=frame,t=round(s.t,9),file=name))
        images.append(cv.imdecode(np.frombuffer(encoded,np.uint8),cv.IMREAD_COLOR))
    return views,visual_cues(images)


def build_analysis(video,folder,side=320,progress=False):
    video,folder = Path(video),Path(folder)
    if not video.is_file():
        raise RuntimeError(f"Select a local video file. Could not read {video}.")
    if not 128 <= side <= 640:
        raise ValueError("The analysis size must be 128 to 640 pixels.")
    cv.setRNGSeed(112)
    with tempfile.TemporaryFile() as spool:
        info,steps = decode(video,spool,side,progress)
        cuts = detect_cuts(steps)
        bounds = [0,*cuts,len(steps)]
        (folder/'frames').mkdir(parents=True,exist_ok=True)
        shots = []
        for i,(a,b) in enumerate(zip(bounds,bounds[1:])):
            start = round(steps[a].t,9)
            end = round(steps[b].t,9) if b < len(steps) else info['duration']
            views,(palette,light,composition) = choose_views(steps,a,b,spool,folder,i)
            motion,camera,samples = path(steps,a,b)
            cut = None if not a else dict(change=round(steps[a].change/255.,5),
                                           relative=round(steps[a].relative,3))
            shots.append(dict(index=i,startFrame=a,endFrame=b,start=start,end=end,
                              duration=round(end-start,9),thumbnail=views[len(views)//2]['file'],
                              views=views,cut=cut,palette=palette,light=light,composition=composition,
                              motion=motion,camera=camera,samples=samples))
    return dict(schemaVersion=1,source=dict(name=video.name,**info),shots=shots,
                settings=dict(maxSide=side,sampleRate=10,videoOnly=True))


def analyze(video,folder,side=320,progress=False):
    if __package__:
        from .report import render_html
    else:
        from report import render_html
    folder = Path(folder)
    data = build_analysis(video,folder,side,progress)
    report = render_html(data)
    (folder/'analysis.json').write_text(json.dumps(data,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    (folder/'index.html').write_text(report,encoding='utf-8')
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video",type=Path,help="Existing local video file")
    parser.add_argument("--out",type=Path,required=True,help="Directory for analysis.json, index.html and frames/")
    parser.add_argument("--size",type=int,default=320,help="Longest analysis side in pixels (128–640)")
    parser.add_argument("--quiet",action="store_true",help="Suppress processing progress on stderr")
    args = parser.parse_args()
    try:
        data = analyze(args.video,args.out,args.size,progress=not args.quiet)
    except (RuntimeError,OSError,ValueError,cv.error) as e:
        parser.exit(1,f"Analysis failed. {e}\n")
    source = data['source']
    print(f"{source['frameCount']} frames · {source['duration']:.3f} s · {len(data['shots'])} shots")
    print(args.out/'analysis.json')
    print(args.out/'index.html')


if __name__ == '__main__':
    main()

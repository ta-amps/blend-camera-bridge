"""Static local shot report. All media URLs point to thumbnails alongside this file."""
from html import escape
import math

STYLE = """
:root{color-scheme:dark;--ink:#f3f4f1;--soft:#a3b0b7;--rule:#344146;--mint:#a3e1c7;--bg:#11181b;--sky:#85c2ff}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);background:var(--bg);font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{width:min(1150px,92%);margin:auto;padding:2rem 0 4rem}
a{color:var(--mint);text-underline-offset:.24em}
header,.row,.heading,.groups,.legend{display:flex;justify-content:space-between;align-items:center;gap:.8rem;flex-wrap:wrap}
header{padding-bottom:2rem;border-bottom:1px solid var(--rule)}
.kicker,.meta,.tm,.metrics,.num,.cap,samp,summary{font:500 .81rem/1.5 ui-monospace,Menlo,monospace;font-variant-numeric:tabular-nums}
.kicker{color:var(--mint);letter-spacing:.12em;text-transform:uppercase}
h1,h2,h3,p,figure,ul{margin:0}
h1{font-size:clamp(2rem,5vw,4.2rem);line-height:1.06;letter-spacing:-.045em;overflow-wrap:anywhere;margin:2.3rem 0 .8rem}
h2{font-weight:600;font-size:1.22rem;letter-spacing:-.025em}
h3{font-weight:550;font-size:.95rem;margin-bottom:.55rem}
.meta,.cap,.tm,.legend,footer,.note{color:var(--soft)}
.groups{margin:2rem 0 .75rem}
.timeline{display:flex;height:3rem;gap:2px;overflow:auto}
.timeline a{display:flex;align-items:center;justify-content:center;container-type:inline-size;min-width:8px;overflow:hidden;background:#466961;color:#f0fff9;text-decoration:none;font-size:.75rem}
@container (max-width:16px){.timeline a span{display:none}}
.timeline a:nth-child(even){background:#34515c}
.timeline a:hover,.timeline a:focus-visible{background:var(--mint);color:var(--bg)}
.legend{font-size:.8rem;margin:.35rem 0 1.2rem}
details{max-width:78ch}
summary{color:var(--mint);cursor:pointer}
details p{font-size:.92rem;color:var(--soft);margin:.6rem 0}
article{border-top:1px solid var(--rule);padding:1.7rem 0 2.3rem;margin-top:1.6rem}
article:target{border-top-color:var(--mint)}
.heading{justify-content:flex-start;margin-bottom:1rem}
.num{font-size:1rem;color:var(--mint);padding-right:.8rem;border-right:1px solid var(--rule)}
.heading .tm{margin-left:auto}
.strip{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.65rem}
figure img{width:100%;display:block;background:black;object-fit:contain;max-height:25rem}
.cap{margin-top:.3rem;font-size:.75rem}
.cols{display:grid;grid-template-columns:1.3fr 1fr;gap:clamp(2rem,6vw,6rem);margin-top:1.5rem}
.trace{display:grid;grid-template-columns:3.9rem 1fr 5.6rem;gap:.6rem;align-items:center}
.trace svg{width:100%;height:27px}
.metrics{font-size:.82rem}
.trace span:last-child{text-align:right}
.numbers{display:grid;grid-template-columns:1fr 1fr;gap:.45rem 1rem}
.numbers span{display:flex;justify-content:space-between;gap:.35rem;flex-wrap:wrap}
.numbers b{color:var(--soft);font-weight:400}
.swatches{display:flex;gap:2px;margin-bottom:1.1rem}
.swatches div{flex:1}
.swatches i{display:block;height:2.2rem}
samp{display:block;color:var(--soft);font-size:.66rem;margin-top:.25rem}
.plan{border-left:2px solid var(--mint);padding-left:.9rem;margin-top:1.1rem;font-size:.93rem}
.plan b{font-weight:500;color:var(--mint);display:block}
.note,footer{font-size:.85rem;margin-top:.5rem}
footer{padding-top:1.2rem;border-top:1px solid var(--rule)}
@media(max-width:760px){.cols{grid-template-columns:1fr;gap:1.25rem}.heading .tm{margin-left:0}.strip{gap:.3rem}.cap{font-size:.68rem}.numbers{gap:.3rem .6rem}.metrics{font-size:.75rem}.trace{grid-template-columns:3rem 1fr 4.7rem}.timeline{height:2.3rem}}
"""


def clock(t):
    ms = round(t*1000)
    m, rest = divmod(ms,60000)
    return f'{m:02d}:{rest//1000:02d}.{rest%1000:03d}'


def describe(camera):
    moves = []
    for key,neg,pos in [('pan','left','right'),('tilt','up','down')]:
        value = camera[key]
        if abs(value) >= .008:
            moves.append(f'{key} {neg if value < 0 else pos} {abs(value):.1%}')
    roll = math.degrees(camera['roll'])
    if abs(roll) >= .4:
        direction = 'counterclockwise' if roll < 0 else 'clockwise'
        moves.append(f'roll {direction} {abs(roll):.1f}°')
    z = camera['zoom']
    if abs(z-1) >= .012:
        moves.append(f'{"pull back" if z < 1 else "push in"} to {z:.2f}×')
    return ' · '.join(moves).capitalize() if moves else 'Hold the framing'


def graph(shot,key,color):
    values = [s[key] for s in shot['samples']]
    a = shot['start']
    dur = max(shot['samples'][-1]['t']-a,.000001)
    neutral = 1. if key == 'zoom' else 0.
    lim = max(.02,max(abs(v-neutral) for v in values))
    points = ' '.join(f"{(s['t']-a)*320/dur:.2f},{14-(s[key]-neutral)*11/lim:.2f}" for s in shot['samples'])
    value = shot['motion'][key]
    label = (f'{value:.3f}×' if key=='zoom' else
             f'{math.degrees(value):+.1f}°' if key=='roll' else f'{value:+.1%}')
    return f"""<div class="trace metrics"><span>{key.title()}</span>
    <svg viewBox="0 0 320 28" preserveAspectRatio="none" aria-hidden="true">
    <path d="M0 14H320" stroke="#53636a" stroke-dasharray="3 4"/>
    <polyline points="{points}" vector-effect="non-scaling-stroke" stroke="{color}" stroke-width="1.6" fill="none"/></svg>
    <span>{label}</span></div>"""


def shot_html(shot):
    n = shot['index']+1
    light,comp,motion = shot['light'],shot['composition'],shot['motion']
    confidence = motion['confidence']
    if confidence < .25:
        fit = 'Few reliable tracks. Check for occlusion, parallax or a low-texture scene.'
    else:
        fit = 'The dotted line marks the starting view. Each plot scales independently.'
    gallery = ''.join(f"""<figure><a href="{v['file']}"><img loading="lazy" src="{v['file']}" alt="Shot {n}, frame {v['frame']}"></a>
           <figcaption class="cap">{clock(v['t'])} · f{v['frame']}</figcaption></figure>""" for v in shot['views'])
    palette = ''.join(f'<div><i style="background:{c}"></i><samp>{c}</samp></div>' for c in shot['palette'])
    lines = ''.join(graph(shot,k,c) for k,c in zip(('pan','tilt','roll','zoom'),
                       ('#a3e1c7','#85c2ff','#ffc592','#d6b7ff')))
    return f"""<article id="s{n}">
      <div class="heading"><span class="num">{n:02d}</span><h2>{clock(shot['start'])} – {clock(shot['end'])}</h2>
      <span class="tm">{shot['duration']:.3f} s · frames {shot['startFrame']}–{shot['endFrame']-1}</span></div>
      <div class="strip">{gallery}</div>
      <div class="cols"><section>
        <div class="row"><h3>Apparent camera motion</h3><span class="tm">{confidence:.0%} tracking confidence</span></div>
        {lines}<p class="note">{fit}</p>
        <p class="plan"><b>Suggested camera move</b>{describe(shot['camera'])}</p>
      </section><section><h3>Palette and framing</h3>
        <div class="swatches">{palette}</div>
        <div class="numbers metrics">
        <span><b>Mean luma</b>{light['mean']:.0%}</span><span><b>Contrast</b>{light['contrast']:.0%}</span>
        <span><b>Detail X</b>{comp['x']:.0%}</span><span><b>Detail Y</b>{comp['y']:.0%}</span>
        <span><b>Bright X</b>{light['keyX']:.0%}</span><span><b>Bright Y</b>{light['keyY']:.0%}</span>
        </div>
      </section></div></article>"""


def render_html(data):
    shots, src = data['shots'], data['source']
    name = escape(src['name'])
    ruler = ''.join(f"""<a href="#s{s['index']+1}" style="flex:{s['duration']:.6f} 0 0"
             aria-label="Shot {s['index']+1}" title="Shot {s['index']+1} · {clock(s['start'])}"><span>{s['index']+1}</span></a>"""
                    for s in shots)
    mode = 'variable frame rate' if src['variableFrameRate'] else 'constant frame rate'
    warning = (f"<p>Adjusted {src['adjustedTimestamps']} non-increasing timestamps using the median frame interval.</p>"
               if src['adjustedTimestamps'] else '')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'">
<title>{name} · Shot map</title><style>{STYLE}</style></head>
<body><main id="top"><header><div class="kicker">Reference Lab &nbsp; / &nbsp; Shot map</div>
<a href="analysis.json">Analysis JSON</a></header>
<h1>{name}</h1>
<div class="meta">{src['width']} × {src['height']} · {src['fps']:.3f} fps · {mode} · {src['frameCount']:,} frames · {src['duration']:.3f} seconds</div>
<div class="groups"><h2>{len(shots)} shot{'s' if len(shots)!=1 else ''}</h2><span class="tm">{len(shots)-1} detected hard cuts</span></div>
<nav class="timeline" aria-label="Jump to a shot">{ruler}</nav>
<div class="legend"><span>00:00.000</span><span>{clock(src['duration'])}</span></div>
<details><summary>How to read the estimates</summary>
<p>Hard cuts are estimated from adjacent decoded frames. Dissolves, flashes and match cuts may need manual review. Frame numbers start at zero. The last frame shown is inclusive. Times use presentation timestamps and end at the next boundary.</p>
<p>Sparse optical flow estimates motion shared by tracked features. Positive values indicate a camera move right, down or clockwise. Pan and tilt use frame width and height. Zoom above 1× indicates a push in. A moving subject or parallax can resemble a camera move. Confidence measures track support and coverage. It cannot confirm physical camera movement.</p>
<p>Each trace starts at the cut. The suggestion damps weak estimates and limits extreme travel. Check the traces for reversals before animating a long shot.</p>
<p>Colors, luma and contrast come from up to three sampled views. Contrast is the standard deviation of normalized display luma. Detail and brightness centers run from the top left to the bottom right. They are framing cues, without subject recognition or physical light calibration.</p>
{warning}</details>
{''.join(shot_html(s) for s in shots)}
<footer class="row"><span>Local video analysis · No audio processed</span><a href="#top">Back to timeline ↑</a></footer>
</main></body></html>"""

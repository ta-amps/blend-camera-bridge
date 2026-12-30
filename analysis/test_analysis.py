"""Deterministic checks for the video-only reference analyzer. Run from this folder."""
import io
import json
import math
from contextlib import redirect_stdout
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import analyze as lab
import cv2 as cv
import numpy as np
from score_cuts import compare


WIDTH, HEIGHT = 240, 136
LENGTH = 12
# Horizontal, vertical, clockwise angle in radians, zoom factor.
MOVES = [
    (.066, 0., 0., 1.), (-.066, 0., 0., 1.),
    (0., .083, 0., 1.), (0., -.083, 0., 1.),
    (0., 0., .105, 1.), (0., 0., -.105, 1.),
    (0., 0., 0., 1.13), (0., 0., 0., .88),
]


def texture(seed):
    rng = np.random.default_rng(seed)
    photo = rng.integers(0,256,(HEIGHT//4,WIDTH//4,3),np.uint8)
    photo = cv.resize(photo,(WIDTH,HEIGHT),interpolation=cv.INTER_CUBIC)
    for _ in range(50):
        x,y = int(rng.integers(WIDTH)),int(rng.integers(HEIGHT))
        value = int(rng.choice([0,255]))
        cv.circle(photo,(x,y),int(rng.integers(2,7)),(value,)*3,-1,cv.LINE_AA)
    return photo


def move(photo,pan=0.,tilt=0.,roll=0.,zoom=1.):
    affine = cv.getRotationMatrix2D(((WIDTH-1)/2,(HEIGHT-1)/2),math.degrees(roll),zoom)
    affine[:,2] -= (pan*WIDTH,tilt*HEIGHT)
    return cv.warpAffine(photo,affine,(WIDTH,HEIGHT),borderMode=cv.BORDER_REFLECT_101)


def sequence():
    for i,(pan,tilt,roll,zoom) in enumerate(MOVES):
        photo = texture(302+i)
        for j in range(LENGTH):
            u = j/(LENGTH-1)
            yield move(photo,pan*u,tilt*u,roll*u,zoom**u)


def synthetic_video(path):
    cmd = [lab.ffmpeg(),'-hide_banner','-loglevel','error','-nostdin',
           '-threads','1','-filter_threads','1','-f','rawvideo','-pix_fmt','bgr24',
           '-s',f'{WIDTH}x{HEIGHT}','-r','24','-i','pipe:0','-an','-c:v','ffv1',
           '-threads','1',str(path)]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
        for frame in sequence():
            proc.stdin.write(frame)
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("Could not encode the synthetic motion fixture.")


class MotionTest(unittest.TestCase):
    def test_video_contract_and_motion(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            movie = root/'test & <motion>.mkv'
            synthetic_video(movie)
            out = root/'report'
            with patch.object(sys,"argv",["analyze.py",str(movie),"--out",str(out),"--quiet"]), \
                    redirect_stdout(io.StringIO()) as status:
                lab.main()
            self.assertIn("96 frames",status.getvalue())
            data = json.loads((out/'analysis.json').read_text())
            src = data['source']
            shots = data['shots']
            self.assertEqual(data['schemaVersion'],1)
            self.assertEqual([src[k] for k in ('width','height','fps','frameCount')],
                             [WIDTH,HEIGHT,24.,len(MOVES)*LENGTH])
            self.assertAlmostEqual(src['duration'],4.,delta=.002)
            self.assertEqual([s['startFrame'] for s in shots],list(range(0,96,LENGTH)))
            qc = dict(frames=96,fps=24.,cut_checks=[dict(frame=i) for i in range(12,96,LENGTH)])
            self.assertEqual(compare(data,qc)['f1'],1.)
            qc['cut_checks'][0]['frame'] = 13
            score = compare(data,qc)
            self.assertEqual((score['exact'], score['missed'], score['unexpected']),(6,[13],[12]))
            self.assertEqual(shots[-1]['endFrame'],96)
            self.assertFalse(src['variableFrameRate'])
            for index,(s,expected) in enumerate(zip(shots,MOVES)):
                with self.subTest(shot=index):
                    self.assertEqual(s['index'],index)
                    self.assertEqual(s['samples'][0]['frame'],s['startFrame'])
                    self.assertEqual(s['samples'][-1]['frame'],s['endFrame']-1)
                    self.assertEqual(s['samples'][0]['zoom'],1.)
                    self.assertEqual(s['samples'][0]['pan'],0.)
                    self.assertGreater(s['motion']['confidence'],.65)
                    for key,target in zip(lab.AXES,expected):
                        self.assertAlmostEqual(s['motion'][key],target,delta=.009,msg=key)
                        self.assertAlmostEqual(s['camera'][key],target,delta=.009,msg=key)
                        self.assertEqual(s['samples'][-1][key],s['motion'][key])
                    self.assertEqual(len(s['palette']),5)
                    for swatch in s['palette']:
                        self.assertRegex(swatch,r'^#[0-9a-f]{6}$')
                    self.assertIn(s['thumbnail'],[v['file'] for v in s['views']])
                    for view in s['views']:
                        self.assertTrue((out/view['file']).is_file())
                        self.assertTrue(s['startFrame'] <= view['frame'] < s['endFrame'])
            html = (out/'index.html').read_text()
            self.assertIn('test &amp; &lt;motion&gt;.mkv',html)
            self.assertNotIn('<motion>',html)
            self.assertNotIn('https://',html)
            self.assertEqual(html.count('<article '),len(shots))
            self.assertEqual(html.count('<polyline '),4*len(shots))

    def test_foreground_does_not_drive_camera(self):
        background = texture(111)
        patch = texture(112)[20:60,45:105]
        frames = []
        for j in range(12):
            frame = move(background,j*.004,0)
            x = 35+j*7
            frame[45:85,x:x+60] = patch
            frames.append(frame)
        steps = list(lab.temporal_steps(frames,io.BytesIO()))
        self.assertEqual(lab.detect_cuts(steps),[])
        reading,_,_ = lab.path(steps,0,len(steps))
        self.assertAlmostEqual(reading['pan'],.044,delta=.005)
        self.assertLess(abs(reading['tilt']),.004)
        self.assertLess(abs(reading['roll']),.006)

    def test_flash_and_solid_color_edit(self):
        blue = np.full((HEIGHT,WIDTH,3),(220,5,5),np.uint8)
        red = np.full_like(blue,(5,5,220))
        flash = np.full_like(blue,245)
        frames = [blue]*4 + [flash] + [blue]*6 + [red]*7
        steps = list(lab.temporal_steps(frames,io.BytesIO()))
        self.assertEqual(lab.detect_cuts(steps),[11])
        self.assertEqual(lab.path(steps,0,11)[0]['confidence'],0.)

    def test_night_cut(self):
        first, second = texture(301)//15, texture(302)//15
        frames = [first]*7 + [second]*6
        steps = list(lab.temporal_steps(frames,io.BytesIO()))
        self.assertLess(steps[7].change,7)
        self.assertEqual(lab.detect_cuts(steps),[7])
        self.assertGreater(steps[7].size,0)

    def test_matched_palette_with_new_detail(self):
        gradient = np.linspace(20.,236.,WIDTH)[None,:,None]
        frames = []
        for seed in (141,142):
            view = np.clip(gradient+(texture(seed).astype(float)-128.)*.38,0,255)
            frames.extend([view.astype(np.uint8)]*10)
        steps = list(lab.temporal_steps(frames,io.BytesIO()))
        self.assertGreater(steps[10].correlation,.72)
        self.assertLess(steps[10].hist,.20)
        self.assertEqual(lab.detect_cuts(steps),[10])

    def test_fast_pan_and_slow_exposure_change(self):
        photo = texture(333)
        frames = [move(photo,.05*i,0) for i in range(11)]
        steps = list(lab.temporal_steps(frames,io.BytesIO()))
        self.assertEqual(lab.detect_cuts(steps),[])
        frames = [np.clip(photo.astype(float)*(1-i*.05),0,255).astype(np.uint8) for i in range(20)]
        steps = list(lab.temporal_steps(frames,io.BytesIO()))
        self.assertEqual(lab.detect_cuts(steps),[])

    def test_flat_lighting_and_direction(self):
        white = np.full((HEIGHT,WIDTH,3),255,np.uint8)
        palette,light,composition = lab.visual_cues([white])
        self.assertEqual(palette[0],'#ffffff')
        self.assertAlmostEqual(light['mean'],1.)
        self.assertAlmostEqual(light['contrast'],0.)
        self.assertEqual(composition,{'x':.5,'y':.5})
        area = white.copy()
        area[:]=0
        area[20:60,150:210]=255
        _,light,composition = lab.visual_cues([area])
        self.assertGreater(composition['x'],.6)
        self.assertLess(composition['y'],.4)
        self.assertGreater(light['keyX'],.65)

    def test_variable_presentation_timing(self):
        lines = [b'[Parsed_showinfo_0 @ 0x01] config in time_base: 1/1000, frame_rate: 25/1\n']
        for i,pts in enumerate([100,140,220,260]):
            lines.append(f'[Parsed_showinfo_0 @ 0x01] n: {i} pts: {pts} pts_time:0 duration: 40 s:1080x1920\n'.encode())
        steps = [lab.Step() for _ in range(4)]
        src = lab.read_timing(io.BytesIO(b''.join(lines)),steps)
        self.assertTrue(src['variableFrameRate'])
        self.assertEqual(src['duration'],.20)
        self.assertEqual([round(s.t,2) for s in steps],[0.,.04,.12,.16])
        self.assertEqual((src['width'],src['height']),(1080,1920))

    def test_portrait_variable_rate_video(self):
        # The second part of this clip advances by two ticks per frame. Its
        # cut is at 400 ms, whereas frame / nominal_fps would place it at 320 ms.
        with tempfile.TemporaryDirectory() as root:
            movie = Path(root)/'portrait.mkv'
            frames = bytes([0,30,220])*(96*160*8) + bytes([220,30,0])*(96*160*4)
            cmd = [lab.ffmpeg(),'-hide_banner','-loglevel','error','-nostdin',
                   '-threads','1','-filter_threads','1','-f','rawvideo','-pix_fmt','bgr24',
                   '-s','96x160','-r','25','-i','pipe:0','-an',
                   '-vf',"setpts='if(lt(N,6),N,2*N-6)'",'-fps_mode','passthrough',
                   '-c:v','ffv1','-threads','1',str(movie)]
            subprocess.run(cmd,input=frames,check=True)
            data = lab.build_analysis(movie,Path(root)/'out')
            src = data['source']
            self.assertEqual((src['width'],src['height'],src['frameCount']),(96,160,12))
            self.assertTrue(src['variableFrameRate'])
            self.assertEqual(len(src['frameTimes']),src['frameCount'])
            self.assertEqual(src['frameTimes'][0],0)
            self.assertTrue(all(t<u for t,u in zip(src['frameTimes'],src['frameTimes'][1:])))
            self.assertLess(src['frameTimes'][-1],src['duration'])
            self.assertEqual([s['startFrame'] for s in data['shots']],[0,8])
            self.assertAlmostEqual(data['shots'][1]['start'],.4,places=6)
            self.assertAlmostEqual(data['shots'][0]['end'],.4,places=6)

    def test_motion_reversal_and_bounds(self):
        steps = [lab.Step(t=i*.1,confidence=1.,delta=(.1 if i<=4 else -.1,0.,.1,.1))
                 for i in range(9)]
        motion,camera,samples = lab.path(steps,0,9)
        self.assertEqual(motion['pan'],0.)
        self.assertEqual(samples[4]['pan'],.4)
        self.assertEqual(camera['roll'],.21)
        self.assertEqual(camera['zoom'],1.48)


if __name__ == '__main__':
    unittest.main(verbosity=2)

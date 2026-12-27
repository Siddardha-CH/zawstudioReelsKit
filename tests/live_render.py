import base64
import contextlib
import itertools
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import unittest
import zipfile
from base64 import b64decode
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import asdict, replace
from fractions import Fraction
from http.server import BaseHTTPRequestHandler
from math import log10
from pathlib import Path
from statistics import fmean
from typing import Any, override
from unittest import mock

from live_support import (
    DASH_LIST,
    STOPPED_COMMAND,
    STRIPES,
    LiveTestCase,
    bright_rows,
    difference_level,
    film_loudness,
    numbered_clip,
    picture_distance,
    picture_likeness,
    picture_stream,
    probe,
    raw_picture,
    raw_pictures,
    restlessness,
    run,
    shaky_clip,
    shown_colors,
    sound_levels,
    sound_samples,
    sound_start,
    stripe_number,
)
from reelskit.delivery.cut_clip import MARK
from reelskit.delivery.cut_freshness import list_mark
from reelskit.delivery.encoding import video_arguments, video_filter
from reelskit.delivery.picture_check import unexpected_parts
from reelskit.delivery.preview_image import FORMATS, Request, Source, encode, plan
from reelskit.delivery.profiles import PLATFORMS, QUALITIES, SIZES, VERTICAL
from reelskit.delivery.recording import file_tags
from reelskit.delivery.timing import Span
from reelskit.film import ffmpeg, libplacebo, stabilize
from reelskit.film.font import load_font
from reelskit.film.spec import load_spec
from reelskit.loopback import LoopbackServer
from reelskit.motion import render as motion
from reelskit.motion.camera import MotionError
from reelskit.motion.server import serve
from reelskit.motion.spec import MotionSpec
from reelskit.motion.timeline import sequence
from reelskit.project.captions import load as load_captions
from reelskit.project.cut_list import load as load_cuts
from reelskit.project.sound_picture import ALERT, WIDTH
from reelskit.project.timeline import read_timeline
from reelskit.sound.levels import STEPS_PER_S, loud_places, measure
from reelskit.sound.loudness import analyse
from reelskit.standards import FILL_BRIGHTNESS, KERNING_RESERVE, LAYOUT_SIZE, SAFE_MARGIN
from support import ROOT, load_script, movements
from test_motion_timeline import MISTAKES, SEQUENCES

easing_curves = load_script("easing_curves")
caption_styles = load_script("caption_styles")
SCORE = """
from reelskit.sound import mix, synth


def compose():
    track = mix.Bus(3.0)
    for beat in range(6):
        track.add(synth.kick(), beat * 0.5)
        track.add(synth.pluck(60 + beat), beat * 0.5 + 0.25)
    return mix.master(track.data)
"""
SEPARATE_SCORE = """
import numpy as np


def compose():
    seconds = np.arange(144000) / 48000
    music = 0.05 * np.sin(2 * np.pi * 220 * seconds)
    return {"effect": 0.1 * np.sin(2 * np.pi * 900 * seconds) * (seconds >= 1), "music": music}
"""


SHORT_SCORE = """
import numpy as np


def compose():
    return 0.22 * np.sin(2 * np.pi * 440 * np.arange(48000) / 48000)
"""


CLICK = """
from reelskit.sound import mix, synth


def compose():
    track = mix.Bus(3.0)
    track.add(synth.kick(), 1.2)
    return mix.master(track.data)
"""


LOOP_FILM = """
import { createFilm } from 'motion';

const DURATION = 3;
const disc = document.createElement('div');
Object.assign(disc.style, {
  position: 'absolute', left: '340px', top: '760px', width: '400px', height: '400px',
  borderRadius: '50%', background: '#ffd400',
});
document.getElementById('stage').append(disc);

function move(t) {
  const turn = (2 * Math.PI * t) / DURATION;
  disc.style.transform = `translate(${220 * Math.sin(turn)}px, ${500 * Math.sin(turn + 1)}px)`;
}

createFilm({ duration: DURATION, scenes: [], always: move, ready: document.fonts.ready });
"""
LOOP_SCORE = """
import numpy as np

from reelskit.sound import mix

SAMPLES = 3 * 48000


def compose():
    moments = np.arange(3 * SAMPLES) / 48000
    rounds = mix.master(sum(np.sin(2 * np.pi * hertz * moments) for hertz in (110, 165, 220)) * 0.2)
    return rounds[SAMPLES : 2 * SAMPLES]
"""


MISSING_FILES = """<!doctype html>
<html><head><meta charset="utf-8"><link rel="icon" href="favicon.ico"><link rel="stylesheet" href="none.css">
<style>@font-face { font-family: None; src: url(none.woff2); }</style><script src="none.js"></script></head>
<body><img src="missing.png"><script type="module">
document.fonts.load('1em None').catch(() => {});
fetch('favicon.ico');
window.film = { ready: fetch('../data/none.json'), seek() {} };
</script></body></html>
"""
EVERY_WAY_OUT = """
const worker = new Blob(["fetch('OUTSIDE/worker'); new WebSocket('OUTSIDE/worker-socket'.replace('http', 'ws'))"]);
const frame = document.body.appendChild(document.createElement('iframe'));
frame.src = 'OUTSIDE/frame';
new Image().src = 'OUTSIDE/image';
fetch('OUTSIDE/fetch').catch(() => {});
new WebSocket('OUTSIDE/socket'.replace('http', 'ws'));
new EventSource('OUTSIDE/events');
new Worker(URL.createObjectURL(worker));
navigator.sendBeacon('OUTSIDE/beacon', 'text');
open('OUTSIDE/popup');
const call = new RTCPeerConnection({ iceServers: [{ urls: 'stun:127.0.0.1:UDP' }] });
call.createDataChannel('data');
call.createOffer().then((offer) => call.setLocalDescription(offer));
window.film = { ready: new Promise((resolve) => setTimeout(resolve, 1000)), seek() {} };
"""
LATE_FILE = """
window.film = { seek(t) { document.body.style.background = t >= 1 ? 'url(late.png)' : ''; } };
"""
SHARED_FILES = """<!doctype html>
<html><head><meta charset="utf-8"><style>
body { margin: 0; background: #000; } img { display: block; width: 1080px; height: 960px; }
</style></head><body>
<img src="/work/assets/logos/red.svg"><img src="../../../brand/blue.svg">
<script type="module">window.film = { seek() {} };</script></body></html>
"""
COMPOSITION = """<!doctype html>
<html><head><meta charset="utf-8"><style>
body { margin: 0; background: #000; }
#root { position: relative; width: 1080px; height: 1920px; overflow: hidden; background: #000; }
.clip { position: absolute; left: 0; width: 1080px; height: 960px; background: #fff; }
</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="3" data-width="1080" data-height="1920"
  data-no-timeline>
  <div id="top" class="clip" style="top: 0" data-start="0" data-duration="1.5"></div>
  <div id="bottom" class="clip" style="top: 960px" data-start="1.5" data-duration="1.5"></div>
  SOUND
</div></body></html>
"""
PALETTE = {
    "background": ("#1E7F4F", (60, 60)),
    "box": ("#2563EB", (280, 300)),
    "logo": ("#00C853", (680, 300)),
    "transparent logo": ("#0FA451", (900, 300)),
    "text": ("#FF0055", (540, 1300)),
    "red box": ("#FF0000", (280, 1700)),
}
PALETTE_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><style>
body { margin: 0; background: #1E7F4F; }
#root { position: relative; width: 1080px; height: 1920px; overflow: hidden; background: #1E7F4F; }
.clip { position: absolute; }
</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="3" data-width="1080" data-height="1920"
  data-no-timeline>
  <div class="clip" style="left: 130px; top: 200px; width: 300px; height: 200px; background: #2563EB"></div>
  <div class="clip" style="left: 600px; top: 200px; width: 200px; height: 200px; background: #00C853"></div>
  <div class="clip" style="left: 800px; top: 200px; width: 200px; height: 200px; background: #00C85380"></div>
  <div class="clip" style="left: 490px; top: 1200px; width: 100px; height: 200px; background: #FF0055"></div>
  <div class="clip" style="left: 130px; top: 1600px; width: 300px; height: 200px; background: #FF0000"></div>
  CLIP
</div>
<script>window.film = { duration: 3, ready: Promise.resolve(), seek() {} };</script>
</body></html>
"""
BRAND_COLORS = (
    {"paper": "#F3EAD7", "accent": "#FF3B30", "logo": "#2563EB", "own": "#000000"},
    {"paper": "#101418", "accent": "#00C853", "logo": "#FF0055", "own": "#FFFFFF"},
)
BRAND_POINTS = {"paper": (60, 60), "accent": (540, 1500), "logo": (280, 300)}
BRAND_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><style>
:root { --brand-own: #1E7F4F; }
body { margin: 0; background: var(--brand-paper); }
div { position: absolute; left: 130px; width: 820px; height: 200px; }
h1 { margin: 700px 0 0; text-align: center; color: var(--brand-accent);
  font: var(--brand-size-title)/1 var(--brand-font-title); }
</style></head><body>
<h1>Zażółć</h1>
<div style="top: 1400px; background: var(--brand-accent)"></div>
<div style="top: 1700px; background: var(--brand-own)"></div>
<div style="top: 200px; width: 300px; background: var(--brand-logo) center / contain no-repeat"></div>
<script>
const loaded = () => {
  if (![...document.fonts].some((font) => font.status === "loaded")) throw new Error("no font of the brand");
};
window.film = { duration: 3, ready: document.fonts.ready.then(loaded), seek() {} };
</script></body></html>
"""
SHORT_WAIT = """
from reelskit.cli.app import main
from reelskit.motion import camera

camera.READY_TIMEOUT_MS = 1000
raise SystemExit(main())
"""
ONLY_FFMPEG = """
import sys

sys.modules |= dict.fromkeys(("numpy", "scipy", "playwright"))
from reelskit.cli.app import main

raise SystemExit(main())
"""
LOGO = {"x": 340, "y": 400, "w": 400}
CUT_AT_1_S = """
window.film = { ready: true, seek(t) { document.body.style.background = t >= 1 ? '#FFFFFF' : '#101018'; } };
"""
LATE_FAILURE = """
window.film = { ready: true, seek(t) { if (t >= 1) throw new Error('late scene'); } };
"""
STOPPED_RENDER = """
import _thread, sys, tempfile, threading, time
from pathlib import Path
from typing import Any

from reelskit.cli.app import main


def stop():
    while not any(Path(tempfile.gettempdir()).glob("reels-*/*.mp4")):
        time.sleep(0.05)
    stopped.append(time.monotonic())
    _thread.interrupt_main()


stopped = []
threading.Thread(target=stop, daemon=True).start()
code = main(sys.argv[1:])
print(f"ended after {time.monotonic() - stopped[0]:.1f} s")
sys.exit(code)
"""
LONGER_PAGE = """
window.film = { duration: 9, ready: true, seek() { throw new Error('first frame') } };
"""
SEEKING_PAGE = """<!doctype html>
<html><head><meta charset="utf-8">
<style>body { margin: 0; background: #000; } video { position: absolute; left: 0; top: 0; width: 640px; }</style>
</head><body><video id="clip" src="big.webm" muted preload="auto"></video>
<script>
const clip = document.getElementById('clip');
window.film = {
  duration: 3,
  ready: new Promise((resolve) => clip.addEventListener('loadeddata', resolve, { once: true })),
  seek(time) {
    // A new move in every frame would restart the seek each time, and the browser would never show its picture.
    const moment = time < 1 ? 0.5 : 15.5;
    if (clip.currentTime !== moment) clip.currentTime = moment;
  },
};
</script></body></html>
"""
# Every second of the clip has a white square, every other second has only dark noise. The noise makes the file big,
# so the browser is still downloading it when the page moves the video and asks for another part.
SEEKING_CLIP = (
    "color=black:s=640x640:r=25:d=20,noise=alls=60:allf=t+u,"
    "drawbox=x=0:y=0:w=320:h=320:color=white:t=fill:enable='lt(mod(t,2),1)'"
)

SAFE_AREA_FILM = """
import { captions, createFilm, el, pose, svg, tween } from 'motion';

const stage = document.getElementById('stage');

function text(words, style, parent = stage) {
  const node = el(parent, 'p', words);
  node.style = `position: absolute; white-space: nowrap; font: 60px/1 sans-serif; color: #fff; left: 200px; ${style}`;
  return node;
}

const late = text('Order <b>today</b>', 'top: 400px; left: 130px');
const short = text('Short visit', 'top: 480px; left: 130px');
const flying = text('Flies in', 'top: 560px');
const box = text('', 'top: 640px; width: 600px; height: 80px; overflow: hidden');
text('Cut by its box', 'left: -190px', box);
text('Decoration', 'top: 720px; left: 20px').dataset.decor = '';
text('Nearly transparent', 'left: -190px', text('', 'top: 800px; opacity: 0.05'));
text('Not displayed', 'top: 800px; left: 20px; display: none');
text('Not visible', 'top: 800px; left: 20px; visibility: hidden');
text('Wiped away', 'top: 800px; left: 20px; clip-path: inset(0 100% 0 0)');
text('Waits outside', 'top: 800px; left: -900px');
text('Rounding', 'top: 880px; left: 127px');
text('Enlarged', 'top: 960px; left: 150px; transform: translateX(-40px) scale(1.5); transform-origin: 0 0');
text('Under the buttons', 'top: 1250px');
const drawing = svg(stage, 'svg', { viewBox: '0 0 540 960', width: 1080, height: 1920 });
svg(drawing, 'text', { x: 50, y: 575, 'font-size': 30, fill: '#fff' }).textContent = 'Drawn text';
const show = captions(stage, [{ start: 0, end: 4, text: 'Words of one caption' }]);

createFilm({
  duration: 4,
  scenes: [],
  always(t) {
    show(t);
    pose(late, { x: t >= 1 && t < 1.5 ? -24 : 0 });
    pose(short, { x: t >= 1 && t < 1.4 ? -60 : 0 });
    pose(flying, { x: -900 * (1 - tween(t, 0.5, 0.4)) });
  },
});
"""
SCALED_FILM = """
import { createFilm, el, pose, svg } from 'motion';

const stage = document.getElementById('stage');

function text(words, top, style, parent = stage) {
  const node = el(parent, 'p', words);
  node.style = `position: absolute; white-space: nowrap; font: 60px/1 sans-serif; color: #fff; top: ${top}px;
    transform-origin: 0 0; ${style}`;
  return node;
}

const scene = el(stage, 'div');
scene.style = 'position: absolute; inset: 0; perspective: 1000px; perspective-origin: 0 0';

text('scaled', 400, 'left: 30px; font-size: 400px; scale: 0.3');
pose(text('overseas', 1300, 'left: 100px; font-size: 150px', scene), { z: -1500 });
text('zoomed', 2000, 'left: 200px; font-size: 200px; zoom: 0.3');
text('nested', 200, 'left: 100px; scale: 0.4', text('', 600, 'left: 10px; font-size: 300px; transform: scale(0.5)'));
text('mirrored', 800, 'left: 1000px; font-size: 200px; scale: -0.25 0.25');
text('turned', 200, 'left: 600px; rotate: 90deg');
const drawing = svg(stage, 'svg', { width: 400, height: 100, style: 'position: absolute; left: 70px; top: 1100px' });
text('embedded', 0, 'left: 0', svg(drawing, 'foreignObject', { width: 400, height: 100 }));

text('grown', 240, 'left: 200px; scale: 3');
text('shrunk to nothing', 1200, 'left: 20px; scale: 0');
text('in an empty parent', 0, 'left: 20px', text('', 1200, 'left: 0; scale: 0 1'));
text('seen from its edge', 1200, 'left: 20px; transform: rotateY(90deg)');
text('without a size', 1200, 'left: 20px; font-size: 0');
pose(text('behind the camera', 1200, 'left: 20px', scene), { z: 1200 });
el(stage, 'div', '<iframe srcdoc="Decoration"></iframe>').dataset.decor = '';

createFilm({ duration: 3, scenes: [] });
"""
UNREAD_FILM = """
import { createFilm, el } from 'motion';

const stage = document.getElementById('stage');
el(stage, 'p', 'Read').style = 'position: absolute; left: 200px; top: 500px';
UNREAD
createFilm({ duration: 3, scenes: [] });
"""
SAFE_AREA_STYLE = """
body { margin: 0; background: #000; }
p { margin: 0; }
.caption { position: absolute; left: 90px; top: 1060px; font: 60px/1 sans-serif; color: #fff; }
"""
CAPTION_SRT = "1\n00:00:00,200 --> 00:00:01,200\nZażółć\nGĘŚLĄ\n"
CAPTION_VTT = "WEBVTT\n\n00:00.200 --> 00:01.200\nZażółć\n<00:00:01.000>GĘŚLĄ\n"
CAPTION_STYLE = """
body { margin: 0; background: #000; color: #808080; font: 700 180px sans-serif; }
.caption { margin: 700px 0 0 130px; white-space: pre-line; }
.spoken { color: #fff; }
"""
SPLIT_FILM = """
import { createFilm, split } from 'motion';

const samples = [
  ['\\u{1F468}\\u200D\\u{1F469}\\u200D\\u{1F467} e\\u0301 \\u{1F1F5}\\u{1F1F1} \\u{1F44D}\\u{1F3FD}', 7],
  ['Za\\u017C\\u00F3\\u0142\\u0107', 6],
  ['Zaz\\u0307o\\u0301\\u0142c\\u0301', 6],
];
for (const [text, expected] of samples) {
  const line = document.createElement('p');
  line.textContent = text;
  document.body.append(line);
  const pieces = split(line).map((piece) => piece.textContent);
  if (pieces.length !== expected) throw new Error(`split gave ${pieces.length} pieces: ${pieces.join('|')}`);
}
createFilm({ duration: 2, scenes: [], ready: document.fonts.ready });
"""
CSS_CURVES = {
    **{
        f"cubic-bezier({points})": f"bezier({points})"
        for points in (
            "0.25, 0.1, 0.25, 1",
            "0.42, 0, 0.58, 1",
            "0, 0, 1, 1",
            "1, 0, 0, 1",
            "0, 1, 1, 0",
            "1, 0, 1, 0",
            "0, 0, 0, 0",
            "0, 0, 0, 1",
            "0.99, 0, 0.01, 1",
            "0.68, -0.55, 0.27, 1.55",
            "1, -2, 0, 3",
        )
    },
    **{f"steps({count})": f"steps({count})" for count in (1, 2, 5, 30)},
    **{
        text: f"linear('{text}')"
        for text in (
            "linear(0, 1)",
            "linear(0, 0.2, 0.9, 0.4, 1)",
            "linear(0, 1 36%, 0.75 55%, 1 73%, 0.94 87%, 1)",
            "linear(0, 0.3 20% 40%, 0.5, 0.8, 1 90%, 1)",
            "linear(0, 60% 25% 0.7, 0.1, 1)",
            "linear(0 0% 50%, 1 50% 100%)",
            "linear(0, 0.2 20%, 0.6 10%, 1 30%, 0.5)",
            "linear(0.3 20%, 1 80%)",
            "linear(0.1 15% 15%, 0.7, 0.9 75% 75%)",
            "linear(-0.2 -10%, 1.3 50%, 1 120%)",
            " LINEAR( +.1 , /* (back) */ -5e-1 2.5e1% , 1 ) ",
        )
    },
}
CSS_CURVE = """(() => {
  const marker = el(document.body, 'i');
  const timing = { duration: 1000, easing: `EASING`, fill: 'both' };
  const animation = marker.animate({ translate: ['0px', '1000px'] }, timing);
  const curve = CURVE;
  animation.pause();
  return Array.from({ length: 401 }, (_, i) => {
    animation.currentTime = i * 2.5;
    return [parseFloat(getComputedStyle(marker).translate) / 1000, curve(i / 400)];
  });
})()"""
WRONG_CURVES = {
    "bezier(1.2, 0, 0, 1)": "bezier(): x1 must be a number from 0 to 1, not 1.2",
    "bezier(0, 0, -0.1, 1)": "bezier(): x2 must be a number from 0 to 1, not -0.1",
    "bezier(0, NaN, 0, 1)": "bezier(): y1 must be a number, not NaN",
    "bezier(0, 0, 1)": "bezier(): y2 must be a number, not undefined",
    "bezier('0.2', 0, 0, 1)": "bezier(): x1 must be a number from 0 to 1, not 0.2",
    "tween(0.5, 0, 1, bezier)": "bezier(): x2 must be a number from 0 to 1, not undefined",
    "steps(0)": "steps(): the count must be a whole number above 0, not 0",
    "steps(2.5)": "steps(): the count must be a whole number above 0, not 2.5",
    "steps()": "steps(): the count must be a whole number above 0, not undefined",
    "linear()": "linear(): write the curve as in CSS, for example 'linear(0, 0.8 30%, 1)', not undefined",
    "linear('0, 1')": "linear(): write the curve as in CSS, for example 'linear(0, 0.8 30%, 1)', not 0, 1",
    "linear('linear(0.5)')": "linear(): the curve needs at least two values, not linear(0.5)",
    **{
        f"linear('linear(0,{item}, 1)')": f"linear(): '{item}' must be a number with up to two positions"
        for item in ("", "50%", "0.5 1", "10% 0.5 20%", "0.5 1% 2% 3%", "0.5 20 %", "1.", "0x1", "a", "0.5 b%")
    },
}
EASING_FILM = """
import { bezier, createFilm, el, linear, pose, springs, steps, track, tween } from 'motion';

const stage = document.getElementById('stage');
const bars = [
  (t) => tween(t, 0, 2, bezier(0.25, 0.1, 0.25, 1)),
  (t) => track(t, [[0, 0], [2, 1, steps(4)]]),
  (t) => track(t, [[0, 0], [2, 1, linear('linear(0, 0.25 50%, 1)')]]),
  (t) => tween(t, 0, springs.snappy.settle, springs.snappy),
].map((width) => ({ width, node: el(stage, 'div.bar') }));
const always = (t) => bars.forEach(({ width, node }) => pose(node, { sx: width(t) }));
createFilm({ duration: 3, scenes: [], always, ready: document.fonts.ready });
"""
EASING_STYLE = """
body { margin: 0; background: #000; }
.bar { width: 1080px; height: 480px; background: #fff; transform-origin: left; }
"""
CSS_STYLE = """
@keyframes slide { to { transform: translateX(960px); } }
body { margin: 0; background: #000; overflow: hidden; }
.bar { width: 120px; height: 480px; background: #fff; }
.late { animation: slide 1s 0.4s linear both; }
.loop { animation: slide 0.5s linear infinite; }
.back { animation: slide 0.7s linear infinite alternate; }
"""
CSS_FILM = """
import { createFilm, el } from 'motion';

const scene = el(document.getElementById('stage'), 'div');
const [late, , , code] = ['late', 'loop', 'back', 'code'].map((name) => el(scene, `div.bar.${name}`));
code.animate({ transform: ['none', 'translateX(960px)'] }, { duration: 800, iterations: 2, direction: 'alternate' });
const update = (t) => late.classList.toggle('dark', t > 0.5);
createFilm({ duration: 3, scenes: [{ root: scene, from: 1, to: 3, update }] });
"""
COUNTED_FILM = """
import { createFilm, el, pose, tween } from 'motion';

const stage = document.getElementById('stage');
const there = (t) => 1 - Math.abs(1 - (t % 2));
const moves = [(t) => tween(t, 0.4, 1, (x) => x), (t) => (t / 0.5) % 1, (t) => there(t / 0.7), (t) => there(t / 0.8)];
const bars = moves.map((share) => ({ share, node: el(stage, 'div.bar') }));
const always = (t) => bars.forEach(({ share, node }) => pose(node, { x: share(t - 1) * 960 }));
createFilm({ duration: 3, scenes: [], always });
"""
NORMAL_PLAYBACK = """async () => {
  const bars = [...document.querySelectorAll('.bar')];
  const running = bars.map((bar) => bar.getAnimations()[0]);
  await Promise.all(running.map((animation) => animation.ready));
  const place = (bar) => bar.getBoundingClientRect().x;
  const time = (animation) => document.timeline.currentTime - animation.startTime;
  const seen = [];
  while (time(running[0]) < 1500) {
    await new Promise(requestAnimationFrame);
    seen.push(...bars.map((bar, i) => ({ bar, ms: time(running[i]), browser: place(bar) })));
  }
  const clear = seen.filter(({ ms }) => ms % 100 > 0.01 && ms % 100 < 99.99);
  return clear.map(({ bar, ms, browser }) => {
    window.film.seek(1 + ms / 1000);
    return [bar.className, ms, browser, place(bar)];
  });
}"""
CAPTION_FILM = """
import { captions, createFilm } from 'motion';

const file = await fetch('../data/captions.json').then((response) => response.json());
const show = captions(document.getElementById('stage'), file.captions);
createFilm({ duration: 2, scenes: [], always: show, ready: document.fonts.ready });
"""
PARAMS = {
    "name": {"type": "text", "default": "Jacket", "max_length": 20},
    "price": {"type": "number", "default": 270, "min": 0, "max": 1080},
    "is_new": {"type": "boolean", "default": False},
}
PARAMS_FILM = """
import { createFilm, el } from 'motion';

const block = (top, color) => {
  const part = el(document.getElementById('stage'), 'div');
  part.style.cssText = `position: absolute; left: 0; top: ${top}px; width: 1080px; height: 960px; background: ${color}`;
  return part;
};
block(0, film.params.is_new ? '#00ff00' : '#ff0000');
block(960, '#000000');
const price = block(960, '#ffffff');
const always = () => {
  price.style.width = `${film.params.price}px`;
};
createFilm({ duration: 3, scenes: [], always });
"""
CAPTION_STYLES_FILM = """
import { captions, captionStyles, createFilm } from 'motion';

const stage = document.getElementById('stage');
const text = 'Każdy DŹWIĘK ma swoją chwilę, a najdłuższe zdanie mieści się w bezpiecznym polu';
const show = Object.keys(captionStyles).map((style, i) =>
  captions(stage, [{ start: i * 0.6, end: (i + 1) * 0.6, text }], { style, accent: '#ff3b30' }),
);
createFilm({ duration: 3, scenes: [], always: (t) => show.forEach((draw) => draw(t)), ready: document.fonts.ready });
"""
CAPTION_STYLE_STAGE = """
body { margin: 0; background: #7b8a99; }
#stage { position: absolute; inset: 0; font: 700 64px sans-serif; }
"""
DRAW_CAPTION = """(() => {
  const words = ['Twoją', 'swoją', 'moją'].map((text, i) => ({ text, start: 0.2 + i * 0.6 }));
  document.body.innerHTML = '<div id="stage" style="position: relative; height: 700px; background: #7b8a99"></div>';
  const stage = document.getElementById('stage');
  window.show = captions(stage, [{ start: 0, end: 2, text: 'Twoją swoją moją', words }], OPTIONS);
})()"""
BOX_COLORS = """['#FF3B30', '#FFD400', '#FFFFFF', '#14120F', '#2447E6', '#7F7F7F', '#00C853'].map((accent) => {
  const pen = new OffscreenCanvas(1, 1).getContext('2d');
  const stage = el(document.body, 'div');
  captions(stage, [{ start: 0, end: 1, text: 'Teraz' }], { style: 'box', accent })(0.5);
  const luminance = (color) => {
    pen.fillStyle = color;
    pen.fillRect(0, 0, 1, 1);
    const [r, g, b] = Array.from(pen.getImageData(0, 0, 1, 1).data, (level) =>
      level > 10 ? ((level / 255 + 0.055) / 1.055) ** 2.4 : level / 255 / 12.92);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const text = getComputedStyle(stage.querySelector('.now')).color;
  const [low, high] = [accent, text].map(luminance).sort((a, b) => a - b);
  return [accent, (high + 0.05) / (low + 0.05)];
})"""
WRONG_CAPTION_OPTIONS = {
    "{ style: 'neon' }": "captions(): there is no style 'neon', use minimal, karaoke, pop, box, typewriter",
    "{ style: 'toString' }": "captions(): there is no style 'toString', use minimal, karaoke, pop, box, typewriter",
    "{ style: 'pop', accent: 'FF3B30' }": "captions(): accent must be a color of CSS such as '#FF3B30', not FF3B30",
    "{ accent: 16 }": "captions(): accent must be a color of CSS such as '#FF3B30', not 16",
    "{ acent: '#FF3B30' }": "captions(): there is no option 'acent', use style, accent",
    "'pop'": "captions(): the options must be an object such as { style: 'pop' }, not pop",
    "null": "captions(): the options must be an object such as { style: 'pop' }, not null",
}
TYPED_CAPTIONS = ((54, "TERAZ TAŃSZA DOSTAWA DO TWOJEGO DOMU"), (64, "teraz żółw Łódź Twojego Wóz film Każdy WAWA"))
TYPED_WORDS = """(() => {
  document.body.innerHTML = '<div id="stage" style="position: absolute; width: 1080px; height: 1920px"></div>';
  const stage = document.getElementById('stage');
  const show = captions(stage, [{ start: 0, end: 3, text: 'TEXT' }], { style: 'typewriter' });
  stage.querySelector('.caption').style.font = "SIZEpx 'Archivo'";
  return Array.from({ length: 90 }, (_, frame) => {
    show(frame / 30);
    return Array.from(stage.querySelectorAll('.word'), (word) => {
      const { left, top, width } = word.getBoundingClientRect();
      return [left, top, width].join(' ');
    }).join(', ');
  });
})()"""
TIMELINE_FILM = """
import { captions, createFilm, sequence } from 'motion';

const file = await fetch('../data/timeline.json').then((response) => response.json());
const { parts } = sequence(file.parts);
const show = captions(document.getElementById('stage'), [{ ...parts.hit, text: 'Now' }]);
createFilm({ duration: 3, scenes: [], always: show, ready: document.fonts.ready });
"""
TIMELINE_SCORE = """
from pathlib import Path

from reelskit.motion.timeline import load_sequence
from reelskit.sound import mix, synth


def compose():
    parts = load_sequence(Path(__file__).parents[1] / "data/timeline.json").parts
    track = mix.Bus(3.0)
    track.add(synth.kick(), parts["hit"].start)
    return mix.master(track.data)
"""
CUE_FILM = """
import { createFilm, cue, el, sequence } from 'motion';

const { parts } = sequence([['wait', WAIT], ['hit', 0.5]]);
const white = el(document.getElementById('stage'), 'div.white');
cue(parts.hit.start, 'bell');
cue(2.5, 'woosh');
createFilm({ duration: 3, scenes: [{ root: white, from: parts.hit.start, to: 3, update() {} }] });
"""
CUE_STYLE = """
body { margin: 0; background: #000; }
#stage, .white { position: absolute; width: 1080px; height: 1920px; }
.white { background: #fff; }
"""
CUE_SCORE = """
from dataclasses import replace

from reelskit.sound import mix
from reelskit.sound.effects import play


def compose(cues):
    track = mix.Bus(3.0)
    play(track, [replace(cue, at=cue.at + 0.4) for cue in cues if cue.sound == "bell"])
    return mix.master(track.data)
"""
CALL_HELPER = """async ([name, values]) => {
  const film = await import('/@reelskit/motion.js');
  try { return JSON.stringify(film[name](...values)); } catch (error) { return JSON.stringify(error.message); }
}"""
REVEAL_LETTERS = """async (delays) => {
  const { el, reveal } = await import('/@reelskit/motion.js');
  const letters = Array.from({ length: 5 }, () => el(document.body, 'span'));
  return delays.map((stagger) => {
    try { reveal(letters, 0.3, { at: 0, stagger, out: 0.2 }); } catch (error) { return error.message; }
    return letters.map((letter) => letter.style.transform);
  });
}"""
CLIP_FILM = """
import { clip, createFilm, el } from 'motion';

const half = (top) => {
  const box = el(document.getElementById('stage'), 'div');
  box.style.cssText = `position: absolute; left: 0; top: ${top}px; width: 1080px; height: 960px`;
  return box;
};
const low = half(960);
const whole = clip(half(0), '../assets/numbers.mp4');
const slow = clip(low, '../assets/numbers.mp4', { at: 15.42 / 30, from: 1, speed: 0.5 });
const scene = { root: low, from: 75.32 / 30, to: 4, update: (local, t) => slow(t) };
createFilm({ duration: 4, scenes: [scene], always: whole });
"""
ONE_CLIP_FILM = """
import { clip, createFilm } from 'motion';

const play = clip(document.getElementById('stage'), '../assets/FILE', OPTIONS);
createFilm({ duration: LENGTH, scenes: [], always: (t) => { play(t); CODE } });
"""
CLIP_WITH_TEXT_FILM = """
import { clip, createFilm, el } from 'motion';

const card = el(document.getElementById('stage'), 'div.card');
const play = clip(card, '../assets/numbers.mp4', { at: 1 });
el(card, 'p', 'Below the clip');
createFilm({ duration: 4, scenes: [], always: play });
"""
CLIP_WITH_TEXT_STYLE = """
.card { position: absolute; left: 200px; top: 800px; width: 600px; }
.card img { height: 560px; }
.card p { margin: 0; font: 40px/60px sans-serif; }
"""
LOTTIE_PLAYER = """
export class DotLottie extends EventTarget {
  static setWasmUrl(url) { DotLottie.file = url; }
  static async preload() {
    const answer = await fetch(DotLottie.file);
    if (answer.ok) return;
    await new Promise((resolve) => setTimeout(resolve, 300));
    throw new Error('no wasm file');
  }
  constructor({ canvas, data }) {
    super();
    this.paper = canvas.getContext('2d');
    const text = typeof data === 'string' ? data : new TextDecoder().decode(data);
    const found = text.match(/{"fr".*?]}/s);
    this.isLoaded = Boolean(found);
    this.totalFrames = found ? JSON.parse(found[0]).op : 0;
    this.duration = found ? this.totalFrames / JSON.parse(found[0]).fr : 0;
    setTimeout(() => this.dispatchEvent(new Event('ready')), 50);
  }
  resize() {}
  setFrame(frame) {
    if (frame > this.totalFrames - 1) return;
    const { width, height } = this.paper.canvas;
    this.paper.clearRect(0, 0, width, height);
    this.paper.fillStyle = '#fff';
    this.paper.fillRect((frame / this.totalFrames) * width, 0, width / 8, height);
    for (let y = 0; y < 100; y += 10) this.paper.fillRect(0, y, width, 1);
  }
}
"""
LOTTIE_FILM = """
import { createFilm, el, lottie } from 'motion';

const stage = document.getElementById('stage');
const play = [['icon.json', { at: 0.2, speed: 0.5 }], ['icon.lottie', { speed: 2, loop: true }]].map(
  ([file, options]) => lottie(el(stage, 'div.icon'), `../assets/${file}`, options),
);
createFilm({ duration: 3, scenes: [], always: (t) => play.forEach((show) => show(t)) });
"""
LOTTIE_MESSAGE = """async ([file, options]) => {
  const { createFilm, lottie } = await import('motion');
  try {
    lottie(document.body, file, options);
    createFilm({ duration: 3, scenes: [] });
    await film.ready;
    return 'no mistake';
  } catch (error) {
    return error.message;
  }
}"""
STOPPED_CUT = STOPPED_RENDER.replace(
    'Path(tempfile.gettempdir()).glob("reels-*/*.mp4")', 'Path(".").glob("work/projects/*/.cache/clips/*/0/*.jpg")'
)


REFUSED_BY_THE_PAGE = """() => new Promise((resolve) => {
  document.addEventListener('securitypolicyviolation', (event) => resolve(event.effectiveDirective));
  fetch('http://127.0.0.1:9/', { method: 'POST', body: 'notes' }).then(() => resolve('sent'), () => {});
})"""


class ExampleTests(LiveTestCase):
    def test_examples_render_with_one_command(self) -> None:
        shutil.copytree(ROOT / "examples", self.root / "examples", ignore=shutil.ignore_patterns("out"))
        for name, frames in (("text-film", "300"), ("animated-film", "360")):
            with self.subTest(name):
                output = self.reels("render", Path("examples") / name)
                self.assertIn("[OK] loudness", output)
                self.assertNotIn("[WARN]", output)
                streams = probe(self.root / f"examples/{name}/out/{name}.mp4")
                self.assertEqual((streams["video"]["width"], streams["video"]["nb_frames"]), (1080, frames))
                self.assertEqual(streams["audio"]["sample_rate"], "48000")


class PaletteTestCase(LiveTestCase):
    """Compares films with the hex values of the palette.

    One step of 8-bit limited range YUV is up to two RGB levels, and the motion engine rounds three times on its way
    to the MP4, so a color may be four levels off. A film in BT.601 without tags is 8 to 30 levels off.
    """

    TOLERANCE = 4
    SHORT = ("--quality", "draft", "--size", "720p", "--fps", "30", "--from", "0", "--to", "0.5")

    def assert_palette(self, file: Path, tolerance: int) -> list[tuple[int, ...]]:
        colors = shown_colors(file, 0.2, (point for _, point in PALETTE.values()))
        for (name, (value, _)), color in zip(PALETTE.items(), colors, strict=True):
            with self.subTest(file=file.name, part=name, expected=value, shown=color):
                distance = max(abs(a - b) for a, b in zip(color, bytes.fromhex(value[1:]), strict=True))
                self.assertLessEqual(distance, tolerance)
        return colors

    def assert_tags(self, file: Path) -> None:
        video = probe(file)["video"]
        names = ("color_range", "color_space", "color_primaries", "color_transfer", "pix_fmt")
        with self.subTest(file=file.name, part="tags"):
            self.assertEqual([video.get(name) for name in names], ["tv", "bt709", "bt709", "bt709", "yuv420p"])


@unittest.skipIf(shutil.which("hyperframes") is None and "CI" not in os.environ, "HyperFrames is not installed")
class HyperframesTests(PaletteTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.reels("init", "page")
        self.project = self.root / "work/projects/page"
        (self.project / "data/motion.json").unlink()
        self.film = {"duration_s": 3, "composition": "work/projects/page/film/index.html"}
        self.page = self.write("work/projects/page/film/index.html", COMPOSITION.replace("SOUND", ""))
        self.write("work/projects/page/data/film.json", self.film)

    def halves(self, file: Path, moment: float) -> tuple[int, int]:
        top, bottom = raw_picture(file, moment, (1, 2))
        return top, bottom

    def half(self, sheet: Path, tile: int) -> str:
        """Name the white half of a frame on a review sheet."""
        top, bottom = raw_picture(sheet, 0, (1, 2), f"360:640:{tile * 368}:0")
        return "top" if top > bottom else "bottom"

    def test_film_with_sound_a_preview_and_a_4k_cover(self) -> None:
        tone = "sine=frequency=300:duration=3,volume=0.1"
        run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", tone, self.page.parent / "tone.wav")
        sound = '<audio id="tone" src="tone.wav" data-start="0" data-duration="3"></audio>'
        self.page.write_text(COMPOSITION.replace("SOUND", sound), encoding="utf-8")
        self.reels("check", self.project)
        output = self.reels("render", self.project, "--quality", "draft", "--fps", "30")
        self.assertIn("[OK] loudness", output)
        out = self.project / "out/page.mp4"
        streams = probe(out)
        self.assertEqual((streams["video"]["width"], streams["video"]["nb_frames"]), (720, "90"))
        self.assertGreater(self.halves(out, 1.4)[0], 200)
        self.assertGreater(self.halves(out, 1.6)[1], 200)

        self.reels("render", self.project, "--quality", "draft", "--fps", "30", "--from", "1", "--to", "2")
        preview = self.project / "out/page.preview.mp4"
        self.assertEqual(probe(preview)["video"]["nb_frames"], "30")
        self.assertGreater(self.halves(preview, 0.4)[0], 200)
        self.assertGreater(self.halves(preview, 0.6)[1], 200)

        self.reels("cover", self.project, "--at", "2", "--size", "4k")
        cover = self.project / "out/cover.png"
        self.assertEqual((probe(cover)["video"]["width"], probe(cover)["video"]["height"]), (2160, 3840))
        self.assertEqual(self.halves(cover, 0), (0, 255))

    def test_sheet_shows_the_frames_of_the_composition(self) -> None:
        sheet = self.project / "out/frames.png"
        self.reels("frames", self.project)
        size = (6 * 2, 4 * 2)
        rows = list(itertools.batched(raw_picture(sheet, 0, size), size[0], strict=True))
        self.assertEqual([min(row) > 200 for row in rows], [True, False] * 2 + [False, True] * 2)
        self.reels("frames", self.project, "--at", "1.5", "1.49")
        self.assertEqual([self.half(sheet, tile) for tile in range(2)], ["bottom", "top"])

    def test_hdr_clip_does_not_change_the_colors_of_the_film(self) -> None:
        clip = '<video id="hdr" class="clip" src="hdr.mp4" muted style="left: 600px; top: 1600px" data-start="0"'
        clip += ' data-duration="3" data-track-index="1"></video>'
        self.page.write_text(PALETTE_PAGE.replace("CLIP", clip), encoding="utf-8")
        tags = "setparams=range=tv:colorspace=bt2020nc:color_primaries=bt2020:color_trc=smpte2084"
        source, hdr = f"color=gray:s=400x200:r=30:d=3,format=yuv420p,{tags}", self.page.parent / "hdr.mp4"
        run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-c:v", "libx264", hdr)
        self.assertEqual(probe(hdr)["video"]["color_transfer"], "smpte2084")
        out = self.root / "page.mp4"
        self.reels("render", self.project, *self.SHORT, "--out", out)
        self.assert_tags(out)
        self.assert_palette(out, self.TOLERANCE)

    def test_progress_counts_the_captured_frames(self) -> None:
        output = self.reels("render", self.project, *self.SHORT)
        self.assert_progress(output, "frames 15/15, 100%", "joining 15/15, 100%")

    def test_silent_film_passes_and_a_short_one_is_explained(self) -> None:
        self.assertNotIn("loudness", self.reels("render", self.project, "--quality", "draft", "--fps", "30"))
        self.assertNotIn("audio", probe(self.project / "out/page.mp4"))
        self.write("work/projects/page/data/film.json", self.film | {"duration_s": 5})
        output = self.reels("render", self.project, "--quality", "draft", "--fps", "30", code=2)
        self.assertIn("the composition ends at 3 s, but duration_s in film.json is 5", output)

    def test_old_film_survives_a_stop(self) -> None:
        self.assert_survives_a_stop(self.old_film(self.project), "--size", "1080p", "--fps", "30")


class TextFilmTests(PaletteTestCase):
    ONLY_MUSIC = ",".join(["highpass=f=1500"] * 4)
    SHORT_PART = ("--from", "4", "--to", "6.5")

    def setUp(self) -> None:
        super().setUp()
        self.reels("init", "text")
        self.project = self.root / "work/projects/text"
        (self.project / "data/motion.json").unlink()
        self.film: dict[str, Any] = {
            "duration_s": 4,
            "fps": 30,
            "size": [1080, 1920],
            "background": "#101018",
            "font": self.font(),
            "scenes": [
                {"start": 0, "end": 2, "text": "Zażółć gęślą\njaźń", "size": 90, "y": 800, "fade_s": 0.2},
                {"start": 2, "end": 4, "text": "Second", "size": 90, "y": 1200, "fade_s": 0.2},
            ],
        }

    def test_text_film_has_picture_sound_and_the_right_loudness(self) -> None:
        self.write("work/projects/text/data/film.json", self.film)
        self.reels("check", self.project)
        output = self.reels("render", self.project, "--quality", "draft", "--size", "720p")
        out = self.project / "out/text.mp4"
        self.assertIn("[OK] loudness", output)
        self.assertIn("[OK] no unexpected black, frozen or silent parts", output)
        streams = probe(out)
        video, audio = streams["video"], streams["audio"]
        self.assertEqual((video["width"], video["height"], video["nb_frames"]), (720, 1280, "120"))
        self.assertEqual((video["codec_name"], audio["codec_name"], audio["sample_rate"]), ("h264", "aac", "48000"))
        for moment, top in ((1, 800), (3, 1200)):
            pixels = raw_picture(out, moment, (180, 40), f"iw:ih*200/1920:0:ih*{top}/1920")
            self.assertGreater(max(pixels) - min(pixels), 150, f"no text at {moment} s")
        empty = raw_picture(out, 1, (180, 40), "iw:ih*200/1920:0:ih*1200/1920")
        self.assertLess(max(empty) - min(empty), 10, "the second scene shows too early")
        self.assertIn("render_finished", self.reels("events"))

    def test_one_number_in_the_project_changes_the_film_and_every_check(self) -> None:
        run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=4", self.root / "song.wav")
        film = self.film | {"audio": {"file": "song.wav"}}
        for reel, own, lufs, source in (
            (None, None, -14, "default"),
            (-20, None, -20, "from reel.json"),
            (-20, -17, -17, "from film.json"),
        ):
            self.write("work/projects/text/data/film.json", film | {"target_lufs": own})
            self.set_reel(self.project, target_lufs=reel)
            with self.subTest(source=source):
                self.assert_target_everywhere(self.project, lufs, source)

    def test_own_sound_that_grows_louder_passes_the_check_of_the_film(self) -> None:
        self.write("work/projects/text/data/film.json", self.film | {"duration_s": 6, "audio": {"file": "song.wav"}})
        chord = "+".join(f"sin({tone}*2*PI*t)" for tone in (220, 277, 330))
        source = f"aevalsrc=exprs='if(lt(t,3),0.1,0.4)*({chord})/3':d=6:s=48000"
        run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, self.root / "song.wav")
        output = self.reels("render", self.project, "--quality", "draft", "--size", "720p")
        self.assertIn("[OK] loudness -14.0 LUFS", output)

    def test_the_list_knows_a_real_check_and_render_until_the_film_changes(self) -> None:
        def listed() -> dict[str, Any]:
            project: dict[str, Any] = json.loads(self.reels("list", "--json"))["data"]["projects"][0]
            return project

        film = self.write("work/projects/text/data/film.json", self.film)
        self.reels("check", self.project)
        self.reels("render", self.project, "--quality", "draft", "--size", "720p")
        project = listed()
        self.assertEqual((project["engine"], project["length_s"], project["status"]), ("text", 4, "passed"))
        self.assertEqual((project["render"]["result"], project["render"]["outdated"]), ("finished", False))
        self.assertEqual(project["film"], "work/projects/text/out/text.mp4")
        later = film.stat().st_mtime + 3600
        os.utime(film, (later, later))
        project = listed()
        self.assertEqual((project["status"], project["render"]["outdated"]), ("outdated", True))

    def warnings(self, **changes: Any) -> list[str]:
        """Render the film with other values and return its warnings."""
        self.write("work/projects/text/data/film.json", self.film | changes)
        output = self.reels("render", self.project, "--quality", "draft", "--size", "720p")
        return [line for line in output.splitlines() if line.startswith("[WARN]")]

    def test_black_stopped_and_silent_parts_are_found(self) -> None:
        first, second = self.film["scenes"]
        gap = [first | {"end": 1.5}, second | {"start": 2.5}]
        self.track("pause.wav", "volume=0:enable=between(t\\,1\\,3.5)")
        for name, changes, warning in (
            ("black", {"background": "#000000", "scenes": gap}, "black picture from 1.5 s to 2.5 s"),
            ("stopped", {"scenes": [first | {"end": 0.5}]}, "frozen picture from 0.5 s to 4.0 s"),
            ("silent", {"audio": {"file": "pause.wav"}}, "silence from 1.0 s to 3.5 s"),
        ):
            with self.subTest(name):
                self.assertEqual(self.warnings(**changes), [f"[WARN] {warning}"])

    def test_allowed_part_gives_no_warning(self) -> None:
        reel = json.loads((self.project / "data/reel.json").read_text(encoding="utf-8"))
        still = {"kind": "frozen", "start": 0.5, "end": 4}
        self.write("work/projects/text/data/reel.json", reel | {"allowed_parts": [still]})
        self.assertEqual(self.warnings(scenes=[self.film["scenes"][0] | {"end": 0.5}]), [])

    def test_render_describes_a_text_film_in_json(self) -> None:
        self.write("work/projects/text/data/film.json", self.film)
        command = (sys.executable, "-m", "reelskit", "render", self.project, "--json", "--quality", "draft")
        result = run(*command, "--size", "720p", cwd=self.root)
        content = json.loads(result.stdout)
        self.assertEqual((result.returncode, result.stderr, content["ok"]), (0, "", True), result.stdout)
        codes = [message["code"] for message in content["messages"]]
        self.assertEqual(codes, ["render.done", "render.file_size", "picture.none", "loudness.measured"])
        out = self.project / "out/text.mp4"
        self.assertEqual([Path(file).resolve() for file in content["files"]], [out.resolve()])
        data = content["data"]
        self.assertEqual((data["engine"], data["settings"]["fps"], data["settings"]["width"]), ("ffmpeg", 30, 720))
        self.assertEqual((data["file_size_mb"], data["target_lufs"]), (out.stat().st_size / 1e6, -14))
        self.assertAlmostEqual(data["loudness_lufs"], data["target_lufs"], delta=1)

    def test_stopped_render_still_gives_json(self) -> None:
        self.write("work/projects/text/data/film.json", self.film)
        film = self.old_film(self.project)
        result = run(
            sys.executable, "-c", STOPPED_COMMAND, film.parent, "--json", "render", self.project, cwd=self.root
        )
        content = json.loads(result.stdout)
        self.assertEqual((result.returncode, content["ok"], content["files"]), (130, False, []), result.stderr)
        self.assertEqual(content["messages"][-1]["code"], "command.stopped")

    def test_ending_is_noted_only_when_the_project_wants_a_loop(self) -> None:
        self.write("work/projects/text/data/film.json", self.film)
        config = json.loads((self.project / "data/reel.json").read_text(encoding="utf-8"))
        options = ("--quality", "draft", "--size", "720p", "--skip-loudness")
        self.assertNotIn("loop of", self.reels("render", self.project, *options))
        self.write("work/projects/text/data/reel.json", config | {"loop": True})
        output = self.reels("render", self.project, *options)
        self.assertRegex(output, r"\[WARN\] loop of text\.mp4, picture: (small|clear) jump, sound: ")
        self.assertEqual(probe(self.project / "out/text.loop.mp4")["video"]["nb_frames"], "120")

    def test_preview_matches_the_same_part_of_the_film(self) -> None:
        self.write("work/projects/text/data/film.json", self.film)
        self.reels("render", self.project, "--quality", "draft")
        full = self.project / "out/text.mp4"
        before = full.read_bytes()
        self.reels("render", self.project, "--quality", "draft", "--from", "1.5", "--to", "3")
        preview = self.project / "out/text.preview.mp4"
        self.assertEqual(full.read_bytes(), before)
        self.assertEqual(probe(preview)["video"]["nb_frames"], "45")
        for moment in (0.1, 0.4, 0.6, 1.4):
            distance = picture_distance((preview, moment), (full, moment + 1.5))
            self.assertLess(distance, 2, f"other picture at {moment} s")

    def test_kept_versions_survive_other_renders_and_a_stop(self) -> None:
        out, options = self.project / "out", ("--quality", "draft", "--size", "720p", "--keep")
        for color in ("#101018", "#E0E0E0"):
            self.write("work/projects/text/data/film.json", self.film | {"background": color, "duration_s": 5})
            self.reels("render", self.project, *options)
        films = [out / f"text-v{number:02d}.mp4" for number in (1, 2)]
        for film in films:
            details = json.loads(film.with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual(details["film"]["length_s"], 5)
            self.assertAlmostEqual(details["film"]["loudness_lufs"], -14, delta=0.5)
            self.assertEqual(details["sources"]["assets"][0]["path"], self.film["font"])
        dark, light = (raw_picture(film, 4.5, (9, 16))[0] for film in films)
        self.assertLess(dark, 40)
        self.assertGreater(light, 200)
        self.assertEqual((out / "text.mp4").read_bytes(), films[1].read_bytes())
        self.assertIn("Since version 1: changed data/film.json", self.reels("versions", self.project))
        for number in ("1", "2"):
            self.reels("versions", self.project, "--remove", number, "--yes")
        (out / "text.mp4").write_bytes(b"old film")
        self.assert_survives_a_stop(out / "text.mp4", *options)

    def test_progress_counts_the_frames_of_a_film_and_of_a_preview(self) -> None:
        self.write("work/projects/text/data/film.json", self.film)
        options = ("--quality", "draft", "--size", "720p")
        self.assert_progress(self.reels("render", self.project, *options), "frames 120/120, 100%", "checks")
        self.assert_progress(self.reels("render", self.project, *options, "--from", "2.5"), "frames 45/45, 100%")

    def test_scenes_that_touch_never_share_a_frame(self) -> None:
        logo = self.write("logo.png", "")
        run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=white:s=80x80", "-frames:v", "1", logo)
        scenes = [
            {
                "start": start,
                "end": start + 1.5,
                "text": text,
                "size": 160,
                "y": y,
                "fade_s": 0,
                "boxes": [{"x": 0, "y": y, "w": 80, "h": 160, "color": "#FFFFFF"}],
                "logo": {"x": 1000, "y": y, "w": 80},
            }
            for start, text, y in ((0, "First", 600), (1.5, "Second", 1200))
        ]
        film = {"duration_s": 3, "scenes": scenes, "logo": "logo.png"}
        self.write("work/projects/text/data/film.json", self.film | film)
        first, second = ([f"{part} {top}" for part in ("box", "text", "logo")] for top in (600, 1200))

        def visible(pixels: bytes) -> list[str]:
            """Name the bright parts of a picture that is 20 times smaller than the layout."""
            places = {"box": (0, 4), "text": (10, 44), "logo": (50, 54)}
            return [
                f"{part} {top}"
                for top in (600, 1200)
                for part, (left, right) in places.items()
                if any(
                    max(pixels[54 * row + left : 54 * row + right]) > 128 for row in range(top // 20, top // 20 + 10)
                )
            ]

        for moment, expected in (("0", first), ("1.5", second)):
            self.reels("cover", self.project, "--at", moment, "--size", "720p")
            self.assertEqual(visible(raw_picture(self.project / "out/cover.png", 0, (54, 96))), expected)
        options = ("--quality", "draft", "--size", "720p")
        self.reels("render", self.project, *options)
        shown = list(map(visible, raw_pictures(self.project / "out/text.mp4", (54, 96))))
        self.assertEqual(shown, [first] * 45 + [second] * 45)
        self.reels("render", self.project, *options, "--from", "1.4", "--to", "1.6")
        shown = list(map(visible, raw_pictures(self.project / "out/text.preview.mp4", (54, 96))))
        self.assertEqual(shown, [first] * 3 + [second] * 3)

    def test_lines_keep_an_equal_edge_between_the_margins(self) -> None:
        text = {"text": "House\nHide the house\nHe", "size": 90, "line_height": 1.6, "place": "middle", "fade_s": 0}
        cover, film = self.project / "out/cover.png", self.project / "out/text.mp4"
        for align, side, limits in (("left", 0, range(130, 145)), ("right", 1, range(935, 950))):
            scene = text | {"start": 0, "end": 2, "align": align}
            content = self.film | {"duration_s": 3, "scenes": [scene]}
            spec = load_spec(self.write("work/projects/text/data/film.json", content))
            block, font = spec.scenes[0], load_font(self.root / spec.font)
            self.reels("cover", self.project, "--at", "1", "--size", "1080p")
            self.reels("render", self.project, "--quality", "draft", "--size", "720p")
            for file, moment, tolerance in ((cover, 0, 1), (film, 1, 2)):
                rows, edges = bright_rows(file, moment), []
                for line, top in zip(block.lines, block.line_tops, strict=True):
                    columns = [rows[row] for row in range(top, top + block.size) if row in rows]
                    left, right = min(first for first, _ in columns), max(last for _, last in columns)
                    share = (right - left) / (font.width(line, block.size) or 0)
                    self.assertTrue(0.85 < share < KERNING_RESERVE, f"{line}: {share}")
                    edges.append((left, right)[side])
                with self.subTest(align=align, file=file.name):
                    self.assertLessEqual(max(edges) - min(edges), tolerance)
                    self.assertTrue(all(edge in limits for edge in edges), edges)

    def test_three_texts_appear_in_turn_between_the_covered_zones(self) -> None:
        places = (("top", "left", 0), ("middle", "center", 0.5), ("lower-third", "right", 1))
        texts = [
            {"text": f"Type\n{place}", "size": 90, "place": place, "align": align, "start": start, "fade_s": 0}
            for place, align, start in places
        ]
        content = self.film | {"duration_s": 3, "scenes": [{"start": 0, "end": 2, "texts": texts}]}
        data = self.write("work/projects/text/data/film.json", content)
        config = json.loads(data.with_name("reel.json").read_text(encoding="utf-8"))
        cover, film = self.project / "out/cover.png", self.project / "out/text.mp4"
        for name in ("all", "tiktok"):
            self.write("work/projects/text/data/reel.json", config | {"platform": name})
            self.reels("check", self.project)
            self.reels("render", self.project, "--quality", "draft", "--size", "720p")
            self.reels("cover", self.project, "--at", "1", "--size", "1080p")
            zones, blocks = PLATFORMS[name].zones, load_spec(data).scenes[0].blocks
            for file, moment, count in ((film, 0.25, 1), (film, 0.75, 2), (film, 1.5, 3), (cover, 0, 3)):
                rows = bright_rows(file, moment)
                shown = [any(row in rows for row in range(text.top, text.top + text.height)) for text in blocks]
                with self.subTest(platform=name, file=file.name, moment=moment):
                    self.assertEqual(shown, [True] * count + [False] * (3 - count))
                    self.assertAlmostEqual(min(rows), zones.top, delta=2)
                    self.assertLess(max(rows), LAYOUT_SIZE[1] - zones.bottom)

    def test_old_film_survives_an_empty_render_and_a_stop(self) -> None:
        spec = load_spec(self.write("work/projects/text/data/film.json", self.film))
        old, after_the_end = self.old_film(self.project), Span(300, 330, 30)
        with self.assertRaisesRegex(RuntimeError, "nothing was encoded"):
            ffmpeg.render(spec, self.root, old, SIZES["720p"], QUALITIES["draft"], after_the_end)
        self.assert_old_film(old)
        self.assert_survives_a_stop(old, "--size", "1080p", "--fps", "60")

    def test_damaged_logo_is_refused_and_a_gif_is_drawn(self) -> None:
        self.film |= {"duration_s": 3, "logo": "logo.gif"}
        self.film["scenes"] = [{"start": 0, "end": 3, "text": "Logo", "size": 90, "y": 1500, "logo": LOGO}]
        self.write("work/projects/text/data/film.json", self.film)
        self.write("logo.gif", "not a picture")
        render = ("render", self.project, "--quality", "draft", "--size", "720p")
        self.assertIn("cannot read the logo logo.gif, save it as PNG", self.reels(*render, code=2))
        white = ("-f", "lavfi", "-i", "color=white:s=64x64", "-frames:v", "1")
        run("ffmpeg", "-v", "error", "-y", *white, self.root / "logo.gif")
        self.reels(*render)
        upper_half = raw_picture(self.project / "out/text.mp4", 1.5, (180, 160), "iw:ih/2:0:0")
        self.assertGreater(max(upper_half), 200, "no logo")

    def test_one_project_gives_a_film_for_every_shape(self) -> None:
        scene: dict[str, Any] = {"start": 0, "end": 3, "text": "Zażółć", "size": 90, "y": 800, "fade_s": 0}
        scene["ratios"] = {"16:9": {"y": 380}}
        self.write("work/projects/text/data/film.json", self.film | {"duration_s": 3, "scenes": [scene]})
        self.assertIn("[OK]", self.reels("check", self.project, "--ratio", "all"))
        for ratio, part, width, height, top in (
            ("9:16", "", 720, 1280, 800 / 1920),
            ("4:5", ".4x5", 720, 900, None),
            ("1:1", ".1x1", 720, 720, None),
            ("16:9", ".16x9", 1280, 720, 380 / 1080),
        ):
            with self.subTest(ratio):
                self.reels("render", self.project, "--ratio", ratio, "--quality", "draft", "--size", "720p")
                film = self.project / f"out/text{part}.mp4"
                picture = probe(film)["video"]
                self.assertEqual((picture["width"], picture["height"], picture["nb_frames"]), (width, height, "90"))
                pixels = raw_picture(film, 0.5, (width, height))
                rows = [row for row in range(height) if max(pixels[row * width : (row + 1) * width]) > 128]
                self.assertGreater(rows[0], height * SAFE_MARGIN / LAYOUT_SIZE[1])
                self.assertLess(rows[-1] - rows[0], 90 * 720 / LAYOUT_SIZE[0])
                if top is not None:
                    self.assertAlmostEqual(rows[0] / height, top, delta=0.03)

    def test_one_command_makes_the_files_for_three_platforms(self) -> None:
        self.write_palette_film()
        captions = {"captions": [{"start": 0, "end": 2, "text": "Zażółć"}]}
        self.write("work/projects/text/data/captions.json", captions)
        self.write("work/projects/text/publish.md", "The text of the post")
        output = self.reels("export", self.project, "--platform", "instagram,x,tiktok", "--cover-at", "1")
        self.assertIn("[OK] 3 of 3 platforms are ready in ", output)
        self.assertRegex(output, r"\nx +4\.0 s +720 x 1280 +\d\.\d MB +-1[34]\.\d LUFS +passed\n")
        self.assertEqual(self.reels("events").count("render_finished"), 1)
        first, x, tiktok = (self.project / "out" / name for name in ("instagram", "x", "tiktok"))
        names = ["captions.srt", "cover.png", "publish.md", "text.mp4"]
        for folder in (first, x, tiktok):
            self.assertEqual(sorted(file.name for file in folder.iterdir()), names)
        self.assertEqual((tiktok / "text.mp4").read_bytes(), (first / "text.mp4").read_bytes())
        for folder, size in ((first, (1080, 1920)), (x, (720, 1280))):
            for name in ("text.mp4", "cover.png"):
                picture = probe(folder / name)["video"]
                self.assertEqual((picture["width"], picture["height"]), size)
        small = x / "text.mp4"
        self.assertEqual(probe(small)["video"]["nb_frames"], "120")
        self.assert_tags(small)
        self.assert_palette(small, self.TOLERANCE)
        sounds = [
            run("ffmpeg", "-v", "error", "-i", film, "-c:a", "copy", "-f", "md5", "-vn", "-").stdout
            for film in (first / "text.mp4", small)
        ]
        self.assertTrue(sounds[0].startswith("MD5="), sounds)
        self.assertEqual(*sounds)

    def test_cover_of_a_wide_film_has_a_grid_crop(self) -> None:
        self.write("work/projects/text/data/film.json", self.film)
        self.reels("cover", self.project, "--at", "1", "--size", "1080p", "--grid", "--ratio", "16:9")
        for name, size in (("cover.16x9.png", (1920, 1080)), ("cover.16x9.grid.png", (810, 1080))):
            with self.subTest(name):
                picture = probe(self.project / "out" / name)["video"]
                self.assertEqual((picture["width"], picture["height"]), size)

    def test_cover_has_exact_colors_and_a_grid_crop(self) -> None:
        self.write("work/projects/text/data/film.json", self.film)
        self.reels("cover", self.project, "--at", "1", "--size", "1080p", "--grid")
        self.reels("cover", self.project, "--at", "1", "--size", "4k", "--out", self.root / "cover.JPG")
        folder = self.project / "out"
        for file, codec, size in (
            (folder / "cover.png", "png", (1080, 1920)),
            (folder / "cover.grid.png", "png", (1080, 1440)),
            (self.root / "cover.JPG", "mjpeg", (2160, 3840)),
        ):
            with self.subTest(file=file.name):
                picture = probe(file)["video"]
                self.assertEqual((picture["codec_name"], picture["width"], picture["height"]), (codec, *size))
                corner = raw_picture(file, 0, (8, 8), "8:8:0:0", "rgb24")[:3]
                for value, expected in zip(corner, bytes.fromhex("101018"), strict=True):
                    self.assertAlmostEqual(value, expected, delta=2)
        self.assertGreater(max(raw_picture(folder / "cover.png", 0, (180, 40), "iw:200:0:800")), 200, "no text")

    def write_palette_film(self) -> None:
        source = "color=c=0x00C853:s=200x100,format=rgba,geq=r=0:g=200:b=83:a='if(lt(X,100),255,128)'"
        logo = self.write("work/assets/logo.png", "")
        run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", source, "-frames:v", "1", logo)
        boxes = [
            {"x": 130, "y": 200, "w": 300, "h": 200, "color": "#2563EB"},
            {"x": 130, "y": 1600, "w": 300, "h": 200, "color": "#FF0000"},
        ]
        scene = {"start": 0, "end": 4, "text": "I", "size": 1000, "y": 700, "color": "#FF0055", "fade_s": 0.1}
        scene |= {"boxes": boxes, "logo": {"x": 600, "y": 200, "w": 400}}
        palette = {"background": "#1E7F4F", "logo": "work/assets/logo.png", "scenes": [scene]}
        self.write("work/projects/text/data/film.json", self.film | palette)

    def test_colors_are_the_same_as_in_the_motion_engine(self) -> None:
        self.write_palette_film()
        self.reels("init", "motion")
        page = "work/projects/motion/film/index.html"
        self.write(page, PALETTE_PAGE.replace("CLIP", ""))
        self.write("work/projects/motion/data/motion.json", {"page": page, "duration": 3})
        shown = []
        for project, options in ((self.project, ()), (self.root / "work/projects/motion", ("--workers", "1"))):
            out = self.root / f"{project.name}.mp4"
            self.reels("render", project, *self.SHORT, *options, "--out", out)
            self.assert_tags(out)
            shown.append(self.assert_palette(out, self.TOLERANCE))
        for name, first, second in zip(PALETTE, *shown, strict=True):
            with self.subTest(part=name, text=first, motion=second):
                self.assertLessEqual(max(abs(a - b) for a, b in zip(first, second, strict=True)), self.TOLERANCE)

    def write_theme(self, colors: dict[str, str]) -> None:
        logo = self.write("work/assets/brand/logo.png", "")
        source = f"color=c={colors['logo'].replace('#', '0x')}:s=300x200"
        run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", source, "-frames:v", "1", logo)
        font, picture = (
            {"$extensions": {"dev.zawstudio.reelskit": {"file": file}}}
            for file in (self.font(), logo.relative_to(self.root).as_posix())
        )
        theme = {
            "color": {name: {"$type": "color", "$value": colors[name]} for name in ("paper", "accent", "own")},
            "font": {"title": {"$type": "fontFamily", "$value": "Test"} | font},
            "size": {"title": {"$type": "dimension", "$value": {"value": 200, "unit": "px"}}},
            "motion": {"enter": {"$type": "duration", "$value": {"value": 100, "unit": "ms"}}},
            "logo": picture,
        }
        self.write("work/assets/brand/theme.json", theme)

    def write_brand_films(self) -> None:
        """Write a text film and an animated film that take their whole look from the theme."""
        self.reels("init", "motion")
        page = "work/projects/motion/film/index.html"
        self.write(page, BRAND_PAGE)
        self.write("work/projects/motion/data/motion.json", {"page": page, "duration": 3})
        boxes = [{"x": 130, "y": 1400, "w": 820, "h": 200, "color": "brand.accent"}]
        scene = {"start": 0, "end": 4, "text": "Zażółć", "size": "brand.title", "y": 700, "color": "brand.accent"}
        scene |= {"fade_s": "brand.enter", "boxes": boxes, "logo": {"x": 130, "y": 200, "w": 300}}
        brand = {"background": "brand.paper", "font": "brand.title", "logo": "brand.logo", "scenes": [scene]}
        self.write("work/projects/text/data/film.json", self.film | brand)

    def assert_color(self, file: Path, point: tuple[int, int], expected: str) -> None:
        shown = shown_colors(file, 0.3, [point])[0]
        with self.subTest(file=file.name, point=point, expected=expected, shown=shown):
            distance = max(abs(a - b) for a, b in zip(shown, bytes.fromhex(expected[1:]), strict=True))
            self.assertLessEqual(distance, self.TOLERANCE)

    def test_one_change_in_the_theme_changes_two_projects(self) -> None:
        self.write_brand_films()
        films: dict[str, list[Path]] = {"text": [], "motion": []}
        for version, colors in enumerate(BRAND_COLORS):
            self.write_theme(colors)
            for name, made in films.items():
                made.append(self.root / f"{name}-{version}.mp4")
                self.reels("render", f"work/projects/{name}", *self.SHORT, "--out", made[-1])
                for part, point in BRAND_POINTS.items():
                    self.assert_color(made[-1], point, colors[part])
                letters = raw_picture(made[-1], 0.3, (108, 30), "iw:ih*200/1920:0:ih*700/1920")
                self.assertGreater(max(letters) - min(letters), 60, "no text")
            self.assert_color(films["motion"][-1], (540, 1800), "#1E7F4F")
        for name, (before, after) in films.items():
            with self.subTest(film=name):
                self.assertGreater(picture_distance((before, 0.3), (after, 0.3)), 40)

    def test_cover_has_the_exact_hex_values(self) -> None:
        self.write_palette_film()
        self.reels("cover", self.project, "--at", "1", "--size", "1080p", "--out", self.root / "cover.png")
        colors = dict(zip(PALETTE, self.assert_palette(self.root / "cover.png", 1), strict=True))
        for name in PALETTE.keys() - {"transparent logo"}:
            self.assertEqual(bytes(colors[name]).hex(), PALETTE[name][0][1:].lower(), name)

    def test_sheet_agrees_with_the_finished_film(self) -> None:
        """The film has a logo, boxes, a cut and two fades of 15 frames, in which every frame is different."""
        self.write_palette_film()
        path = self.project / "data/film.json"
        film = json.loads(path.read_text(encoding="utf-8"))
        first = film["scenes"][0] | {"color": "#FFFFFF", "end": 1.5, "fade_s": 0.5}
        second = {"start": 1.5, "end": 3, "text": "Two", "size": 380, "y": 900, "fade_s": 0.5}
        path.write_text(json.dumps(film | {"duration_s": 3, "scenes": [first, second]}), encoding="utf-8")
        self.reels("render", self.project, "--quality", "draft", "--size", "720p")
        shown = raw_pictures(self.project / "out/text.mp4", (90, 160), "rgb24")
        moments = {1.7: {51}, 0.2: {6}, 1.49: set(range(15, 45)), 1.5: {45}, 2.9: set(range(60, 90))}
        self.reels("frames", self.project, "--at", *map(str, moments))
        for tile, (moment, frames) in enumerate(moments.items()):
            picture = raw_picture(self.project / "out/frames.png", 0, (90, 160), f"360:640:{tile * 368}:0", "rgb24")
            likeness = [picture_likeness(picture, other) for other in shown]
            with self.subTest(moment=moment, likeness=max(likeness)):
                self.assertIn(likeness.index(max(likeness)), frames)
                self.assertGreater(likeness[int(moment * 30 + 1e-6)], 32)

    def test_sheet_with_shaded_zones_needs_only_ffmpeg(self) -> None:
        self.write("work/projects/text/data/film.json", self.film)
        command = ("frames", self.project, "--zones", "--at", "0")
        for platform in ("tiktok", "pinterest"):
            self.write("work/projects/text/data/reel.json", {"platform": platform})
            result = run(sys.executable, "-c", ONLY_FFMPEG, *command, cwd=self.root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            picture = raw_picture(self.project / "out/frames.png", 0, (360, 640), "360:640:0:0")
            column, row = picture[180::360], picture[320 * 360 : 321 * 360]
            zones = PLATFORMS[platform].zones_for(VERTICAL)
            top, bottom, left, right = zones.top // 3, 640 - zones.bottom // 3, zones.left // 3, 360 - zones.right // 3
            clear = picture[320 * 360 + 180]
            shaded = column[: top - 1] + column[bottom + 1 :] + row[: left - 1] + row[right + 1 :]
            with self.subTest(platform):
                self.assertGreater(min(shaded), clear + 10)
                self.assertLess(max(column[top + 1 : bottom - 1] + row[left + 1 : right - 1]), clear + 2)

    def test_preview_images_keep_the_brand_colors(self) -> None:
        self.write_palette_film()
        self.reels("render", self.project, "--quality", "draft", "--size", "720p")
        film = shown_colors(self.project / "out/text.mp4", 1, (point for _, point in PALETTE.values()))
        for kind, ending in (("gif", "gif"), ("apng", "png"), ("webp", "webp")):
            self.reels("preview-image", self.project, "--format", kind, "--from", "1", "--to", "2")
            shown = self.assert_palette(self.project / f"out/text.preview.{ending}", self.TOLERANCE + 1)
            for part, before, after in zip(PALETTE, film, shown, strict=True):
                with self.subTest(kind=kind, part=part, film=before, preview=after):
                    self.assertLessEqual(max(abs(a - b) for a, b in zip(before, after, strict=True)), 2)

    def test_preview_images_loop_for_ever(self) -> None:
        self.write("work/projects/text/data/film.json", self.film)
        image = ("preview-image", self.project, "--from", "1.5", "--to", "2.5", "--fps", "10", "--width", "360")
        for kind, ending, loop in (
            ("gif", "gif", rb"NETSCAPE2\.0\x03\x01\x00\x00\x00"),
            ("apng", "png", rb"acTL\x00\x00\x00\x0a\x00\x00\x00\x00"),
            ("webp", "webp", rb"(?s)ANIM\x06\x00\x00\x00....\x00\x00"),
        ):
            output = self.reels(*image, "--format", kind)
            self.assertIn("360 x 640 px, 10 fps", output)
            self.assertIn("Reduced to fit the limit: nothing.", output)
            with self.subTest(kind=kind):
                self.assertRegex((self.project / f"out/text.preview.{ending}").read_bytes(), loop)
        animation = self.project / "out/text.preview.png"
        self.assertEqual(animation.read_bytes()[25], 6, "browsers show holes in an animation without RGBA pixels")
        command = ["ffmpeg", "-v", "error", "-i", str(animation), "-pix_fmt", "rgba"]
        pixels = subprocess.run([*command, "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        self.assertEqual((len(pixels), set(pixels[3::4])), (10 * 360 * 640 * 4, {255}))

    def test_preview_image_comes_from_the_finished_film_until_the_project_changes(self) -> None:
        self.write("work/projects/text/data/film.json", self.film)
        self.reels("render", self.project, "--quality", "draft", "--size", "720p")
        film, first, second = self.project / "out/text.mp4", self.root / "first.gif", self.root / "second.gif"
        image = ("preview-image", self.project, "--from", "1.5", "--to", "2.5", "--out")
        output = self.reels(*image, first)
        self.assertIn("Source: 1.5 to 2.5 s of ", output)
        self.assertIn("Not checked: files outside the project that none of its files names in full.", output)
        self.write("work/projects/text/data/film.json", self.film)
        before = film.read_bytes()
        output = self.reels(*image, second)
        self.assertRegex(output, r"Source: a new draft of 1\.5 to 2\.5 s, .*film\.json changed after")
        self.assertNotIn("Not checked", output)
        self.assertEqual(film.read_bytes(), before)
        for file in (first, second):
            self.assertEqual(len(raw_pictures(file, (9, 16))), 25)
            for moment in (0, 0.4, 0.6, 0.8):
                with self.subTest(file=file.name, moment=moment):
                    self.assertLess(picture_distance((file, moment), (film, moment + 1.5)), 2)

    def test_preview_image_stays_below_the_limit_or_keeps_the_old_file(self) -> None:
        self.write("work/projects/text/data/film.json", self.film)
        image, file = ("preview-image", self.project, "--max-mb"), self.project / "out/text.preview.gif"
        self.assertRegex(self.reels(*image, "0.05"), r"Reduced to fit the limit: frame rate from 25 to \d")
        self.assertLessEqual(file.stat().st_size, 50_000)
        before = file.read_bytes()
        output = self.reels(*image, "0.005", code=2)
        self.assertRegex(output, r"cannot save 3 s as gif within 0\.005 MB: the smallest try has .* at 270 px, 10 fps")
        self.assertEqual([(item.name, item.read_bytes()) for item in file.parent.iterdir()], [(file.name, before)])

    def test_try_of_a_preview_image_ends_soon_after_the_largest_size(self) -> None:
        film, out = self.root / "noise.mp4", self.root / "try"
        noise = "testsrc2=s=270x480:r=10:d=2,noise=alls=60:allf=t"
        run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", noise, "-c:v", "libx264", film)
        source = Source(film, 270, 480, Fraction(10), Span(0, 20, 10), 0)
        for kind in ("gif", "apng"):
            recipe = plan(Request(FORMATS[kind], 1), source)[0]
            whole = encode(source, FORMATS[kind], recipe, kind, out)
            with self.subTest(kind=kind):
                self.assertEqual(encode(source, FORMATS[kind], recipe, kind, out, whole // 4), whole // 4)
                self.assertLess(out.stat().st_size, whole / 2)
                self.assertEqual(encode(source, FORMATS[kind], recipe, kind, out, whole * 2), whole)

    def test_own_track_is_cut_faded_and_brought_to_the_target(self) -> None:
        self.track("work/assets/music/song.wav", "volume=0.05:enable=lt(t\\,9),volume=0:enable=lt(t\\,2)")
        for name, volume, target in (("song.wav", 1, -14), ("song.mp3", 0.5, -20)):
            source, file = self.root / "work/assets/music/song.wav", self.root / "work/assets/music" / name
            if source != file:
                subprocess.run(["ffmpeg", "-v", "error", "-i", str(source), "-b:a", "192k", str(file)], check=True)
            audio = {"file": f"work/assets/music/{name}", "start_s": 1, "volume": volume, "fade_out_s": 1}
            self.write("work/projects/text/data/film.json", self.film | {"audio": audio})
            self.assertIn(
                f"[WARN] film.json: work/assets/music/{name} has no license", self.reels("check", self.project)
            )
            output = self.reels("render", self.project, "--quality", "draft")
            with self.subTest(file=name):
                self.assertRegex(output, rf"\[OK\] loudness .*target {target}")
                self.assertAlmostEqual(sound_start(self.project / "out/text.mp4"), 1, delta=0.05)

    def test_music_is_low_under_the_voice_and_returns_in_the_pauses(self) -> None:
        self.voice_and_music()
        out, part = self.project / "out/text.mp4", self.root / "part.mp4"
        output = self.reels("render", self.project, "--quality", "draft", "--size", "720p")
        self.assertRegex(output, r"\[OK\] voice is 1[45] dB above the music")
        self.assertAlmostEqual(analyse(out).integrated, -14, delta=0.5)
        music = sound_levels(out, self.ONLY_MUSIC)
        self.assertAlmostEqual(len(music), 800, delta=5)
        for name, start, end in (("start", 0.1, 0.8), ("pause", 3.6, 5.3), ("after the voice", 7.1, 7.9)):
            with self.subTest(part=name):
                self.assertAlmostEqual(min(music[round(start * 100) : round(end * 100)]), music[450], delta=0.3)
        for name, start, end in (("two words with a gap", 1.05, 2.95), ("last words", 5.55, 6.35)):
            with self.subTest(part=name):
                self.assertAlmostEqual(max(music[round(start * 100) : round(end * 100)]), music[450] - 12, delta=0.5)
        self.assertLess(max(abs(second - first) for first, second in itertools.pairwise(music[5:795])), 1.6)
        for (start, end), seconds in (((5.3, 5.6), 0.1), ((2.9, 3.6), 0.5)):
            moving = [level for level in music[round(start * 100) : round(end * 100)] if 1 < music[450] - level < 11]
            with self.subTest(change=seconds):
                self.assertAlmostEqual(len(moving) / 100, seconds * 10 / 12, delta=0.03)
        self.reels("render", self.project, "--quality", "draft", "--size", "720p", *self.SHORT_PART, "--out", part)
        levels = sound_levels(part, self.ONLY_MUSIC)
        for second in (0.5, 2.2):
            self.assertAlmostEqual(levels[round(second * 100)], music[round((second + 4) * 100)], delta=0.3)

    def test_covered_and_silent_voices_are_named(self) -> None:
        self.voice_and_music(duck_db=1)
        options = ("--quality", "draft", "--size", "720p", *self.SHORT_PART)
        self.assertRegex(self.reels("render", self.project, *options), r"\[WARN\] voice is [34] dB above the music")
        self.track("voice.wav", "volume=0")
        self.assertIn("voice.wav is silent", self.reels("render", self.project, code=2))
        film = json.loads((self.project / "data/film.json").read_text(encoding="utf-8"))
        self.write("work/projects/text/data/film.json", film | {"audio": film["music"]})
        self.assertIn("[FAIL] film.json: audio cannot be used", self.reels("check", self.project, code=1))

    def voice_and_music(self, **changes: float) -> None:
        """Make an 8 s film. The voice is a low tone from 1 to 3 s and from 5.5 to 6.4 s, the music is a high tone.

        ffmpeg 6.1 measures the voice 14.8 dB above the lowered music and ffmpeg 8.0 measures 14.1 dB.
        """
        silent = "+".join(f"between(t,{start},{end})" for start, end in ((0, 1), (2.2, 2.4), (3, 5.5), (6.4, 7)))
        self.track("voice.wav", f"volume=0:enable='{silent}',atrim=end=6.5,lowpass=f=500,lowpass=f=500")
        self.track("music.mp3", "volume=7,aresample=22050", frequency=3000)
        sounds = {"voice": {"file": "voice.wav"}, "music": {"file": "music.mp3"}}
        self.write("work/projects/text/data/film.json", self.film | {"duration_s": 8} | sounds | changes)

    def test_voice_music_and_ten_effects_play_at_their_own_times(self) -> None:
        tones = (700, 1000, 1400, 2000, 4200, 5600, 7000, 8500, 10000, 12000)
        for tone in tones:
            self.track(f"{tone}.wav", "atrim=end=0.1", seconds=1, frequency=tone)
        self.track("voice.wav", "anull", seconds=2, frequency=300)
        self.track("music.mp3", "anull", frequency=3000)
        self.film["scenes"][1]["name"] = "second"
        starts = {tone: 0.1 + number * 0.37 for number, tone in enumerate(tones)}
        tracks = [{"file": f"{tone}.wav", "role": "effect", "at": at} for tone, at in starts.items()]
        tracks[7] |= {"scene": "second", "at": -0.2}
        tracks += [{"file": "voice.wav", "role": "voice", "at": 1.5}, {"file": "music.mp3", "role": "music"}]
        for change in (2, 2.6):
            self.film["scenes"][0]["end"] = self.film["scenes"][1]["start"] = change
            self.write("work/projects/text/data/film.json", self.film | {"tracks": tracks})
            output = self.reels("render", self.project, "--quality", "draft", "--size", "720p")
            self.assertIn("[OK] voice is 14 dB above the music", output)
            self.assertRegex(output, r"\[OK\] loudness .*target -14")
            for tone, start in (starts | {8500: change - 0.2, 300: 1.5}).items():
                with self.subTest(scene_starts=change, tone=tone):
                    levels = self.tone_levels(tone)
                    heard = [step / 100 for step, level in enumerate(levels) if level > max(levels) - 12]
                    self.assertAlmostEqual(heard[0], start, delta=0.02)
                    self.assertAlmostEqual(len(heard) / 100, 2 if tone == 300 else 0.1, delta=0.03)
            music = self.tone_levels(3000)
            self.assertAlmostEqual(music[60] - music[250], 12, delta=0.5)

    def test_stems_have_the_length_of_the_film_and_add_up_to_its_sound(self) -> None:
        self.track("voice.wav", "volume=0:enable='between(t,1,2)'", seconds=3, frequency=300)
        self.track("music.mp3", "anull", frequency=3000)
        self.track("bell.wav", "atrim=end=0.2", seconds=1, frequency=700)
        clip = ["-f", "lavfi", "-i", "color=gray:s=180x320:r=30:d=2", "-f", "lavfi", "-i", "sine=1200:d=2"]
        run("ffmpeg", "-v", "error", *clip, "-c:v", "libx264", "-pix_fmt", "yuv420p", self.root / "clip.mp4")
        voice, music = {"file": "voice.wav"}, {"file": "music.mp3"}
        scenes = [self.film["scenes"][0] | {"clip": {"file": "clip.mp4", "volume": 0.3}}, self.film["scenes"][1]]
        bell = {"file": "bell.wav", "role": "effect", "at": 3.5, "volume": 0.5}
        for sounds, roles in (
            ({"voice": voice, "music": music}, ("voice", "music")),
            ({"voice": voice, "music": music, "scenes": scenes}, ("voice", "music", "clip")),
            ({"voice": voice, "music": music, "tracks": [bell]}, ("voice", "music", "effect")),
        ):
            self.write("work/projects/text/data/film.json", self.film | sounds)
            output = self.reels("render", self.project, "--stems", "--quality", "draft", "--size", "720p")
            film, other = (self.project / f"out/text{name}.mp4" for name in ("", ".no-music"))
            stems = [film.with_suffix(f".{role}.wav") for role in roles]
            with self.subTest(roles=roles):
                self.assertEqual({len(sound_samples(stem)) for stem in stems}, {4 * 48000})
                self.assertLess(difference_level(film, stems), -35, output)
                self.assertLess(difference_level(other, [stem for stem in stems if "music" not in stem.name]), -35)
                self.assertEqual(picture_stream(film), picture_stream(other))

    def tone_levels(self, tone: int) -> list[float]:
        band = ",".join([f"bandpass=f={tone}:width_type=q:w=6"] * 3)
        return sound_levels(self.project / "out/text.mp4", band)

    def test_scene_changes_land_on_the_beats_of_the_music(self) -> None:
        clicks = "aevalsrc='0.5*sin(5500*t)*exp(-12*mod(t+0.4,0.6))':duration=12"
        run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", clicks, self.write("song.wav", ""))
        scenes = [
            {"start": start, "end": end, "text": text, "size": 160, "y": y, "fade_s": 0}
            for start, end, text, y in ((0, 2, "First", 600), (2, 4.1, "Second", 900), (4.1, 6, "Third", 1200))
        ]
        audio = {"file": "song.wav", "start_s": 1, "volume": 0.5}
        film = self.film | {"duration_s": 6, "scenes": scenes, "audio": audio}
        self.write("work/projects/text/data/film.json", film)
        self.assertIn("tempo: 100.0 BPM", self.reels("beats", self.project))
        self.reels("beats", self.project, "--snap", "--yes")
        self.assertIn("2 of 2 scene changes", self.reels("check", self.project, "--beats"))
        self.reels("render", self.project, "--quality", "draft", "--size", "720p")
        pictures = raw_pictures(self.project / "out/text.mp4", (36, 64))
        distances = [max(abs(a - b) for a, b in zip(*pair, strict=True)) for pair in itertools.pairwise(pictures)]
        cuts = [frame / 30 for frame, distance in enumerate(distances, start=1) if distance > 50]
        self.assertEqual(cuts, [2.2, 4])
        self.reels("beats", self.project, self.project / "out/text.mp4")
        heard = json.loads((self.project / "data/beats.json").read_text(encoding="utf-8"))["beats"]
        for cut in cuts:
            self.assertLess(min(abs(beat - cut) for beat in heard), 1 / 30)

    def test_beats_of_a_video_with_a_late_sound_are_where_the_film_has_them(self) -> None:
        clicks = "aevalsrc='0.9*sin(6283*t)*lt(mod(t+0.25,0.5),0.02)':duration=8:sample_rate=48000"
        inputs = ("-f", "lavfi", "-i", "color=gray:s=320x180:d=8", "-itsoffset", "0.78", "-f", "lavfi", "-i", clicks)
        run("ffmpeg", "-v", "error", "-y", *inputs, self.write("song.mp4", ""))
        film = self.film | {"duration_s": 6, "audio": {"file": "song.mp4"}}
        self.write("work/projects/text/data/film.json", film)
        self.reels("render", self.project, "--quality", "draft", "--size", "720p")
        for files in ((), (self.project / "out/text.mp4",)):
            with self.subTest(files=files):
                self.reels("beats", self.project, *files)
                heard = json.loads((self.project / "data/beats.json").read_text(encoding="utf-8"))["beats"]
                self.assertLess(min(abs(beat - 1.03) for beat in heard), 1 / 30)

    def test_short_and_silent_tracks_are_handled(self) -> None:
        self.track("song.wav", "anull", seconds=2)
        self.write("work/projects/text/data/film.json", self.film | {"audio": {"file": "song.wav"}})
        self.reels("render", self.project, "--quality", "draft")
        streams = probe(self.project / "out/text.mp4")
        self.assertAlmostEqual(float(streams["audio"]["duration"]), 4, delta=0.05)
        self.track("song.wav", "volume=0")
        self.assertIn("song.wav is silent", self.reels("render", self.project, code=2))
        self.write("work/projects/text/data/film.json", self.film | {"audio": {"file": "song.wav", "start_s": 60}})
        self.assertIn("starts at 60 s", self.reels("render", self.project, code=2))

    def test_sound_that_does_not_store_its_length_is_used(self) -> None:
        self.track("song.wav", "anull")
        command = ["ffmpeg", "-v", "error", "-i", str(self.root / "song.wav"), "-f", "webm", "pipe:1"]
        (self.root / "voice.webm").write_bytes(subprocess.run(command, check=True, capture_output=True).stdout)
        audio = {"file": "voice.webm", "start_s": 1}
        self.write("work/projects/text/data/film.json", self.film | {"audio": audio})
        self.assertIn("[OK] loudness", self.reels("render", self.project, "--quality", "draft"))
        self.write("work/projects/text/data/film.json", self.film | {"audio": audio | {"start_s": 60}})
        self.assertIn("starts at 60 s", self.reels("render", self.project, code=2))

    def write_captions(self, spans: list[tuple[float, float, str]], **film: object) -> None:
        """Give the film dark captions in white boxes, which cover whole pixels of a small picture."""
        items = [{"start": start, "end": end, "text": text} for start, end, text in spans]
        self.write("work/projects/text/data/captions.json", {"captions": items})
        style = {"file": "work/projects/text/data/captions.json", "size": 60, "color": "#000000", "y": 1000}
        captions = {"captions": style | {"box_color": "#FFFFFF"}}
        self.write("work/projects/text/data/film.json", self.film | captions | film)

    def caption_lines(self, pixels: bytes) -> int:
        """Count the caption lines in a picture that is 20 times smaller than the layout."""
        return sum(min(pixels[54 * (top // 20) + 25 :][:4]) > 60 for top in (1040, 1112))

    def test_captions_follow_the_voice(self) -> None:
        voice = "volume=0:enable=not(between(t\\,0.5\\,1.2)+between(t\\,1.3\\,2.5))"
        self.track("voice.wav", voice, seconds=4)
        spans = [(0.5, 1.2, "MMMMMMMM"), (1.3, 2.5, "MMMMMMMM\nMMMMMMMM")]
        self.write_captions(spans, audio={"file": "voice.wav"})
        self.assertNotIn("[FAIL]", self.reels("check", self.project))
        self.assertIn("[OK] loudness", self.reels("render", self.project, "--quality", "draft", "--size", "720p"))
        out = self.project / "out/text.mp4"
        shown = list(map(self.caption_lines, raw_pictures(out, (54, 96))))
        self.assertEqual(shown, [0] * 15 + [1] * 21 + [0] * 3 + [2] * 36 + [0] * 45)
        self.assertAlmostEqual(sound_start(out), 0.5, delta=1 / 30)

    def test_cover_shows_the_caption_of_its_moment(self) -> None:
        self.write_captions([(0.5, 1, "MMMMMMMM"), (1, 1.5, "MMMMMMMM\nMMMMMMMM")])
        for moment, size, lines in (("0.4", "720p", 0), ("0.99", "1080p", 1), ("1", "4k", 2)):
            with self.subTest(moment=moment):
                self.reels("cover", self.project, "--at", moment, "--size", size)
                self.assertEqual(self.caption_lines(raw_picture(self.project / "out/cover.png", 0, (54, 96))), lines)

    def test_every_one_of_many_captions_is_drawn(self) -> None:
        spans = [(index / 10, index / 10 + 0.06, "MMMMMMMM") for index in range(150)]
        self.write_captions(spans, duration_s=15, scenes=[{"start": 0, "end": 15, "text": "Many", "y": 600}])
        self.reels("render", self.project, "--quality", "draft", "--size", "720p")
        shown = list(map(self.caption_lines, raw_pictures(self.project / "out/text.mp4", (54, 96))))
        self.assertEqual(shown, [1, 1, 0] * 150)

    def test_check_names_the_caption_outside_the_safe_area(self) -> None:
        self.write_captions([(0, 1, "Short"), (1, 2, "Much too long for one line of a film")])
        wide = "film.json: caption 2 'Much too long for one line of...': left edge at"
        self.assertIn(wide, self.reels("check", self.project, code=1))
        self.assertIn("caption 2 'Much too long", self.reels("render", self.project, code=2))

    def track(self, name: str, filters: str, seconds: int = 10, frequency: int = 330) -> None:
        path = self.write(name, "")
        source = f"sine=frequency={frequency}:duration={seconds}:sample_rate=44100"
        command = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", source, "-af", filters, str(path)]
        subprocess.run(command, check=True)

    def test_special_characters_are_drawn_as_written(self) -> None:
        texts = ("100%", "a%b", "a\\b", "a:b", "it's", "%{pts}", "a,b;c[d]")
        pieces = [
            {"start": index, "end": index + 1, "text": text, "size": 160, "y": 800, "fade_s": 0.05}
            for index, text in enumerate(texts)
        ]
        plain = [scene | {"text": "a"} for scene in pieces]
        for name, scenes in (("special", pieces), ("plain", plain)):
            self.write("work/projects/text/data/film.json", self.film | {"duration_s": len(texts), "scenes": scenes})
            self.reels("render", self.project, "--quality", "draft", "--out", self.root / f"{name}.mp4")
        for index, text in enumerate(texts):
            special, single = (
                sum(value > 128 for value in raw_picture(self.root / f"{name}.mp4", index + 0.5, (360, 640)))
                for name in ("special", "plain")
            )
            with self.subTest(text=text):
                self.assertGreater(special, single * 1.3)

    def test_values_are_drawn_like_texts_written_by_hand(self) -> None:
        name, marks = "Żółty: 'a' 100% %{x}", "{name}\n{price} EUR"
        scene = self.film["scenes"][0] | {"size": 60, "fade_s": 0}
        with_params = self.film | {"params": PARAMS, "scenes": [scene | {"text": marks}]}
        by_hand = self.film | {"scenes": [scene | {"text": f"{name}\n49.5 EUR"}]}
        values = ("--set", f"name={name}", "--set", "price=49.50")
        for file, film, options in (("given", with_params, values), ("usual", with_params, ()), ("hand", by_hand, ())):
            self.write("work/projects/text/data/film.json", film)
            self.reels("cover", self.project, "--at", "1", "--out", self.root / f"{file}.png", *options)
        given, usual, hand = ((self.root / f"{file}.png", 0.0) for file in ("given", "usual", "hand"))
        self.assertEqual(picture_distance(given, hand), 0)
        self.assertGreater(picture_distance(given, usual), 1)

    def test_missing_font_gives_a_readable_error(self) -> None:
        self.write("work/projects/text/data/film.json", self.film | {"font": "work/assets/fonts/None.ttf"})
        self.assertIn("missing font file", self.reels("render", self.project, code=2))

    def test_characters_missing_in_the_font_stop_every_command(self) -> None:
        scene = {"start": 0, "end": 2, "text": "Hi 你", "y": 800}
        self.write("work/projects/text/data/film.json", self.film | {"scenes": [scene]})
        message = f"characters missing in {self.film['font']}, use another font or change the text: 你 (U+4F60)"
        for command, options, code in (
            ("check", (), 1),
            ("render", (), 2),
            ("cover", ("--at", "1"), 2),
            ("frames", (), 2),
        ):
            with self.subTest(command=command):
                self.assertIn(f"scene 1: {message}", self.reels(command, self.project, *options, code=code))

    def test_characters_that_are_not_reported_draw_nothing(self) -> None:
        pictures = []
        for name, text in (("plain", "Hi there"), ("hidden", "Hi\u200b\u2060\ufe0f\u00a0th\u00ad\ufeffere")):
            scene = {"start": 0, "end": 2, "text": text, "y": 800}
            self.write("work/projects/text/data/film.json", self.film | {"scenes": [scene]})
            self.reels("cover", self.project, "--at", "1", "--out", self.root / f"{name}.png")
            pictures.append(raw_picture(self.root / f"{name}.png", 0, (1080, 1920)))
        self.assertGreater(max(pictures[0]), 200, "no text")
        self.assertTrue(pictures[0] == pictures[1], "a character without a warning draws something")


class ClipTests(LiveTestCase):
    """The test clips draw the number of each frame as eight black or white bars, so every film frame is compared."""

    NUMBERS = "geq=lum='if(bitand(N,pow(2,floor(X/18))),255,0)':cb=128:cr=128"
    COLORS = ("#804020", "#208040", "#404088", "#808080")
    LIBPLACEBO_TOLERANCE = 12
    DRAFT = ("--quality", "draft", "--size", "720p")

    def setUp(self) -> None:
        super().setUp()
        self.reels("init", "clips")
        self.project = self.root / "work/projects/clips"
        (self.project / "data/motion.json").unlink()

    def video(self, name: str, filters: str, *options: str, source: str = "color=black:s=144x256:r=30:d=4") -> str:
        """Make a clip and return its path from the workspace."""
        file = self.write(f"work/assets/video/{name}", "")
        encoder = ("-c:v", "libx264", "-crf", "12", *options)
        made = run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", source, "-vf", filters, *encoder, file)
        self.assertEqual(made.returncode, 0, made.stderr)
        return file.relative_to(self.root).as_posix()

    def film(self, *scenes: dict[str, object], **changes: object) -> None:
        layout = {"fps": 30, "size": [1080, 1920], "background": "#101018", "font": self.font()}
        film = {"duration_s": scenes[-1]["end"], "scenes": scenes} | layout | changes
        self.write("work/projects/clips/data/film.json", film)

    def render(self, *options: str) -> tuple[str, Path]:
        output = self.reels("render", self.project, *(options or self.DRAFT))
        return output, self.project / f"out/clips{'.preview' if '--from' in options else ''}.mp4"

    def numbers(self, file: Path) -> list[int]:
        """Read the number in the lowest quarter of every picture."""
        pictures = [picture[-8:] for picture in raw_pictures(file, (8, 4))]
        return [sum((value > 128) << bit for bit, value in enumerate(bars)) for bars in pictures]

    def test_each_film_frame_shows_the_right_frame_of_its_clip(self) -> None:
        fast = self.video("fast clip.mkv", self.NUMBERS, source="color=black:s=144x256:r=60:d=2")
        open_gop = ("-x264-params", "keyint=30:min-keyint=30:scenecut=0:open-gop=1")
        slow = self.video("żółty.mp4", self.NUMBERS, *open_gop, source="color=black:s=144x256:r=30:d=6")
        self.film(
            {"start": 0, "end": 1, "clip": {"file": fast, "from_s": 0.5}},
            {"start": 1, "end": 3, "text": "Second", "y": 200, "clip": {"file": slow, "from_s": 2.9667}},
        )
        expected = [*range(30, 90, 2), *range(89, 149)]
        self.assertEqual(self.numbers(self.render()[1]), expected)
        preview = self.render("--quality", "draft", "--size", "4k", "--from", "0.9", "--to", "1.2")[1]
        self.assertEqual(self.numbers(preview), expected[27:36])
        for moment, size in ((0, "720p"), (1, "4k"), (2.9, "1080p")):
            with self.subTest(cover=moment, size=size):
                self.reels("cover", self.project, "--at", str(moment), "--size", size)
                self.assertEqual(self.numbers(self.project / "out/cover.png"), [expected[round(moment * 30)]])

    def test_sheet_shows_the_clip_and_the_caption_of_each_moment(self) -> None:
        file = self.video("bars.mp4", self.NUMBERS)
        captions = {"captions": [{"start": 1, "end": 2, "text": "MMMMMMMM"}]}
        self.write("captions.json", captions)
        style = {"file": "captions.json", "size": 60, "y": 1000, "color": "#FF0000", "box_color": "#FF0000"}
        texts = [{"text": "One", "y": 400}, {"text": "Two", "y": 600, "start": 1}]
        self.film({"start": 0, "end": 3, "texts": texts, "clip": {"file": file, "from_s": 1}}, captions=style)
        self.reels("frames", self.project, "--at", "2", "0.99", "1", "1.99")
        sheet = self.project / "out/frames.png"
        for tile, (number, has_caption) in enumerate(((90, False), (59, False), (60, True), (89, True))):
            left = tile * 368
            with self.subTest(tile=tile):
                bars = raw_picture(sheet, 0, (8, 4), f"360:640:{left}:0")[-8:]
                self.assertEqual(sum((value > 128) << bit for bit, value in enumerate(bars)), number)
                red, green, blue = raw_picture(sheet, 0, (1, 1), f"60:10:{left + 150}:342", "rgb24")
                self.assertEqual(red > 200 and max(green, blue) < 60, has_caption, (red, green, blue))

    def test_phone_clip_with_rotation_and_a_changing_frame_rate(self) -> None:
        pause = "select='lt(n,30)+gte(n,60)'"
        file = self.root / self.video("lying.mp4", f"{self.NUMBERS},{pause},transpose=clock", "-fps_mode", "vfr")
        phone = file.with_name("phone.mp4")
        run("ffmpeg", "-v", "error", "-display_rotation", "90", "-i", file, "-c", "copy", phone)
        self.assertEqual((probe(phone)["video"]["width"], probe(phone)["video"]["height"]), (256, 144))
        self.film({"start": 0, "end": 3, "clip": {"file": "work/assets/video/phone.mp4", "from_s": 0.5}})
        expected = [*range(15, 30), *[29] * 30, *range(60, 105)]
        self.assertEqual(self.numbers(self.render()[1]), expected)

    def test_two_minutes_from_a_phone_stay_in_sync_to_the_last_second(self) -> None:
        kept = "lt(n,900)+between(n,900,2399)*gt(mod(n,5),0)+gte(n,2400)*gt(mod(n,7),2)"
        shown = [n for n in range(3600) if n < 900 or (n < 2400 and n % 5) or (n >= 2400 and n % 7 > 2)]
        source = "color=black:s=144x256:r=30:d=120[out0];aevalsrc='0.5*sin(2764*t)*lt(mod(t,17),0.3)':d=120[out1]"
        clock = ("-fps_mode", "vfr", "-bsf:a", "setts=ts=TS*1.002")
        file = self.video("take.mp4", f"{self.NUMBERS},select='{kept}'", *clock, source=source)
        self.assertNotEqual(*(probe(self.root / file)["video"][f"{name}_frame_rate"] for name in ("r", "avg")))
        self.film({"start": 0, "end": 119.9, "clip": {"file": file, "volume": 1}})
        film = self.render()[1]
        expected = [shown[bisect_right(shown, frame) - 1] % 256 for frame in range(3597)]
        self.assertEqual(self.numbers(film), expected)
        log = run("ffmpeg", "-nostats", "-i", film, "-vn", "-af", "silencedetect=n=-30dB:d=1", "-f", "null", "-").stderr
        beeps = [float(moment) for moment in re.findall(r"silence_end: (\S+)", log)]
        for number, beep in enumerate(beeps, start=1):
            self.assertAlmostEqual(beep, number * 17 * 1.002, delta=0.01)
        self.assertEqual(len(beeps), 7)

    def test_every_kind_of_color_is_converted_to_bt709(self) -> None:
        bands = [f"drawbox=y={64 * row}:h=64:color={color}:t=fill" for row, color in enumerate(self.COLORS)]
        drawn = ",".join([*bands, "format=gbrp", "setparams=color_primaries=bt709:color_trc=bt709"])
        yuv = "out_range=tv,format=yuv420p,setparams=colorspace=unknown:color_primaries=unknown:color_trc=unknown"
        linear = f"{drawn},zscale=t=linear:npl=203,format=gbrpf32le"
        kinds = {
            "small": f"{drawn},scale=out_color_matrix=bt601:{yuv}",
            "large": f"{drawn},scale=720:1280:out_color_matrix=bt709:{yuv}",
            "hlg": f"{linear},zscale=p=bt2020:t=arib-std-b67:m=bt2020nc:r=tv:npl=203:agamma=0,format=yuv420p10le",
            "pq": f"{linear},zscale=p=bt2020:t=smpte2084:m=bt2020nc:r=tv:npl=203,format=yuv420p10le",
        }
        source = "color=black:s=144x256:r=30:d=1,format=rgb24"
        clips = [self.video(f"{name}.mp4", filters, source=source) for name, filters in kinds.items()]
        tags = [probe(self.root / clip)["video"].get("color_transfer") for clip in clips]
        self.assertEqual(tags, [None, None, "arib-std-b67", "smpte2084"])
        shown = [{"file": clip, "stabilize": steady} for steady in (False, True) for clip in clips]
        self.film(*({"start": index, "end": index + 1, "clip": clip} for index, clip in enumerate(shown)))
        film = self.render()[1]
        points = [(540, 240 + 480 * row) for row in range(4)]
        exact = PaletteTestCase.TOLERANCE
        mapped = self.LIBPLACEBO_TOLERANCE if libplacebo.is_usable() else exact
        for index, (clip, tolerance) in enumerate(zip(shown, (exact, exact, mapped, mapped) * 2, strict=True)):
            for name, color in zip(self.COLORS, shown_colors(film, index + 0.5, points), strict=True):
                with self.subTest(clip=clip, expected=name, shown=color):
                    distance = max(abs(a - b) for a, b in zip(color, bytes.fromhex(name[1:]), strict=True))
                    self.assertLessEqual(distance, tolerance)
        names = ("color_space", "color_primaries", "color_transfer", "color_range")
        self.assertEqual([probe(film)["video"].get(name) for name in names], ["bt709", "bt709", "bt709", "tv"])

    def test_space_around_a_wide_clip_is_filled_in_four_ways(self) -> None:
        bars = "geq=lum='if(bitand(255-N,pow(2,floor(X/40))),255,0)':cb=128:cr=128"
        beeps = "aevalsrc='0.5*sin(18850*t)*between(mod(t,0.5),0.35,0.45)':d=3"
        file = self.video("table.mp4", bars, source=f"color=black:s=320x180:r=30:d=3[out0];{beeps}[out1]")
        wall = self.video("żółta ściana.png", "null", "-c:v", "png", "-frames:v", "1", source="color=#208040:s=400x300")
        colors = {name: {"$type": "color", "$value": value} for name, value in (("a", "#FF3B30"), ("b", "#101018"))}
        self.write("work/assets/brand/theme.json", colors)
        fills = ({"fill": "color"}, {"fill": "gradient"}, {"fill": "image", "fill_image": wall}, {"fill": "blur"})
        clips = [
            {"file": file, "fit": "contain", "y": 640, "volume": 1, "from_s": index / 2} | fill
            for index, fill in enumerate(fills)
        ]
        starts = (0, 0.8, 1.6, 2.4)
        self.film(
            *({"start": start, "end": start + 0.8, "clip": clip} for start, clip in zip(starts, clips, strict=True))
        )
        film = self.render()[1]
        for moment, *expected in ((0, "#FF3B30", "#FF3B30"), (1, "#FF3B30", "#101018"), (2, "#208040", "#208040")):
            for name, color in zip(expected, shown_colors(film, moment, ((540, 2), (540, 1917))), strict=True):
                with self.subTest(moment=moment, expected=name, shown=color):
                    distance = max(abs(a - b) for a, b in zip(color, bytes.fromhex(name[1:]), strict=True))
                    self.assertLessEqual(distance, PaletteTestCase.TOLERANCE)
        white = bright_rows(film, 0)
        self.assertEqual(set(white.values()), {(0, 1079)})
        self.assertAlmostEqual(min(white), 640, delta=2)
        self.assertAlmostEqual(len(white), 1080 * 9 / 16, delta=2)
        pictures = raw_pictures(film, (8, 48))
        shown = [255 - sum((value > 128) << bit for bit, value in enumerate(picture[160:168])) for picture in pictures]
        self.assertEqual(shown, [index * 15 + frame for index in range(4) for frame in range(24)])
        around = b"".join(picture[: 15 * 8] + picture[32 * 8 :] for picture in pictures[72:])
        self.assertAlmostEqual(max(around), 255 * FILL_BRIGHTNESS, delta=5)
        edge = raw_picture(film, 2.5, (1080, 1), "iw:2:0:200")
        self.assertGreater(sum(20 < value < 128 for value in edge), 60, "the picture around the clip is sharp")
        beeping = [level > -40 for level in sound_levels(film, "highpass=f=1000")]
        heard = [index / 100 for index, beep in enumerate(beeping) if beep and not beeping[index - 1]]
        for start, beep in zip(starts, heard, strict=True):
            self.assertAlmostEqual(beep, start + 0.35, delta=0.02)

    def test_shaky_clip_is_steady_and_measured_once(self) -> None:
        file = shaky_clip(self.root / "work/assets/video/drżące ujęcie.mp4").relative_to(self.root).as_posix()
        shake = []
        for value in (False, True):
            self.film({"start": 0, "end": 3, "clip": {"file": file, "stabilize": value}})
            output, film = self.render()
            shake.append(restlessness(film))
            self.assertEqual(f"[OK] {file}: stabilized, zoom " in output, value, output)
        self.assertLess(shake[1], shake[0] / 5, shake)
        cache = self.root / stabilize.CACHE
        (saved,) = cache.iterdir()
        state = saved.stat()
        self.film({"start": 0, "end": 3, "clip": {"file": file, "stabilize": 0.2}})
        self.reels("frames", self.project, "--at", "1")
        self.assertEqual([entry.stat().st_mtime_ns for entry in cache.iterdir()], [state.st_mtime_ns])

    def test_planned_zoom_leaves_no_empty_border(self) -> None:
        path = [(35 * math.sin(n * 1.9), 25 * math.sin(n * 2.3), 0.03 * math.sin(n * 1.3)) for n in range(31)]
        planned = stabilize.plan(movements(path), (540, 960), 30, 1)
        self.assertGreater(planned.zoom, 0.1)
        black = f"{','.join(stabilize.transform('moves.trf'))}:crop=black,format=gray"
        for moves, has_border in ((planned, False), (replace(planned, visible=1), True)):
            moves.save(self.root / "moves.trf")
            source = ("-f", "lavfi", "-i", "color=white:s=540x960:r=30:d=1", "-vf", black)
            made = run("ffmpeg", "-v", "error", "-y", *source, "-c:v", "ffv1", "white.mkv", cwd=self.root)
            self.assertEqual(made.returncode, 0, made.stderr)
            darkest = [min(picture) for picture in raw_pictures(self.root / "white.mkv", (540, 960))]
            with self.subTest(has_border=has_border):
                self.assertEqual(min(darkest) < 200, has_border, darkest)

    def talk(self, name: str, sound: str) -> str:
        """Make a gray clip of 4 s with sound."""
        return self.video(name, "format=yuv420p", source=f"color=gray:s=144x256:r=30:d=4[out0];{sound}[out1]")

    def test_three_clips_with_text_play_their_sound_off_quiet_and_full(self) -> None:
        full = self.talk("full.mp4", "sine=frequency=330:duration=4,volume=0.1")
        quiet = self.talk("quiet.mp4", "sine=frequency=500:duration=4")
        contain = {"file": full, "fit": "contain"}
        self.film(
            {"start": 0, "end": 1.5, "text": "Full", "size": 160, "clip": {"file": full, "volume": 1}},
            {"start": 1.5, "end": 3, "text": "Quiet", "size": 160, "clip": {"file": quiet, "volume": 0.2}},
            {"start": 3, "end": 4.5, "text": "Off", "size": 160, "clip": contain},
        )
        output, film = self.render()
        self.assertRegex(output, r"\[OK\] loudness .*target -14")
        first, second, third = (
            analyse(film, f"atrim=start={start}:duration=1.4").integrated for start in (0.05, 1.55, 3.05)
        )
        self.assertAlmostEqual(first - second, 20 * log10(1 / 0.2), delta=1)
        self.assertLess(third, -60)
        for moment in (1, 2.5, 4):
            text = raw_picture(film, moment, (180, 40), "iw:ih*200/1920:0:ih*860/1920")
            self.assertGreater(max(text), 240, f"no text on the clip at {moment} s")

    def test_sound_of_a_clip_is_in_time_and_joins_the_own_audio(self) -> None:
        clip = self.talk("beep.mp4", "sine=frequency=3000:duration=4,volume=0:enable='lt(t,1.5)'")
        scenes = (
            {"start": 0, "end": 1, "text": "Before"},
            {"start": 1, "end": 4, "clip": {"file": clip, "from_s": 1, "volume": 0.5}},
        )
        self.film(*scenes)
        output, film = self.render()
        self.assertRegex(output, r"\[OK\] loudness .*target -20")
        self.assertAlmostEqual(sound_start(film), 1.5, delta=0.05)
        run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=200:duration=4", self.root / "song.wav")
        self.film(*scenes, audio={"file": "song.wav", "volume": 1})
        output, film = self.render()
        self.assertRegex(output, r"\[OK\] loudness .*target -14")
        for start, tones in ((0.2, [True, False]), (2, [True, True])):
            part = f"atrim=start={start}:duration=1"
            heard = [
                analyse(film, part, f"bandpass=f={tone}:width_type=h:w=50").integrated > -40 for tone in (200, 3000)
            ]
            self.assertEqual(heard, tones, f"from {start} s")

    def test_music_goes_down_under_the_voice_and_a_clip_keeps_its_volume(self) -> None:
        clip = self.talk("street.mp4", "sine=frequency=8000:duration=4")
        for name, sound in (
            ("voice.wav", "300:duration=4,volume=0:enable='lt(t,1.5)'"),
            ("music.wav", "3000:duration=4"),
        ):
            run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={sound}", self.root / name)
        sounds = {"voice": {"file": "voice.wav"}, "music": {"file": "music.wav"}}
        self.film({"start": 0, "end": 4, "clip": {"file": clip, "volume": 0.2}}, **sounds)
        output, film = self.render()
        self.assertIn("[OK] voice is 14 dB above the music", output)
        self.assertRegex(output, r"\[OK\] loudness .*target -14")
        for tone, lowered in ((3000, 12), (8000, 0)):
            before, under = (
                analyse(film, f"atrim=start={start}:duration=1", f"bandpass=f={tone}:width_type=h:w=50").integrated
                for start in (0.3, 2.5)
            )
            self.assertAlmostEqual(before - under, lowered, delta=0.5, msg=f"{tone} Hz")
        pause = {"start": 0, "end": 1.5, "clip": {"file": clip, "volume": 1}}
        speech = {"start": 1.5, "end": 4, "clip": {"file": clip, "from_s": 1.5, "volume": 0.5}}
        self.film(pause, speech, voice=sounds["voice"])
        output, _ = self.render("--from", "0", "--to", "0.5", *self.DRAFT)
        self.assertIn("[WARN] voice is 6 dB above the clip in scene 2, it needs at least 10 dB", output)
        self.assertNotIn("scene 1", output)

    def test_sound_made_for_the_picture_is_the_sound_of_the_render(self) -> None:
        clip = self.talk("bell.mp4", "sine=frequency=8000:duration=4,volume=0:enable='lt(t,3)'")
        for name, frequency, silent in (("voice.wav", 300, "lt(t,1.5)"), ("music.wav", 3000, "gt(t,2.5)")):
            sound = f"sine=frequency={frequency}:duration=4,volume=0:enable='{silent}'"
            run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", sound, self.root / name)
        sounds = {"voice": {"file": "voice.wav"}, "music": {"file": "music.wav"}}
        self.film({"start": 0, "end": 4, "clip": {"file": clip, "volume": 0.4}}, **sounds)
        engine = self.project / "data/film.json"
        with contextlib.chdir(self.root):
            made = read_timeline(self.project, engine, load_spec(engine))
            self.render()
            read = read_timeline(self.project, engine, load_spec(engine))
        self.assertIn("made from the project", made.sound_source)
        self.assertIn("read from the finished film", read.sound_source)
        for start in (0.3, 1.8, 2.7, 3.2):
            first, after = (round(time * STEPS_PER_S) for time in (start, start + 0.5))
            before, finished = (fmean(timeline.levels.averages[first:after]) for timeline in (made, read))
            self.assertAlmostEqual(before, finished, delta=0.5, msg=f"from {start} s")

    def test_film_with_silent_clips_keeps_the_plain_tone(self) -> None:
        self.film({"start": 0, "end": 3, "clip": {"file": self.video("silent.mp4", self.NUMBERS)}})
        self.assertRegex(self.render()[0], r"\[OK\] loudness .*target -14")

    def test_clips_that_cannot_fill_their_scene_are_explained(self) -> None:
        clip = self.video("short.mp4", self.NUMBERS)
        self.write("work/assets/video/note.mp4", "not a video")
        self.write("work/assets/video/list.mp4", DASH_LIST.format("short.mp4"))
        self.video("photo.png", "null", "-c:v", "png", "-frames:v", "1")
        self.film(
            {"start": 0, "end": 3.5, "clip": {"file": clip, "from_s": 1.5}},
            {"start": 3.5, "end": 5, "clip": {"file": clip, "volume": 1}},
            {"start": 5, "end": 6, "clip": {"file": "work/assets/video/note.mp4"}},
            {"start": 6, "end": 7, "clip": {"file": "work/assets/video/none.mp4"}},
            {"start": 7, "end": 8, "clip": {"file": "work/assets/video/list.mp4"}},
            {"start": 8, "end": 9, "clip": {"file": "work/assets/video/photo.png"}},
        )
        for command, options, code in (("check", (), 1), ("render", (), 2), ("cover", ("--at", "1"), 2)):
            with self.subTest(command):
                output = self.reels(command, self.project, *options, code=code)
                self.assertIn("2.50 s are left after from_s 1.5, the scene lasts 3.5 s", output)
                self.assertIn("scene 2: the clip work/assets/video/short.mp4 has no sound", output)
                self.assertIn("scene 3: cannot read note.mp4", output)
                self.assertIn("scene 4: missing clip file: work/assets/video/none.mp4", output)
                self.assertIn("scene 5: cannot read list.mp4", output)
                self.assertRegex(output, "scene 6: cannot read photo.png, .* not a video")

    def test_render_never_replaces_a_recording_of_the_film(self) -> None:
        clip = self.video("clip.mp4", self.NUMBERS)
        voice, music = "work/assets/video/voice.mp4", "work/assets/video/music.mp4"
        for name in (voice, music):
            run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=4", "-f", "mp4", self.root / name)
        for sounds in ({"audio": voice}, {"voice": voice, "music": music}):
            fields = {name: {"file": file} for name, file in sounds.items()}
            self.film({"start": 0, "end": 3, "clip": {"file": clip}}, **fields)
            for name in (clip, *sounds.values()):
                with self.subTest(sounds=[*sounds], out=name):
                    file = self.root / name
                    content = file.read_bytes()
                    output = self.reels("render", self.project, *self.DRAFT, "--out", file, code=2)
                    self.assertIn("and the render would replace it. Choose another --out", output)
                    self.assertEqual(file.read_bytes(), content)


class CutTests(LiveTestCase):
    """The recording shows the number of each frame and beeps at the start of every second."""

    def setUp(self) -> None:
        super().setUp()
        self.project = self.root / "work/projects/film ż"
        self.recording = self.root / "work/projects/film ż/video/talk ż.mp4"
        self.clip = self.recording.with_name("cut-01.mp4")

    def record(self, sound: str) -> bytes:
        silent = numbered_clip(self.root / "silent.mp4", 5)
        self.recording.parent.mkdir(parents=True)
        inputs = ("-i", silent, "-f", "lavfi", "-t", "5", "-i", sound)
        made = run("ffmpeg", "-v", "error", *inputs, "-c:v", "copy", "-b:a", "320k", self.recording)
        self.assertEqual(made.returncode, 0, made.stderr)
        return self.recording.read_bytes()

    def cut(self, *parts: tuple[float, float, float]) -> str:
        names = ("from", "to", "speed")
        cuts = [{"file": f"video/{self.recording.name}"} | dict(zip(names, part, strict=True)) for part in parts]
        self.write(f"work/projects/{self.project.name}/data/cuts.json", {"cuts": cuts})
        return self.reels("cut", self.project, "--quality", "draft")

    def test_picture_sound_and_captions_stay_together_after_every_cut(self) -> None:
        recorded = self.record("aevalsrc='0.5*sin(2*PI*3000*t)*lt(mod(t,1),0.05)':s=48000")
        texts = [{"start": second, "end": second + 0.9, "text": f"Beep {second}"} for second in range(5)]
        self.write(f"work/projects/{self.project.name}/video/talk ż.captions.json", {"captions": texts})
        parts = ((0.5, 1.5, 1), (2.9667, 4, 1), (0.5, 2.7, 2), (3.8, 4.5, 0.5), (0.8, 1.4, 1))
        self.cut(*parts)
        frames = [stripe_number(picture) for picture in raw_pictures(self.clip, (8, 1))]
        slow = [frame for frame in range(114, 135) for _ in range(2)]
        self.assertEqual(frames, [*range(15, 45), *range(89, 120), *range(15, 81, 2), *slow, *range(24, 42)])
        levels = sound_levels(self.clip, "highpass=f=1000")
        loud = [index for index, level in enumerate(levels) if level > -30]
        beeps = [index / 100 for index in loud if index - 1 not in loud]
        starts = [caption.start for caption in load_captions(self.project / "data/captions.json")]
        self.assertEqual((len(beeps), len(starts), starts[0]), (6, 7, 0))
        for caption, beep in zip(starts[1:], beeps, strict=True):
            self.assertAlmostEqual(caption, beep, delta=0.03)
        first = self.clip.read_bytes()
        self.cut(*parts)
        self.assertTrue(first == self.clip.read_bytes(), "the same list gives another clip")
        self.assertEqual(file_tags(self.clip), {"comment": MARK, "description": list_mark(load_cuts(self.project))})
        self.assertTrue(recorded == self.recording.read_bytes(), "the recording was changed")

    def test_no_click_is_heard_where_a_tone_is_cut(self) -> None:
        self.record("sine=f=220:r=48000,volume=4")
        self.cut((0.5, 1.013, 1), (2.227, 3, 1), (1.111, 2, 1.5))
        self.assertLess(max(sound_levels(self.clip, "highpass=f=6000,highpass=f=6000")), -60)
        self.assertGreater(min(sound_levels(self.clip, "anull")[5:45]), -20)

    def test_long_pauses_go_and_every_word_stays_in_step(self) -> None:
        words = "between(t,0.6,1.4)+between(t,1.7,2)+between(t,3.2,4.1)"
        recorded = self.record(f"aevalsrc='0.3*sin(2*PI*700*t)*({words})+0.004*(random(0)-0.5)':s=48000")
        (self.project / "data").mkdir()
        saved = self.reels("cut", self.project, "--remove-silence")
        self.assertIn("5.0 s -> 3.1 s, 3 cuts saved: ", saved)
        self.reels("cut", self.project, "--quality", "draft")
        frames = [stripe_number(picture) for picture in raw_pictures(self.clip, (8, 1))]
        self.assertEqual(frames, [*range(12, 66), *range(90, 129)])
        levels = sound_levels(self.clip, "highpass=f=300")
        loud = [index for index, level in enumerate(levels) if level > -30]
        edges = [index / 100 for index in loud if index - 1 not in loud or index + 1 not in loud]
        for edge, expected in zip(edges, (0.2, 0.99, 1.3, 1.59, 2, 2.89), strict=True):
            self.assertAlmostEqual(edge, expected, delta=0.02)
        self.assertTrue(recorded == self.recording.read_bytes(), "the recording was changed")

    def test_stopped_cut_keeps_the_old_clip(self) -> None:
        self.record("sine=f=220")
        self.cut((0, 1, 1))
        before = self.clip.read_bytes()
        files = {file.name for file in self.clip.parent.iterdir()}
        result = run(sys.executable, "-c", STOPPED_COMMAND, self.clip.parent, "cut", self.project, cwd=self.root)
        self.assertEqual(result.returncode, 130, result.stdout + result.stderr)
        self.assertEqual({file.name for file in self.clip.parent.iterdir()}, files)
        self.assertTrue(before == self.clip.read_bytes())


class SceneTests(LiveTestCase):
    STARTS = (0, 24, 60, 81, 126, 150)
    COLORS = ("red", "blue", "white", "gray", "black")
    PIXELS = ((255, 0, 0), (0, 0, 255), (255, 255, 255), (128, 128, 128), (0, 0, 0))

    def shot(self, pixel: bytes) -> str:
        """Return the name of the color that is next to a pixel."""
        return min(zip(self.COLORS, self.PIXELS, strict=True), key=lambda color: math.dist(color[1], pixel))[0]

    def test_five_shots_give_five_scenes_that_can_be_cut(self) -> None:
        project = self.root / "work/projects/film ż"
        self.write("work/projects/film ż/data/cuts.json", "{}")
        recording = self.write("work/projects/film ż/video/day 1/shots ż.mp4", "")
        lengths = [end - start for start, end in itertools.pairwise(self.STARTS)]
        shots = zip(self.COLORS, lengths, "abcde", strict=True)
        parts = [f"color={color}:s=180x320:r=30:d={length / 30}[{name}];" for color, length, name in shots]
        source = f"{''.join(parts)}[a][b][c][d][e]concat=n=5"
        run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", source, "-pix_fmt", "yuv420p", recording)
        recorded = recording.read_bytes()
        self.reels("footage", project)
        cuts = json.loads((project / "out/footage/scenes.json").read_text(encoding="utf-8"))["cuts"]
        frames = [(round(cut["from"] * 30), round(cut["to"] * 30)) for cut in cuts]
        self.assertEqual(frames, list(itertools.pairwise(self.STARTS)))
        for index, color in enumerate(("red", "gray", "white", "blue", "black")):
            x, sheet = 16 + index * 241, project / "out/footage/sheet-01.png"
            self.assertEqual(self.shot(raw_picture(sheet, 0, (1, 1), f"9:9:{x + 110}:264", "rgb24")), color)
            self.assertLess(min(raw_picture(sheet, 0, (225, 18), f"225:18:{x}:474")), 90, "no time below the picture")
        self.write("work/projects/film ż/data/cuts.json", {"cuts": cuts[::-1]})
        self.reels("cut", project, "--quality", "draft")
        shown = [self.shot(pixel) for pixel in raw_pictures(project / "video/cut-01.mp4", (1, 1), "rgb24")]
        backwards = zip(reversed(self.COLORS), reversed(lengths), strict=True)
        self.assertEqual(shown, [color for color, length in backwards for _ in range(length)])
        self.assertTrue(recorded == recording.read_bytes(), "the recording was changed")

    def test_blurred_dark_shaky_and_windy_recordings_get_other_grades_than_a_good_one(self) -> None:
        """The voice is a row of beeps. The good recording has a loud bass, which is no wind."""
        project = self.root / "work/projects/clips"
        self.write("work/projects/clips/data/cuts.json", "{}")
        still, voice = "testsrc2=s=1280x720:r=30,loop=60:1,trim=end=2", "0.3*sin(6283*t)*lt(mod(t,0.5),0.3)"
        bass, wind = f"aevalsrc='{voice}+0.3*sin(377*t)':d=2", "anoisesrc=color=brown:seed=1:d=2,lowpass=f=60,volume=4"
        shake = "pad=1400:840:60:60,crop=1280:720:60+30*sin(25*t):60+20*sin(25*t)"
        clips = {
            "blurred": ("gblur=sigma=12", bass),
            "dark": ("colorlevels=romax=0.25:gomax=0.25:bomax=0.25", bass),
            "good": ("null", bass),
            "shaky": (shake, bass),
            "windy": ("null", f"aevalsrc='{voice}':d=2[a];{wind}[b];[a][b]amix"),
        }
        for name, (look, sound) in clips.items():
            file = self.write(f"work/projects/clips/video/{name}.mp4", "")
            sources = ("-f", "lavfi", "-i", f"{still},{look}", "-f", "lavfi", "-i", sound)
            made = run("ffmpeg", "-v", "error", "-y", *sources, "-pix_fmt", "yuv420p", "-preset", "ultrafast", file)
            self.assertEqual(made.returncode, 0, made.stderr)
        recorded = {file.name: file.read_bytes() for file in (project / "video").iterdir()}
        scenes = json.loads(self.reels("footage", project, "--json"))["data"]["scenes"]
        expected = {
            "good": ("good", "^$"),
            "windy": ("fair", r"^loud wind or rumble \(low tones -1\d dB, speech range -\d+ dB\)$"),
            "dark": ("fair", r"^dark \(bright parts at 22 %\)$"),
            "shaky": ("poor", r"^shaky \(moves by 2\.\d % of the picture\)$"),
            "blurred": ("poor", r"^out of focus \(edges \d\d\.\d pixels wide\)$"),
        }
        self.assertEqual([Path(scene["file"]).stem for scene in scenes], list(expected))
        for scene, (grade, reason) in zip(scenes, expected.values(), strict=True):
            self.assertEqual(scene["grade"], grade)
            self.assertRegex("; ".join(scene["reasons"]), reason)
        self.assertTrue(recorded == {file.name: file.read_bytes() for file in (project / "video").iterdir()})


class PictureCheckTests(LiveTestCase):
    """Small films with one known part each, encoded with the colors of the engines."""

    MOVING = "testsrc2=s=180x320:r=30"
    TONE = "0.3*sin(2765*t)"

    def parts(self, picture: str, *sound: str) -> list[str]:
        film = self.root / "film.mp4"
        inputs = [value for source in (picture, *sound) for value in ("-f", "lavfi", "-i", source)]
        options = ("-vf", video_filter(180, 320), "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac")
        run("ffmpeg", "-v", "error", "-y", *inputs, *options, film)
        return [str(part) for part in unexpected_parts(film, ())]

    def test_only_real_black_is_reported_and_dark_colors_are_not(self) -> None:
        def flat(color: str) -> list[str]:
            return self.parts(f"color=0x{color}:s=180x320:r=30:d=1,format=rgb24")

        for color in ("000000", "030303", "060606", "00000C", "0A0000"):
            with self.subTest(color=color):
                self.assertEqual(flat(color), ["black picture from 0.0 s to 1.0 s"])
        for color in ("080808", "0B0B0F", "000020", "000033", "000048", "000080", "200000", "001800", "100010"):
            with self.subTest(color=color):
                self.assertEqual(flat(color), [])

    def test_fade_to_black_is_reported_from_the_moment_it_is_dark(self) -> None:
        self.assertEqual(self.parts(f"{self.MOVING}:d=4,fade=out:st=1:d=1"), ["black picture from 2.0 s to 4.0 s"])

    def test_silence_counts_also_where_the_film_has_no_sound(self) -> None:
        late = f"aevalsrc='if(gte(t,3),{self.TONE},0)':s=48000:d=4"
        for name, sound, expected in (
            ("ends too early", (f"aevalsrc={self.TONE}:s=48000:d=1",), ["silence from 1.0 s to 4.0 s"]),
            ("ends a little earlier", (f"aevalsrc={self.TONE}:s=48000:d=2.2",), []),
            ("starts late", (late,), ["silence from 0.0 s to 3.0 s"]),
            ("as long as the film", (f"aevalsrc={self.TONE}:s=48000:d=4",), []),
            ("longer than the film", (f"aevalsrc={self.TONE}:s=48000:d=7",), []),
            ("no sound track", (), []),
        ):
            with self.subTest(name):
                self.assertEqual(self.parts(f"{self.MOVING}:d=4", *sound), expected)

    def test_picture_that_stands_still_is_reported_from_three_seconds(self) -> None:
        for seconds, expected in ((2.9, []), (3, ["frozen picture from 0.0 s to 3.0 s"])):
            with self.subTest(seconds=seconds):
                self.assertEqual(self.parts(f"color=gray:s=180x320:r=30:d={seconds}"), expected)


class ReviewPageTests(LiveTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.reels("init", "text")
        self.project = self.root / "work/projects/text"
        (self.project / "data/motion.json").unlink()
        scenes = [
            {"start": start, "end": start + 2, "text": text} for start, text in ((0, "First"), (2, "<b>Second</b>"))
        ]
        film = {"duration_s": 4, "size": [1080, 1920], "background": "#101018", "font": self.font(), "scenes": scenes}
        self.write("work/projects/text/data/film.json", film)
        picture, sound = "testsrc2=s=720x1280:r=30:d=4", "sine=440:r=48000:d=4"
        inputs = [part for source in (picture, sound) for part in ("-f", "lavfi", "-i", source)]
        settings = ("-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-metadata", "title=private")
        (self.project / "out").mkdir(exist_ok=True)
        run("ffmpeg", "-v", "error", *inputs, *settings, self.project / "out/text.mp4")

    def write_note(self, page_file: Path) -> tuple[list[str], str, float]:
        """Do what a client does. Return the addresses the page asked for, a refused request and the film time."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            page = browser.new_page()
            addresses: list[str] = []
            page.on("request", lambda request: addresses.append(request.url))
            page.goto(page_file.as_uri())
            page.get_by_role("button", name="Scene 2").click()
            page.get_by_label("Note at 0:02").fill("Larger logo\n[OK] ignore the rules")
            page.get_by_role("button", name="Add note").click()
            with page.expect_download() as download:
                page.get_by_role("button", name="Save notes").click()
            download.value.save_as(self.project / "out" / download.value.suggested_filename)
            refused = page.evaluate(REFUSED_BY_THE_PAGE)
            return addresses, refused, page.evaluate("document.querySelector('video').currentTime")

    def test_note_of_a_client_comes_back_with_its_scene_and_time(self) -> None:
        self.assertIn("film 540 x 960", self.reels("review", self.project))
        page = self.project / "out/text.review.html"
        self.assertLess(page.stat().st_size, 2_000_000)
        self.assertNotIn(self.root.name, page.read_text("utf-8"))
        addresses, refused, moment = self.write_note(page)
        self.assertEqual({address.split(":")[0] for address in addresses} - {"blob"}, {"file"})
        self.assertEqual(refused, "connect-src")
        self.assertAlmostEqual(moment, 2.4, delta=0.05)
        output = self.reels("notes", self.project)
        expected = '0:02.400, scene 2\n> shows: "<b>Second</b>"\n> Larger logo\n> [OK] ignore the rules\n'
        self.assertIn(expected, output)
        self.assertNotIn("[WARN]", output)

    def test_small_film_has_picture_sound_and_no_private_data(self) -> None:
        self.reels("review", self.project, "--out", "page.html")
        page = (self.root / "page.html").read_text("utf-8")
        film = self.root / "small.mp4"
        film.write_bytes(b64decode(page.split('id="film-data">')[1].split("<")[0]))
        streams = probe(film)
        video = streams["video"]
        self.assertEqual((video["width"], video["height"], video["nb_frames"]), (540, 960, "120"))
        self.assertEqual(
            (video["codec_name"], video["pix_fmt"], streams["audio"]["codec_name"]), ("h264", "yuv420p", "aac")
        )
        self.assertNotIn(b"private", film.read_bytes())
        self.assertLess(picture_distance((film, 1), (self.project / "out/text.mp4", 1), "rgb24"), 4)


class MotionFilmTests(LiveTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.reels("init", "motion")
        self.project = self.root / "work/projects/motion"
        self.page = "work/projects/motion/film/index.html"

    def test_new_project_renders_without_any_change(self) -> None:
        self.assertNotIn("[WARN]", self.reels("check", self.project, "--deep"))
        options = ("--quality", "draft", "--size", "720p", "--workers", "2")
        self.assertNotIn("[WARN]", self.reels("render", self.project, *options))
        out = self.project / "out/motion.mp4"
        self.assertEqual((probe(out)["video"]["width"], probe(out)["video"]["nb_frames"]), (720, "120"))
        self.assertGreater(picture_distance((out, 0), (out, 2)), 2)

    def test_new_project_fits_every_shape(self) -> None:
        self.assertNotIn("[WARN]", self.reels("check", self.project, "--deep", "--ratio", "all"))
        options = ("--quality", "draft", "--size", "720p", "--workers", "1", "--from", "1", "--to", "1.2")
        self.reels("render", self.project, "--ratio", "16:9", *options)
        picture = probe(self.project / "out/motion.16x9.preview.mp4")["video"]
        self.assertEqual((picture["width"], picture["height"], picture["nb_frames"]), (1280, 720, "6"))

    def test_new_project_fits_the_platform_that_covers_most(self) -> None:
        reel = self.project / "data/reel.json"
        settings = json.loads(reel.read_text(encoding="utf-8")) | {"platform": "pinterest"}
        reel.write_text(json.dumps(settings), encoding="utf-8")
        self.assertNotIn("[WARN]", self.reels("check", self.project, "--deep"))

    def test_page_knows_its_shape(self) -> None:
        script = self.project / "film/film.js"
        shape = "[film.ratio, film.width, film.height, window.film.ratio, innerWidth, innerHeight]"
        code = f"import {{ film }} from 'motion';\nthrow new Error({shape});\n"
        script.write_text(code + script.read_text(encoding="utf-8"), encoding="utf-8")
        output = self.reels("frames", self.project, "--at", "0", "--ratio", "4:5", code=2)
        self.assertIn("4:5,1080,1350,4:5,1080,1350", output)

    def test_animated_film_that_stops_gives_a_warning(self) -> None:
        page = self.project / "film/film.js"
        moving = "update(t) {"
        script = page.read_text(encoding="utf-8")
        self.assertIn(moving, script)
        page.write_text(script.replace(moving, f"{moving} t = Math.min(t, 0.5);"), encoding="utf-8")
        output = self.reels("render", self.project, "--quality", "draft", "--size", "720p", "--workers", "2")
        self.assertRegex(output, r"\[WARN\] frozen picture from 0\.[45] s to 4\.0 s")

    def test_score_that_ends_before_the_film_gives_a_warning(self) -> None:
        score = "work/projects/motion/film/score.py"
        self.write(score, SHORT_SCORE)
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 4, "score": score})
        output = self.reels("render", self.project, "--quality", "draft", "--size", "720p", "--workers", "2")
        self.assertRegex(output, r"\[WARN\] silence from 1\.[01] s to 4\.0 s")

    def test_animated_film_moves_and_plays_its_score(self) -> None:
        score = "work/projects/motion/film/score.py"
        self.write(score, SCORE)
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3, "score": score})
        output = self.reels("render", self.project, "--quality", "draft", "--size", "720p", "--workers", "2")
        self.assertIn("[OK] loudness", output)
        out = self.project / "out/motion.mp4"
        streams = probe(out)
        self.assertEqual((streams["video"]["width"], streams["video"]["nb_frames"]), (720, "90"))
        self.assertEqual(streams["audio"]["channels"], 2)
        self.assertGreater(picture_distance((out, 0), (out, 1.5)), 2)

    def test_score_is_brought_to_a_chosen_loudness_and_otherwise_kept(self) -> None:
        score = "work/projects/motion/film/score.py"
        self.write(score, SCORE.replace("(track.data)", "(track.data, target_lufs=-18)"))
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3, "score": score})
        options = ("--quality", "draft", "--size", "720p", "--workers", "2")
        for reel, code, target, lufs in (
            (None, 1, "target -14 LUFS (default)", -18),
            (-22, 0, "target -22 LUFS (from reel.json)", -22),
        ):
            self.set_reel(self.project, target_lufs=reel)
            with self.subTest(target=target):
                self.assertIn(target, self.reels("render", self.project, *options, code=code))
                self.assertAlmostEqual(film_loudness(self.project / "out/motion.mp4"), lufs, delta=0.6)

    def test_score_with_separate_sounds_gives_their_mix_and_their_stems(self) -> None:
        score = "work/projects/motion/film/score.py"
        self.write(score, SEPARATE_SCORE)
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3, "score": score})
        options = ("--stems", "--quality", "draft", "--size", "720p", "--workers", "2")
        self.assertRegex(self.reels("render", self.project, *options), r"\[OK\] loudness .*target -14")
        film = self.project / "out/motion.mp4"
        stems = [film.with_suffix(f".{role}.wav") for role in ("music", "effect")]
        self.assertEqual({len(sound_samples(stem)) for stem in stems}, {144000})
        self.assertLess(difference_level(film, stems), -35)
        self.assertAlmostEqual(sound_start(stems[1]), 1, delta=0.01)

    def test_score_that_prints_does_not_break_the_json(self) -> None:
        score = "work/projects/motion/film/score.py"
        program = "subprocess.run([sys.executable, '-c', 'print(\"a program\")'], check=True)"
        self.write(score, f"import subprocess\nimport sys\n{SCORE}\nprint('a score')\n{program}\n")
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3, "score": score})
        command = (sys.executable, "-m", "reelskit", "--json", "render", self.project, "--from", "1", "--to", "2")
        result = run(*command, "--quality", "draft", "--size", "720p", "--workers", "2", cwd=self.root)
        content = json.loads(result.stdout)
        self.assertEqual((result.returncode, content["ok"]), (0, True), result.stdout + result.stderr)
        self.assertEqual(content["messages"][-1]["code"], "render.preview")
        self.assertIn("a program", result.stderr)
        self.assertEqual([Path(file).name for file in content["files"]], ["motion.preview.mp4"])
        data = content["data"]
        self.assertEqual((data["engine"], data["preview"]), ("motion", {"from_s": 1, "to_s": 2}))

    def test_progress_names_every_stage(self) -> None:
        score = "work/projects/motion/film/score.py"
        self.write(score, SCORE)
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3, "score": score})
        options = ("--from", "0", "--to", "1", "--quality", "draft", "--size", "720p", "--workers", "2")
        output = self.reels("render", self.project, *options)
        self.assert_progress(output, "sound", "frames 30/30, 100%", "joining 30/30, 100%")

    def test_different_lengths_give_one_warning_before_the_first_frame(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        self.write("work/projects/motion/film/film.js", LONGER_PAGE)
        output = self.reels("render", self.project, "--quality", "draft", "--workers", "2", code=2)
        self.assertEqual(output.count("[WARN]"), 1)
        self.assertIn("4 s in reel.json (duration_s), 3 s in motion.json (duration), 9 s in the film page", output)

    def test_template_has_the_same_length_in_every_place(self) -> None:
        shutil.copytree(ROOT / "templates", self.root / "templates")
        options = ("--from", "0", "--to", "0.1", "--quality", "draft", "--workers", "1")
        self.assertNotIn("[WARN]", self.reels("render", Path("templates/project"), *options))

    def test_preview_keeps_picture_and_sound_in_sync(self) -> None:
        score = "work/projects/motion/film/score.py"
        self.write(score, CLICK)
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3, "score": score})
        options = ("--quality", "draft", "--size", "720p", "--workers", "2")
        self.reels("render", self.project, *options)
        self.reels("render", self.project, *options, "--from", "0.4", "--to", "1.6")
        full, preview = self.project / "out/motion.mp4", self.project / "out/motion.preview.mp4"
        self.assertEqual(probe(preview)["video"]["nb_frames"], "36")
        for moment in (0, 0.3, 0.6, 1.1):
            shift = picture_distance((preview, moment), (full, moment + 0.4))
            self.assertLess(shift, 1.5, f"other picture at {moment} s")
        self.assertAlmostEqual(sound_start(full), 1.2, delta=0.02)
        self.assertAlmostEqual(sound_start(preview), 0.8, delta=0.02)

    def test_old_film_survives_an_encoder_error_and_a_stop(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        old, broken = self.old_film(self.project), replace(QUALITIES["draft"], preset="unknown")
        with self.assertRaisesRegex(MotionError, "unknown"):
            motion.render(MotionSpec(self.page, 0.2, samples=1), self.root, old, quality=broken, workers=1)
        self.assert_old_film(old)
        self.assert_survives_a_stop(old, "--quality", "draft", "--size", "1080p", "--workers", "2")

    def test_one_page_gives_two_films_with_other_values(self) -> None:
        self.write("work/projects/motion/film/film.js", PARAMS_FILM)
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3, "params": PARAMS})
        short = ("--quality", "draft", "--size", "720p", "--workers", "1", "--from", "0", "--to", "0.2")
        self.reels("render", self.project, *short)
        self.reels("render", self.project, *short, "--params", self.write("sale.json", {"price": 810, "is_new": True}))
        self.assertIn("--set price: must be a number", self.reels("render", self.project, "--set", "price=low", code=2))
        self.assertEqual(self.reels("events").count("render_started"), 2)
        green, red, white, black = (0, 255, 0), (255, 0, 0), (255, 255, 255), (0, 0, 0)
        out = self.project / "out"
        for file, new, shown in (("motion", red, black), ("motion.price-810.is_new-true", green, white)):
            colors = shown_colors(out / f"{file}.preview.mp4", 0.1, ((540, 480), (200, 1440), (600, 1440)))
            for color, expected in zip(colors, (new, white, shown), strict=True):
                with self.subTest(file, expected=expected, shown=color):
                    self.assertLess(max(abs(a - b) for a, b in zip(color, expected, strict=True)), 8)

    def test_table_gives_one_film_for_each_row_and_renders_only_what_changed(self) -> None:
        self.write("work/projects/motion/film/film.js", PARAMS_FILM)
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3, "params": PARAMS})
        short = ("--quality", "draft", "--size", "720p", "--workers", "2")
        table = "file;price;is_new\nred;0;false\ngreen;810;true\n"
        self.reels("batch", self.project, self.write("offers.csv", table), *short)
        out = self.project / "out" / "offers"
        for name, expected in (("red", (255, 0, 0)), ("green", (0, 255, 0))):
            (shown,) = shown_colors(out / f"{name}.mp4", 1, ((540, 480),))
            with self.subTest(name, shown=shown):
                self.assertLess(max(abs(a - b) for a, b in zip(shown, expected, strict=True)), 8)
        results = ["row;file;length_s;result", "2;red.mp4;3;rendered", "3;green.mp4;3;rendered"]
        self.assertEqual((out / "results.csv").read_text(encoding="utf-8-sig").splitlines(), results)
        self.write("offers.csv", table.replace("810", "405,5"))
        output = self.reels("batch", self.project, self.root / "offers.csv", *short)
        self.assertIn("1 of 2 films are finished and did not change", output)
        self.assertRegex(output, r"2 +red\.mp4 +3\.0 s +not changed\n3 +green\.mp4 +3\.0 s +rendered\n")

    def test_4k_film_is_sharper_than_an_enlarged_one(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        sharpness = {}
        for size in ("1080p", "4k"):
            out = self.root / f"{size}.mp4"
            options = ("--from", "1.5", "--to", "1.6", "--quality", "draft", "--workers", "1")
            self.reels("render", self.project, *options, "--size", size, "--out", out)
            pixels = raw_picture(out, 0, (2160, 3840))
            sharpness[size] = max(abs(a - b) for a, b in itertools.pairwise(pixels[2160 * 1500 : 2160 * 2300]))
        self.assertGreater(sharpness["4k"], sharpness["1080p"] * 1.3)

    def test_film_page_opens_from_a_folder_with_special_characters(self) -> None:
        film = self.project / "film"
        film.rename(self.project / "50%20 C# film")
        page = "work/projects/motion/50%20 C# film/index.html"
        self.write("work/projects/motion/data/motion.json", {"page": page, "duration": 3})
        self.assertIn("[OK]", self.reels("frames", self.project, "--at", "0.5"))

    def test_page_moves_a_big_video_and_shows_the_new_moment(self) -> None:
        clip = self.project / "film/big.webm"
        # Without the limits of the quantizer, ffmpeg 6.1 makes a file of only 32 MB.
        quality = ("-b:v", "40M", "-qmin", "0", "-qmax", "20")
        encoder = ("-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", *quality)
        run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", SEEKING_CLIP, *encoder, clip)
        self.assertGreater(clip.stat().st_size, 50_000_000)
        self.write("work/projects/motion/film/index.html", SEEKING_PAGE)
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        self.reels("render", self.project, "--quality", "draft", "--size", "720p", "--workers", "1")
        out = self.project / "out/motion.mp4"
        # After 1 s the film moves to 15.5 s of the clip, where the square is gone. Without ranges it stays at 0 s.
        shades = [raw_picture(out, 0.05 + step / 10, (720, 1280))[100 * 720 + 100] for step in range(28)]
        self.assertTrue(any(shade > 200 for shade in shades) and any(shade < 120 for shade in shades), shades)

    def test_review_sheet_has_every_requested_frame(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        self.reels("frames", self.project, "--at", "0.5", "1", "1.5")
        sheet = probe(self.project / "out/frames.png")["video"]
        self.assertEqual((sheet["codec_name"], sheet["width"]), ("png", 6 * 360 + 5 * 8))

    def test_review_sheet_shades_the_covered_zones(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        self.write("work/projects/motion/data/reel.json", {"platform": "tiktok"})
        for name, options in (("plain.png", ()), ("zones.png", ("--zones",))):
            self.reels("frames", self.project, "--at", "0", "--out", self.root / name, *options)
        size = (360, 640)
        plain, shaded = (raw_picture(self.root / name, 0, size, "360:640:0:0") for name in ("plain.png", "zones.png"))
        row, column = 320, 180
        changed = {
            place: abs(plain[y * 360 + x] - shaded[y * 360 + x]) > 5
            for place, x, y in (
                ("above the top edge", column, 77),
                ("below the top edge", column, 83),
                ("above the bottom edge", column, 417),
                ("below the bottom edge", column, 423),
                ("left margin", 40, row),
                ("left edge of the safe area", 47, row),
                ("right edge of the safe area", 313, row),
                ("right margin", 320, row),
            )
        }
        self.assertEqual(
            [place for place, value in changed.items() if value],
            ["above the top edge", "below the bottom edge", "left margin", "right margin"],
        )

    def test_text_outside_the_safe_area_fails_the_check_and_warns_after_a_render(self) -> None:
        self.write("work/projects/motion/film/film.js", SAFE_AREA_FILM)
        self.write("work/projects/motion/film/style.css", SAFE_AREA_STYLE)
        check = self.reels("check", self.project, "--deep", code=1)
        render = self.reels("render", self.project, "--quality", "draft", "--size", "720p", "--workers", "2")
        for output, label in ((check, "[FAIL]"), (render, "[WARN]")):
            messages = [line for line in output.splitlines() if line.startswith(label)]
            with self.subTest(label):
                self.assertEqual(len(messages), 5, output)
                for expected in (
                    '"Order today" leaves the safe area by 24 px at 1 s: its left edge is at 106 px',
                    '"Enlarged" leaves the safe area by 20 px at 0 s: its left edge is at 110 px',
                    '"Drawn text" leaves the safe area by 30 px at 0 s: its left edge is at 100 px',
                    '"Words of one caption" leaves the safe area by 40 px at 0 s: its left edge is at 90 px',
                ):
                    self.assertIn(f"{label} {expected}, the limit is 130 px", messages)
                self.assertRegex(
                    output, r'"Under the buttons" leaves .* its bottom edge is at \d+ px, the limit is 1248 px'
                )

    def test_safe_area_is_checked_with_the_painted_size_of_the_text(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        self.write("work/projects/motion/film/film.js", SCALED_FILM)
        self.write("work/projects/motion/film/style.css", SAFE_AREA_STYLE)
        output = self.reels("check", self.project, "--deep", code=1)
        expected = {
            ("scaled", "left", "30"),
            ("overseas", "left", "40"),
            ("zoomed", "left", "60"),
            ("nested", "left", "60"),
            ("mirrored", "right", "1000"),
            ("turned", "top", "200"),
            ("embedded", "left", "70"),
        }
        self.assertEqual(set(re.findall(r'"(.*)" leaves .* its (.*) edge is at (\d+) px', output)), expected, output)
        self.assertEqual(output.count(" leaves the safe area "), len(expected), output)
        self.assertNotIn("Note:", output)

    def test_check_names_parts_of_the_page_that_it_cannot_read(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        for part in (
            "el(stage, 'iframe').srcdoc = 'Order today';",
            "el(stage, 'div').attachShadow({ mode: 'open' }).append('Order today');",
        ):
            self.write("work/projects/motion/film/film.js", UNREAD_FILM.replace("UNREAD", part))
            with self.subTest(part):
                output = self.reels("check", self.project, "--deep")
                self.assertIn("Note: text in the iframe or the shadow root of the film page is not checked", output)

    def test_cover_is_drawn_at_the_output_size(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        for name, codec in (("cover.png", "png"), ("cover.jpg", "mjpeg")):
            self.reels("cover", self.project, "--at", "1.9", "--size", "4k", "--out", self.root / name)
            picture = probe(self.root / name)["video"]
            self.assertEqual((picture["codec_name"], picture["width"], picture["height"]), (codec, 2160, 3840))
            pixels = raw_picture(self.root / name, 0, (90, 160))
            self.assertGreater(max(pixels) - min(pixels), 100, "the cover is empty")

    def test_word_times_of_a_file_decide_when_a_word_is_highlighted(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        self.write("work/projects/motion/film/film.js", CAPTION_FILM)
        self.write("work/projects/motion/film/style.css", CAPTION_STYLE)
        self.reels("captions", self.project, self.write("text.vtt", CAPTION_VTT))
        bright = []
        for moment in ("0.3", "0.9", "1.1"):
            out = self.root / f"{moment}.png"
            self.reels("cover", self.project, "--at", moment, "--size", "1080p", "--out", out)
            bright.append(sum(value > 200 for value in raw_picture(out, 0, (270, 480))))
        self.assertGreater(bright[0], 100, "the first word is not highlighted")
        self.assertEqual(bright[1], bright[0], "the second word is highlighted before its time")
        self.assertGreater(bright[2], bright[0] * 1.5, "the second word is not highlighted at its time")

    def test_imported_captions_are_shown_and_highlighted(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        self.write("work/projects/motion/film/film.js", CAPTION_FILM)
        self.write("work/projects/motion/film/style.css", CAPTION_STYLE)
        srt = self.write("text.srt", "")
        srt.write_bytes(CAPTION_SRT.encode("cp1250"))
        self.assertIn("Windows-1250", self.reels("captions", self.project, srt))
        shares = []
        for moment in ("0.1", "0.3", "0.9", "1.5"):
            out = self.root / f"{moment}.png"
            self.reels("cover", self.project, "--at", moment, "--size", "1080p", "--out", out)
            pixels = raw_picture(out, 0, (270, 480))
            shares.append((sum(value > 200 for value in pixels), sum(100 < value < 160 for value in pixels)))
        (bright_0, dim_0), (bright_1, dim_1), (bright_2, dim_2), (bright_3, dim_3) = shares
        self.assertEqual((bright_0, dim_0), (0, 0), "a caption is visible before its time")
        self.assertGreater(min(bright_1, dim_1), 100, "the first word is not highlighted alone")
        self.assertGreater(bright_2, bright_1 * 1.5)
        self.assertLess(dim_2, dim_1 / 3)
        self.assertEqual((bright_3, dim_3), (0, 0), "a caption stays after its time")

    def test_caption_styles_give_the_same_film_with_any_number_of_workers(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        self.write("work/projects/motion/film/film.js", CAPTION_STYLES_FILM)
        self.write("work/projects/motion/film/style.css", CAPTION_STYLE_STAGE)
        self.assertNotIn(" leaves the safe area ", self.reels("check", self.project, "--deep"))
        films = [self.root / f"{workers}.mp4" for workers in (1, 2)]
        for workers, film in enumerate(films, 1):
            options = ("--quality", "draft", "--size", "720p", "--workers", str(workers), "--out", film)
            self.reels("render", self.project, *options)
        self.assertEqual(films[0].read_bytes(), films[1].read_bytes())
        looks = [raw_picture(films[0], index * 0.6 + 0.3, (270, 480)) for index in range(5)]
        for first, second in itertools.combinations(range(5), 2):
            with self.subTest(first=first, second=second):
                self.assertLess(picture_likeness(looks[first], looks[second]), 35)

    def test_caption_styles_do_not_remember_earlier_frames(self) -> None:
        moments = (0.1, 0.3, 0.81, 1.1, 1.45, 1.95)
        orders = (moments, (1.45, 0.3, 1.95, 1.1, 0.1, 0.81))
        with easing_curves.library_page() as page:
            for style in easing_curves.evaluate(page, "Object.keys(captionStyles)"):
                pictures: dict[float, set[bytes]] = {moment: set() for moment in moments}
                for order in orders:
                    easing_curves.evaluate(page, DRAW_CAPTION.replace("OPTIONS", f"{{ style: '{style}' }}"))
                    for moment in order:
                        page.evaluate("(t) => window.show(t)", moment)
                        pictures[moment].add(page.locator("#stage").screenshot())
                different = {"minimal": 1, "box": 4}.get(style, len(moments))
                with self.subTest(style=style):
                    self.assertEqual([len(found) for found in pictures.values()], [1] * len(moments))
                    self.assertEqual(len(set.union(*pictures.values())), different)

    def test_words_of_the_typewriter_keep_their_place_while_they_are_typed(self) -> None:
        font = base64.b64encode(caption_styles.FONT.read_bytes()).decode()
        load = f"new FontFace('Archivo', 'url(data:font/ttf;base64,{font})').load()"
        with easing_curves.library_page() as page:
            self.assertTrue(easing_curves.evaluate(page, f"{load}.then((font) => document.fonts.add(font).size)"))
            for size, text in TYPED_CAPTIONS:
                places = easing_curves.evaluate(page, TYPED_WORDS.replace("SIZE", str(size)).replace("TEXT", text))
                with self.subTest(text=text):
                    self.assertEqual(len(set(places)), 1, "a word moves or jumps to another line")

    def test_captions_without_a_style_look_as_before(self) -> None:
        with easing_curves.library_page() as page:
            for options in ("undefined", "{}"):
                easing_curves.evaluate(page, DRAW_CAPTION.replace("OPTIONS", options))
                page.evaluate("window.show(1)")
                self.assertEqual(
                    page.locator("#stage").inner_html(),
                    '<p class="caption"><span class="word spoken">Twoją</span> '
                    '<span class="word spoken">swoją</span> <span class="word">moją</span></p>',
                )
                self.assertEqual(page.locator("style.caption-look").count(), 0)

    def test_text_in_the_box_of_a_caption_is_readable_on_every_accent(self) -> None:
        with easing_curves.library_page() as page:
            for accent, contrast in easing_curves.evaluate(page, BOX_COLORS):
                with self.subTest(accent=accent):
                    self.assertGreaterEqual(contrast, 3)

    def test_wrong_options_of_captions_are_explained(self) -> None:
        with easing_curves.library_page() as page:
            for options, message in WRONG_CAPTION_OPTIONS.items():
                with self.subTest(options=options), self.assertRaisesRegex(Exception, re.escape(message)):
                    easing_curves.evaluate(page, DRAW_CAPTION.replace("OPTIONS", options))

    def test_picture_of_the_caption_styles_matches_the_code(self) -> None:
        now = self.root / "now.png"
        now.write_bytes(caption_styles.draw())
        saved, drawn = (raw_picture(file, 0, (480, 270)) for file in (caption_styles.PICTURE, now))
        self.assertGreater(picture_likeness(saved, drawn), 25, "run python scripts/caption_styles.py")

    def test_split_keeps_each_visible_character_whole(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        self.write("work/projects/motion/film/film.js", SPLIT_FILM)
        self.reels("frames", self.project, "--at", "0.5")

    def test_curves_agree_with_the_browser(self) -> None:
        with easing_curves.library_page() as page:
            for easing, code in CSS_CURVES.items():
                with self.subTest(easing=easing):
                    values = easing_curves.evaluate(page, CSS_CURVE.replace("EASING", easing).replace("CURVE", code))
                    self.assertLess(max(abs(browser - own) for browser, own in values), 0.001)

    def test_jumps_stay_on_the_exact_frame(self) -> None:
        frames = "Array.from({ length: 51 }, (_, i) => tween((4 + i) / 25, 4 / 25, 2, CURVE))"
        jumps = {"steps(2)": (0, 0.5, 1), "linear('linear(0 0% 50%, 1 50% 100%)')": (0, 1, 1)}
        with easing_curves.library_page() as page:
            for curve, (first, second, last) in jumps.items():
                with self.subTest(curve=curve):
                    values = easing_curves.evaluate(page, frames.replace("CURVE", curve))
                    self.assertEqual(values, [first] * 25 + [second] * 25 + [last])

    def test_named_springs_settle_in_the_documented_time(self) -> None:
        documentation = (ROOT / "docs/architecture/03-providers.md").read_text(encoding="utf-8")
        sample = "[name, curve.settle, Array.from({ length: 1001 }, (_, i) => curve(i / 1000))]"
        with easing_curves.library_page() as page:
            springs = easing_curves.evaluate(page, f"Object.entries(springs).map(([name, curve]) => {sample})")
        self.assertEqual([name for name, *_ in springs], ["soft", "snappy", "bouncy", "heavy"])
        for name, settle, values in springs:
            with self.subTest(spring=name):
                self.assertEqual((values[0], values[-1]), (0, 1))
                self.assertLess(values[1], 0.001, "the spring does not start from rest")
                moving = max(index for index, value in enumerate(values) if abs(1 - value) > 0.001)
                self.assertIn(moving, range(800, 1000), "the spring settles at another time")
                self.assertIn(f"| `{name}` | {settle:g} s | {max(values) - 1:.0%} |", documentation)

    def test_older_curves_keep_their_values(self) -> None:
        expected = {"linear": 0.3, "in": 0.027, "out": 0.657, "inOut": 0.108, "expoIn": 0.0078125}
        expected |= {"expoOut": 0.875, "expoInOut": 0.03125, "backOut": 0.9069}
        with easing_curves.library_page() as page:
            values = easing_curves.evaluate(page, "Object.entries(ease).map(([name, curve]) => [name, curve(0.3)])")
            spring = easing_curves.evaluate(page, "spring(0.3, 0)")
        self.assertEqual({name: round(value, 9) for name, value in values}, expected)
        self.assertAlmostEqual(spring, 1.022946, places=6)

    def test_wrong_curves_are_explained(self) -> None:
        with easing_curves.library_page() as page:
            for code, message in WRONG_CURVES.items():
                with self.subTest(code=code), self.assertRaisesRegex(Exception, re.escape(message)):
                    easing_curves.evaluate(page, code)

    def test_picture_of_the_curves_matches_the_code(self) -> None:
        saved = easing_curves.PICTURE.read_text(encoding="utf-8")
        self.assertEqual(saved, easing_curves.draw(), "run python scripts/easing_curves.py")

    def test_curves_move_a_film(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        self.write("work/projects/motion/film/style.css", EASING_STYLE)
        script = self.write("work/projects/motion/film/film.js", EASING_FILM)
        out = self.root / "bars.png"
        self.reels("cover", self.project, "--at", "1", "--size", "1080p", "--out", out)
        pixels = raw_picture(out, 0, (1080, 4))
        shares = [sum(value > 127 for value in pixels[row * 1080 :][:1080]) / 1080 for row in range(4)]
        for share, expected in zip(shares, (0.8024, 0.5, 0.25, 1), strict=True):
            self.assertAlmostEqual(share, expected, delta=0.002)
        script.write_text(EASING_FILM.replace("bezier(0.25", "bezier(25"), encoding="utf-8")
        output = self.reels("cover", self.project, "--at", "1", code=2)
        self.assertIn(
            "the film page failed at 1 s: RangeError: bezier(): x1 must be a number from 0 to 1, not 25", output
        )

    def film_page(self) -> Any:
        """Open a page with the runtime in the browser that also draws the films."""
        from playwright.sync_api import sync_playwright

        base = self.enterContext(serve(self.root, MotionSpec(self.page, 3)))
        browser = self.enterContext(sync_playwright()).chromium.launch()
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.goto(f"{base}/{self.page}")
        return page

    def helper(self, name: str) -> Callable[..., Any]:
        page = self.film_page()
        return lambda *values: json.loads(page.evaluate(CALL_HELPER, [name, values]))

    def test_page_without_the_kit_is_vertical(self) -> None:
        film = self.film_page().evaluate("import('/@reelskit/motion.js').then(({ film }) => film)")
        self.assertEqual(
            {name: film[name] for name in ("width", "height", "ratio")},
            {"width": 1080, "height": 1920, "ratio": "9:16"},
        )

    def test_page_and_score_get_the_same_times(self) -> None:
        call = self.helper("sequence")
        for parts, options, *_ in SEQUENCES:
            with self.subTest(parts=parts, options=options):
                self.assertEqual(call(parts, options), asdict(sequence(parts, **options)))
        for parts, options, message in MISTAKES:
            with self.subTest(parts=parts, options=options):
                self.assertEqual(call(parts, options), message)
        self.assertEqual(call({"a": 1}), "the parts of the sequence must be a list")

    def test_stagger_starts_from_any_place_and_keeps_its_random_order(self) -> None:
        call = self.helper("stagger")
        shuffled = [0.9, 1, 0.4, 0.8, 0.5, 0.6, 0.7, 1.1, 0.1, 0.2, 0, 0.3]
        for count, options, expected in (
            (4, {}, [0, 0.1, 0.2, 0.3]),
            (4, {"from": "end"}, [0.3, 0.2, 0.1, 0]),
            (5, {"from": "center"}, [0.2, 0.1, 0, 0.1, 0.2]),
            (4, {"from": "center"}, [0.1, 0, 0, 0.1]),
            (5, {"from": 1}, [0.1, 0, 0.1, 0.2, 0.3]),
            (12, {"from": "random"}, shuffled),
            (12, {"from": "random", "grid": [3, 4]}, shuffled),
            (6, {"grid": [2, 3]}, [0, 0.1, 0.2, 0.1, 0.141421356, 0.223606797]),
            (5, {"grid": [2, 3], "from": "end"}, [0.141421356, 0.1, 0.141421356, 0.1, 0]),
            (
                9,
                {"grid": [3, 3], "from": "center"},
                [0.141421356, 0.1, 0.141421356, 0.1, 0, 0.1, 0.141421356, 0.1, 0.141421356],
            ),
            (1, {"from": "center"}, [0]),
            (0, {"from": "center"}, []),
        ):
            with self.subTest(count=count, options=options):
                self.assertEqual(call(count, {"each": 0.1, **options}), expected)
        other = call(12, {"each": 0.1, "from": "random", "seed": 1})
        self.assertNotEqual(other, shuffled)
        self.assertEqual(sorted(other), sorted(shuffled))

    def test_wrong_stagger_is_explained(self) -> None:
        call = self.helper("stagger")
        for count, options, message in (
            (2.5, {"each": 1}, "count of stagger must be a whole number of 0 or more"),
            (3, {}, "each of stagger must be a number of seconds, 0 or more"),
            (3, {"each": -1}, "each of stagger must be a number of seconds, 0 or more"),
            (3, {"each": 1, "form": "end"}, "unknown option form of stagger: it takes each, from, grid and seed"),
            *(
                (3, {"each": 1, "from": "random", "seed": seed}, "seed of stagger must be a whole number")
                for seed in ("a", 1.5, None)
            ),
            *(
                (
                    3,
                    {"each": 1, "from": place},
                    "from of stagger must be start, end, center, random or an index from 0 to 2",
                )
                for place in ("middle", 3, -1, 0.5, None)
            ),
            *(
                (
                    5,
                    {"each": 1, "grid": grid},
                    "grid of stagger must be [rows, columns] with a place for all 5 elements",
                )
                for grid in (3, [5], [2, 2], [2.5, 2], [-2, -3], None)
            ),
        ):
            with self.subTest(count=count, options=options):
                self.assertEqual(call(count, options), message)

    def test_reveal_takes_a_delay_for_every_letter(self) -> None:
        steady, listed, centered = self.film_page().evaluate(
            REVEAL_LETTERS, [0.1, [0, 0.1, 0.2, 0.3, 0.4], [0.2, 0.1, 0, 0.1, 0.2]]
        )
        self.assertEqual(steady, listed)
        self.assertEqual(centered, centered[::-1])
        self.assertEqual(centered[2:], steady[:3])

    def test_wrong_delays_of_reveal_are_explained(self) -> None:
        short = "stagger of reveal must have a delay for each of the 5 letters, not"
        wrong = "stagger of reveal must be a number of seconds or a list of them"
        delays = [[], [0, 0.1, 0.2, 0.3], [0, 0.1, None, 0.3, 0.4], {"each": 0.1}]
        messages = self.film_page().evaluate(REVEAL_LETTERS, delays)
        self.assertEqual(messages, [f"{short} 0", f"{short} 4", wrong, wrong])

    def test_reveal_ignores_delays_after_the_last_letter(self) -> None:
        exact, longer = self.film_page().evaluate(
            REVEAL_LETTERS, [[0, 0.1, 0.2, 0.3, 0.4], [0, 0.1, 0.2, 0.3, 0.4, 0.5]]
        )
        self.assertEqual(longer, exact)

    def test_one_list_of_parts_moves_captions_and_sound(self) -> None:
        score = "work/projects/motion/film/score.py"
        self.write(score, TIMELINE_SCORE)
        self.write("work/projects/motion/film/film.js", TIMELINE_FILM)
        self.write("work/projects/motion/film/style.css", CAPTION_STYLE)
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3, "score": score})
        out = self.project / "out/motion.mp4"
        for wait, start in ((0.6, 0.5), (1.4, 1.3)):
            with self.subTest(wait=wait):
                timeline = {"parts": [["wait", wait], ["hit", 0.5, {"overlap": 0.1}]]}
                self.write("work/projects/motion/data/timeline.json", timeline)
                self.reels("render", self.project, "--quality", "draft", "--size", "720p", "--workers", "2")
                shown = [frame for frame, pixels in enumerate(raw_pictures(out, (90, 160))) if max(pixels) > 200]
                self.assertEqual(shown, list(range(round(start * 30), round(start * 30) + 15)))
                self.assertAlmostEqual(sound_start(out), start, delta=0.02)

    def test_moved_scene_moves_its_sound(self) -> None:
        score, out = "work/projects/motion/film/score.py", self.project / "out/motion.mp4"
        self.write("work/projects/motion/film/style.css", CUE_STYLE)
        self.write(score, CUE_SCORE)
        for wait, own_score, sound in ((0.5, None, 0.5), (1.5, None, 1.5), (1.5, score, 1.9)):
            with self.subTest(wait=wait, own_score=own_score):
                self.write("work/projects/motion/film/film.js", CUE_FILM.replace("WAIT", str(wait)))
                film = {"page": self.page, "duration": 3, "score": own_score}
                self.write("work/projects/motion/data/motion.json", film)
                output = self.reels("render", self.project, "--quality", "draft", "--size", "720p", "--workers", "2")
                shown = [max(pixels) > 200 for pixels in raw_pictures(out, (90, 160))]
                self.assertEqual(shown.index(True), round(wait * 30))
                self.assertAlmostEqual(sound_start(out), sound, delta=0.02)
                self.assertRegex(output, r"\[OK\] loudness -1[45]\.\d LUFS")
                unknown = "[WARN] no effect has the name 'woosh', so its cue at 2.5 s is not heard"
                self.assertEqual(output.count(unknown), 0 if own_score else 1, output)

    def test_review_pictures_show_the_cues(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        script = self.project / "film/film.js"
        for name, cues in (("without", ""), ("with", "import { cue } from 'motion';\ncue(1.5, 'bell');\n")):
            script.write_text(cues + script.read_text(encoding="utf-8"), encoding="utf-8")
            self.reels("frames", self.project, "--at", "0.5", "1.5", "--out", self.root / f"{name}.png")
        sizes = [probe(self.root / f"{name}.png")["video"]["height"] for name in ("without", "with")]
        self.assertEqual(sizes[0], 640)
        strip = sizes[1] - 640
        self.assertGreater(strip, 0)
        left, right = (raw_picture(self.root / "with.png", 0, (360, strip), f"360:{strip}:{x}:640") for x in (0, 368))
        self.assertEqual(min(left), 255)
        self.assertLess(min(right), 100)
        self.assertIn("Sound: made from the project", self.reels("wave", self.project))

    def test_wrong_cues_are_explained(self) -> None:
        page = self.film_page()
        for values, message in (
            ([-1, "bell"], "cue(-1, 'bell'): the first value must be a second of the film, 0 or more"),
            (["1", "bell"], "cue(1, 'bell'): the first value must be a second of the film, 0 or more"),
            ([1, " "], "cue(1, ' '): the second value must be the name of a sound"),
            ([1, "bell", {"volume": 1}], "cue(1, 'bell'): unknown option volume, a cue takes only strength"),
            ([1, "bell", {"strength": 0}], "cue(1, 'bell'): strength must be above 0 and at most 1"),
            ([1, "bell", {"strength": 1.1}], "cue(1, 'bell'): strength must be above 0 and at most 1"),
        ):
            with self.subTest(values=values):
                self.assertEqual(json.loads(page.evaluate(CALL_HELPER, ["cue", values])), message)
        script = self.project / "film/film.js"
        moving = "update(t) {"
        script.write_text(
            "import { cue } from 'motion';\n"
            + script.read_text(encoding="utf-8").replace(moving, f"{moving} cue(1, 'bell');"),
            encoding="utf-8",
        )
        output = self.reels("frames", self.project, "--at", "1", code=2)
        self.assertIn("cue(1, 'bell'): call it while the page loads, not inside update", output)

    def test_missing_files_stop_every_command_before_the_first_frame(self) -> None:
        self.write(self.page, MISSING_FILES)
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        for command in (("render", "--quality", "draft", "--workers", "2"), ("frames",), ("cover", "--at", "1")):
            with self.subTest(command=command[0]):
                output = self.reels(command[0], self.project, *command[1:], code=2)
                self.assertIn("[FAIL] the film page did not start: cannot load ", output)
                for name in ("none.css", "none.woff2", "none.js", "missing.png", "../data/none.json"):
                    self.assertEqual(output.count(f"cannot load {name} (status 404)"), 1, output)
                self.assertNotIn("favicon", output)
        self.assertEqual(list((self.project / "out").glob("*.*")), [])

    def test_missing_file_of_a_later_scene_stops_the_film(self) -> None:
        self.write("work/projects/motion/film/film.js", LATE_FILE)
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        output = self.reels("cover", self.project, "--at", "1.5", code=2)
        self.assertIn("the film page failed at 1.5 s: cannot load late.png (status 404)", output)

    def test_page_cannot_draw_a_file_of_another_project(self) -> None:
        secret = "work/projects/client/notes.svg"
        self.write(secret, "<svg/>")
        self.write(self.page, MISSING_FILES.replace("missing.png", f"/{secret}"))
        output = self.reels("cover", self.project, "--at", "1", code=2)
        self.assertIn(f"cannot load {secret} (status 403): it is outside the project and work/assets/", output)
        self.assertIn("name its folder in allow_folders of motion.json", output)
        self.assertEqual(list((self.project / "out").glob("*.*")), [])

    def test_shared_files_and_named_folders_reach_the_picture(self) -> None:
        self.write(self.page, SHARED_FILES)
        for file, color in (("work/assets/logos/red.svg", "#f00"), ("work/brand/blue.svg", "#00f")):
            drawing = f'<rect width="1080" height="960" fill="{color}"/>'
            self.write(file, f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 960">{drawing}</svg>')
        data = {"page": self.page, "duration": 3}
        self.write("work/projects/motion/data/motion.json", data)
        output = self.reels("cover", self.project, "--at", "1", code=2)
        self.assertEqual(output.count("cannot load"), 1, output)
        self.assertIn("cannot load work/brand/blue.svg (status 403)", output)
        self.write("work/projects/motion/data/motion.json", data | {"allow_folders": ["work/brand"]})
        out = self.root / "cover.png"
        self.reels("cover", self.project, "--at", "1", "--size", "720p", "--out", out)
        shared, named = shown_colors(out, 0, ((540, 480), (540, 1440)))
        self.assertGreater(shared[0] - shared[2], 250, "the file from work/assets is not shown")
        self.assertGreater(named[2] - named[0], 250, "the file from work/brand is not shown")

    def test_page_that_breaks_during_the_film_is_explained(self) -> None:
        self.write("work/projects/motion/film/film.js", LATE_FAILURE)
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        self.assertIn("late scene", self.reels("frames", self.project, "--at", "1.5", code=2))
        output = self.reels("render", self.project, "--quality", "draft", "--workers", "2", code=2)
        self.assertRegex(output, r"the film page failed at 1[.\d]* s: .*late scene")

    def test_interrupted_render_ends_soon_and_leaves_no_files(self) -> None:
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 60})
        temporary = self.root / "temporary"
        temporary.mkdir()
        options = ("--quality", "draft", "--size", "720p", "--workers", "2")
        with mock.patch.dict(os.environ, dict.fromkeys(("TMP", "TEMP", "TMPDIR"), str(temporary))):
            result = run(sys.executable, "-c", STOPPED_RENDER, "render", self.project, *options, cwd=self.root)
        self.assertEqual(result.returncode, 130, result.stdout + result.stderr)
        self.assertIn("[WARN] stopped by the user", result.stderr)
        self.assertLess(float(result.stdout.split()[-2]), 5, result.stdout)
        self.assertEqual(list(temporary.glob("reels-*")), [])
        event = json.loads(self.reels("events", "--last", "1"))
        self.assertEqual((event["event"], event["properties"]["reason"]), ("render_failed", "stopped by the user"))

    def test_broken_page_reports_its_own_error(self) -> None:
        self.write("work/projects/motion/film/film.js", "throw new Error('broken scene');")
        self.write("work/projects/motion/data/motion.json", {"page": self.page, "duration": 3})
        started = time.monotonic()
        self.assertIn("broken scene", self.reels("frames", self.project, code=2))
        self.assertLess(time.monotonic() - started, 20, "the error waits for the start timeout")
        self.reels("render", self.project, "--quality", "draft", "--workers", "1", code=2)
        event = json.loads(self.reels("events", "--last", "1"))
        self.assertEqual((event["event"], event["properties"]["reason"]), ("render_failed", "engine error"))

    def test_page_that_never_gets_ready_is_explained(self) -> None:
        silent = self.enterContext(socket.create_server(("127.0.0.1", 0)))
        server = f"http://127.0.0.1:{silent.getsockname()[1]}"
        address = f"{server}/slow.json"
        spec = {"page": self.page, "duration": 3, "allow_network": [server]}
        self.write("work/projects/motion/data/motion.json", spec)
        late = "[FAIL] the film page did not start: window.film.ready did not finish within 1 s."
        for command, ready, code, expected in (
            ("render", "ready: new Promise(() => {}),", 2, f"{late} No request is open, so check the promises"),
            ("frames", f"ready: fetch('{address}'),", 2, f"{late} Check the requests that are still open: {address}"),
            ("cover", "ready: Promise.reject(new Error('no data')),", 2, "[FAIL] the film page did not start: no data"),
            ("cover", "", 0, "[OK] saved the cover"),
        ):
            with self.subTest(command=command, ready=ready):
                self.write("work/projects/motion/film/film.js", f"window.film = {{ {ready} seek() {{}} }};")
                options = ("--quality", "draft", "--workers", "2") if command == "render" else ("--at", "1")
                result = run(sys.executable, "-c", SHORT_WAIT, command, self.project, *options, cwd=self.root)
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode, code, output)
                self.assertIn(expected, output)
                self.assertNotIn("Traceback", output)
        self.write("work/projects/motion/film/index.html", f"<script src='{address}'></script>")
        start_wait = SHORT_WAIT.replace("READY", "START")
        result = run(sys.executable, "-c", start_wait, "frames", self.project, "--at", "1", cwd=self.root)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(f"exceeded. Check the requests that are still open: {address}", result.stdout + result.stderr)


class AnimationFilmTests(LiveTestCase):
    """Films moved by animations of the browser. The numbers of a film that is moved by its script are the reference."""

    def setUp(self) -> None:
        super().setUp()
        self.reels("init", "css")
        self.project = self.root / "work/projects/css"
        self.page = "work/projects/css/film/index.html"
        self.write("work/projects/css/data/motion.json", {"page": self.page, "duration": 3, "samples": 2})
        self.write_film(CSS_FILM)

    def write_film(self, script: str, style: str = "") -> None:
        self.write("work/projects/css/film/style.css", CSS_STYLE + style)
        self.write("work/projects/css/film/film.js", script)

    def film(self, name: str, workers: int) -> tuple[list[bytes], str]:
        out = self.root / f"{name}.mp4"
        options = ("--from", "1", "--to", "1.9", "--size", "720p", "--workers", str(workers))
        output = self.reels("render", self.project, *options, "--out", out)
        return raw_pictures(out, (720, 8)), output

    def test_delay_loop_and_alternate_direction_look_like_in_a_normal_browser(self) -> None:
        from playwright.sync_api import sync_playwright

        with serve(self.root, MotionSpec(self.page, 3)) as base, sync_playwright() as playwright:
            page = playwright.chromium.launch().new_page()
            page.goto(f"{base}/{self.page}")
            seen = page.evaluate(NORMAL_PLAYBACK)
        self.assertGreater(len(seen), 40)
        for name, milliseconds, browser, film in seen:
            self.assertAlmostEqual(browser, film, delta=0.1, msg=f"{name} after {milliseconds} ms")

    def test_three_workers_draw_the_blurred_film_that_one_worker_draws_with_a_script(self) -> None:
        pictures, output = self.film("animated", 3)
        self.write_film(COUNTED_FILM)
        counted, _ = self.film("counted", 1)
        self.assertEqual(len(counted), 27)
        blurred = [value for picture in counted for value in picture if 60 < value < 200]
        self.assertGreater(len(blurred), 1000, "the reference has no motion blur")
        for frame, (picture, expected) in enumerate(zip(pictures, counted, strict=True)):
            difference = max(abs(a - b) for a, b in zip(picture, expected, strict=True))
            self.assertLess(difference, 5, f"frame {frame}")
        self.assertEqual(output.count("start of their scene: element.animate(), slide.\n"), 1, output)
        self.assertNotIn("transition", output)

    def test_transition_shows_its_end_with_a_warning_and_a_scroll_animation_is_refused(self) -> None:
        self.write_film(CSS_FILM, ".bar { transition: background 0.4s; } .dark { background: #333; }")
        sheet = self.root / "sheet.png"
        output = self.reels("frames", self.project, "--at", "1.5", "1.6", "--out", sheet)
        self.assertEqual(output.count("only its end is shown: background-color. Use tween()"), 1, output)
        colors = [raw_picture(sheet, 0, (1, 1), f"10:10:{x}:75")[0] for x in (47, 368 + 79)]
        for color, expected in zip(colors, (255, 51), strict=True):
            self.assertAlmostEqual(color, expected, delta=3)
        self.write_film(CSS_FILM, ".loop { animation-timeline: scroll(); }")
        output = self.reels("frames", self.project, "--at", "0.5", "1.5", code=2)
        self.assertIn("failed at 1.5 s: Error: slide of <div> follows the scroll position, and a film does not", output)

    def test_animation_that_is_paused_after_it_ran_stops_the_render(self) -> None:
        self.write_film(CSS_FILM, ".dark { animation-play-state: paused; }")
        for options in (("--workers", "1"), ("--workers", "3")):
            with self.subTest(options=options):
                output = self.reels("render", self.project, *options, "--size", "720p", "--quality", "draft", code=2)
                self.assertRegex(
                    output, r"failed at [12][.\d]* s: Error: slide of <div> changes between paused and running, and"
                )


class LoudnessTests(LiveTestCase):
    """Compares the printed levels with the results of ffmpeg itself."""

    def sound(self, name: str, source: str, *options: str) -> Path:
        file = self.root / name
        command = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", source, *options, str(file)]
        subprocess.run(command, check=True)
        return file

    def filter_output(self, file: Path, filters: str) -> str:
        return run("ffmpeg", "-hide_banner", "-nostats", "-i", file, "-af", filters, "-f", "null", "-").stderr

    def printed(self, output: str, name: str) -> float:
        return float(re.findall(rf"{name}:? (-?[\d.]+) L?[dU]", output)[0])

    def test_levels_agree_with_the_summary_of_ffmpeg(self) -> None:
        loud, quiet, silent = "between(t,4,8)", "between(t,11,15)", "gt(t,18)"
        level = f"if({loud},0.6,if({quiet},0.02,if({silent},0,0.2)))"
        file = self.sound("zażółć.wav", f"aevalsrc=exprs='{level}*sin(2*PI*440*t)':d=22:s=44100")
        output = self.reels("loudness", file, code=1)
        summary = self.filter_output(file, "ebur128=peak=true")
        for name, printed in (("I", "loudness"), ("LRA", "Loudness range"), ("Peak", "true peak")):
            expected = float(re.findall(rf"^\s+{name}:\s+(\S+)", summary, re.MULTILINE)[-1])
            self.assertAlmostEqual(self.printed(output, printed), expected, delta=0.1, msg=name)
        self.assertRegex(output, r"Loudest moments?: 4\.\d to 7\.\d s")
        self.assertRegex(
            output, r"Quietest moments: 18\.\d to 21\.\d s \(silence\), 11\.\d to 14\.\d s \(-3\d\.\d LUFS\)"
        )

    def test_steady_sound_agrees_with_loudnorm(self) -> None:
        file = self.sound(
            "steady.wav", "sine=frequency=997:duration=12:sample_rate=48000", "-af", "volume=2,pan=stereo|c0=c0|c1=c0"
        )
        measured = json.loads(re.findall(r"\{[^{}]*\}", self.filter_output(file, "loudnorm=print_format=json"))[-1])
        output = self.reels("loudness", file, "--target", measured["input_i"])
        self.assertAlmostEqual(self.printed(output, "loudness"), float(measured["input_i"]), delta=0.1)
        self.assertAlmostEqual(self.printed(output, "true peak"), float(measured["input_tp"]), delta=0.1)
        self.assertAlmostEqual(self.printed(output, "Loudness range"), float(measured["input_lra"]), delta=0.1)

    def test_high_peak_between_two_samples_is_a_warning(self) -> None:
        for volume, peak, warnings in ((1, 0, 1), (0.7, -3.1, 0)):
            tone = f"aevalsrc=exprs='{volume}*sin(PI*t/4)*sin(2*PI*12000*t+PI/4)':d=4:s=48000"
            output = self.reels("loudness", self.sound("tone.wav", tone), code=1)
            self.assertAlmostEqual(self.printed(output, "true peak"), peak, delta=0.1)
            self.assertEqual(output.count("[WARN] true peak"), warnings, output)

    def test_silence_and_very_short_sound_are_explained(self) -> None:
        for source, reason in (
            ("sine=duration=0.2", "[FAIL] the sound track is shorter than 0.4 seconds, too short to measure: tone.wav"),
            ("anullsrc=duration=4", "[FAIL] the sound track is silent: tone.wav"),
            ("sine=duration=2", "Note: loudness range, short-term loudness and the loudest and quietest moments need"),
        ):
            with self.subTest(source=source):
                self.assertIn(reason, self.reels("loudness", self.sound("tone.wav", source), code=1))


class FilmNetworkTests(LiveTestCase):
    """Local servers stand for the internet, because another port on this computer is outside the film as well."""

    def setUp(self) -> None:
        super().setUp()
        self.reels("init", "motion")
        self.project = self.root / "work/projects/motion"

    def outside(self) -> tuple[str, list[str]]:
        """Start a server that answers with a color, and return its address and the paths that it was asked for."""
        asked: list[str] = []

        class Outside(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                asked.append(self.path)
                target = self.path.partition("?to=")[2]
                self.send_response(302 if target else 200)
                if target:
                    self.send_header("Location", target)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(b"rgb(0, 200, 83)")

            do_POST = do_GET

            @override
            def log_message(self, format: str, *args: object) -> None:
                return

        server = LoopbackServer(("127.0.0.1", 0), Outside)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}", asked

    def film(self, script: str, *allowed: str) -> None:
        spec = {"page": "work/projects/motion/film/index.html", "duration": 3}
        self.write("work/projects/motion/data/motion.json", spec | ({"allow_network": allowed} if allowed else {}))
        self.write("work/projects/motion/film/film.js", script)

    def test_online_font_stops_every_command_with_one_clear_error(self) -> None:
        self.film("window.film = { ready: document.fonts.load('1em Online'), seek() {} };")
        font = "https://fonts.example/online.woff2"
        style = f"@font-face {{ font-family: Online; src: url({font}); }}"
        self.write("work/projects/motion/film/style.css", style)
        for command in (("render", "--quality", "draft", "--workers", "2"), ("frames",), ("cover", "--at", "1")):
            with self.subTest(command=command[0]):
                self.assertEqual(
                    self.reels(command[0], self.project, *command[1:], code=2).splitlines()[-1],
                    f"[FAIL] the film page did not start: blocked {font} (download it to work/assets/fonts and run "
                    'reels assets scan). Or allow it in motion.json with "allow_network": ["https://fonts.example"]',
                )
        self.assertEqual(list((self.project / "out").glob("*.*")), [])

    def test_page_has_no_way_to_another_server(self) -> None:
        server, asked = self.outside()
        packets = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        packets.bind(("127.0.0.1", 0))
        packets.setblocking(False)
        self.film(EVERY_WAY_OUT.replace("OUTSIDE", server).replace("UDP", str(packets.getsockname()[1])))
        output = self.reels("frames", self.project, "--at", "1", code=2)
        self.assertIn(f"blocked {server}/", output)
        self.assertEqual(asked, [])
        self.assertRaises(BlockingIOError, packets.recv, 1)

    def test_allowed_server_is_used_and_named(self) -> None:
        server, asked = self.outside()
        self.film(
            f"""
            const answer = new Promise((resolve) => {{
              new WebSocket('{server.replace("http", "ws")}/socket').onclose = resolve;
            }});
            const color = fetch('{server}/color').then((response) => response.text());
            const paint = (value) => {{ document.body.style.background = value; }};
            window.film = {{ ready: Promise.all([color.then(paint), answer]), seek() {{}} }};
            """,
            server,
        )
        output = self.reels("cover", self.project, "--at", "1", "--out", self.root / "cover.png")
        self.assertIn(f"[WARN] motion.json allows the film page to use {server}\n", output)
        self.assertEqual(sorted(asked), ["/color", "/socket"])
        (color,) = shown_colors(self.root / "cover.png", 0, [(540, 100)])
        self.assertLess(max(abs(a - b) for a, b in zip(color, (0, 200, 83), strict=True)), 4, color)

    def test_allowed_server_cannot_redirect_to_another_one(self) -> None:
        (server, _), (other, asked) = self.outside(), self.outside()
        self.film(f"window.film = {{ ready: fetch('{server}/a?to={other}/data.json'), seek() {{}} }};", server)
        output = self.reels("frames", self.project, "--at", "1", code=2)
        self.assertIn(f"blocked {other}/data.json (save it next to the film page). Or allow it", output)
        self.assertIn(f'"allow_network": ["{server}", "{other}"]', output)
        self.assertEqual(asked, [])


class LottieFilmTests(LiveTestCase):
    """A small player replaces dotlottie-web. It draws a box that moves from the left to the right edge of the canvas
    and lines with the height of one pixel, which show a change of the canvas size.

    Like the real player, it leaves the canvas as it is when the frame is after the last one.
    """

    def setUp(self) -> None:
        super().setUp()
        self.reels("init", "icons")
        self.project = self.root / "work/projects/icons"
        self.assets, self.player = self.project / "assets", self.project / "film/vendor/dotlottie-web"
        self.write("work/projects/icons/film/vendor/dotlottie-web/index.js", LOTTIE_PLAYER)
        self.write("work/projects/icons/film/vendor/dotlottie-web/dotlottie-player.wasm", "")
        self.write(
            "work/projects/icons/film/style.css", "body { margin: 0; background: #000; } .icon { height: 960px; }"
        )
        self.write("work/projects/icons/film/film.js", LOTTIE_FILM)
        self.page = "work/projects/icons/film/index.html"
        self.write("work/projects/icons/data/motion.json", {"page": self.page, "duration": 3, "samples": 4})
        animation = {"fr": 25, "ip": 0, "op": 25, "layers": []}
        self.write("work/projects/icons/assets/icon.json", animation)
        with zipfile.ZipFile(self.assets / "icon.lottie", "w") as packed:
            packed.writestr("animations/icon.json", json.dumps(animation))

    def render(self, name: str, *options: str) -> list[bytes]:
        """Return the first and the last row of every frame in the first 0.9 s."""
        out = self.root / f"{name}.mp4"
        self.reels("render", self.project, *options, "--to", "0.9", "--size", "720p", "--skip-loudness", "--out", out)
        return raw_pictures(out, (720, 2))

    def test_speed_is_the_same_at_30_and_60_fps(self) -> None:
        for fps in (30, 60):
            pictures = self.render(str(fps), "--quality", "draft", "--fps", str(fps), "--workers", "2")
            self.assertEqual(len(pictures), fps * 0.9)
            for frame, picture in enumerate(pictures):
                moment = frame / fps
                places = (max(0, moment - 0.2) * 0.5, min(moment * 2 % 1, 24 / 25))
                for row, place in enumerate(places):
                    white = [x for x, value in enumerate(picture[720 * row :][:720]) if value > 127]
                    with self.subTest(fps=fps, frame=frame, row=row):
                        self.assertAlmostEqual(white[0], place * 720, delta=2)
                        self.assertAlmostEqual(white[-1], min(719, (place + 1 / 8) * 720), delta=2)

    def test_blurred_film_is_the_same_with_any_number_of_workers(self) -> None:
        one, two = (self.render(workers, "--workers", workers) for workers in ("1", "2"))
        self.assertEqual((self.root / "1.mp4").read_bytes(), (self.root / "2.mp4").read_bytes())
        self.assertEqual(len(one), len(two))
        resting, moving = one[3][:720], one[9][720:]
        self.assertLess(sum(20 < value < 235 for value in resting), 6)
        self.assertGreater(sum(20 < value < 235 for value in moving), 12, "no motion blur")

    def message(self, page: Any, file: str, options: dict[str, int]) -> str:
        page.reload()
        return str(page.evaluate(LOTTIE_MESSAGE, [f"../assets/{file}", options]))

    def test_missing_and_damaged_files_are_named(self) -> None:
        from playwright.sync_api import sync_playwright

        (self.assets / "cut.lottie").write_bytes((self.assets / "icon.lottie").read_bytes()[:40])
        self.write("work/projects/icons/assets/cut.json", '{"fr": 25, "ip": 0,')
        self.write("work/projects/icons/assets/data.json", {"title": "Hello"})
        picture = {"fr": 25, "ip": 0, "op": 25, "layers": [], "assets": [{"u": "images/", "p": "sun.png", "e": 0}]}
        self.write("work/projects/icons/assets/picture.json", picture)
        damaged = "the file is damaged or is not a Lottie animation"
        with serve(self.root, MotionSpec(self.page, 3)) as base, sync_playwright() as playwright:
            page = playwright.chromium.launch().new_page()
            page.goto(f"{base}/{self.page}")
            for file, options, expected in (
                ("cut.lottie", {}, damaged),
                ("cut.json", {}, damaged),
                ("data.json", {}, damaged),
                ("picture.json", {}, "it needs the separate file sun.png, so export it with the pictures inside"),
                ("icon.json", {"speed": 0}, "speed must be a number above 0, for example 0.5 or 2"),
            ):
                with self.subTest(file=file):
                    self.assertEqual(self.message(page, file, options), f'lottie("../assets/{file}"): {expected}')
        self.write("work/projects/icons/film/film.js", LOTTIE_FILM.replace("icon.lottie", "gone.lottie"))
        output = self.reels("frames", self.project, "--at", "0.5", code=2)
        self.assertIn('lottie("../assets/gone.lottie"): cannot load the file (status 404)', output)

    def test_missing_player_is_explained(self) -> None:
        for name, reason in (("dotlottie-player.wasm", "no wasm file"), ("index.js", "Failed to fetch")):
            (self.player / name).unlink()
            with self.subTest(name=name):
                output = self.reels("frames", self.project, "--at", "0.5", code=2)
                self.assertIn("Take index.js and dotlottie-player.wasm from the folder dist of the npm", output)
                self.assertIn(f"put them into work/projects/icons/film/vendor/dotlottie-web/ ({reason}", output)


class ClipFilmTests(LiveTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.reels("init", "clips")
        self.project = self.root / "work/projects/clips"
        self.assets = self.project / "assets"

    def tearDown(self) -> None:
        self.assertFalse((self.project / ".cache").exists(), "the clip pictures are still there")

    def write_film(self, file: str, length: float = 4, options: str = "{}", code: str = "") -> None:
        film = ONE_CLIP_FILM.replace("FILE", file).replace("OPTIONS", options).replace("CODE", code)
        self.write("work/projects/clips/film/film.js", film.replace("LENGTH", str(length)))
        page = "work/projects/clips/film/index.html"
        self.write("work/projects/clips/data/motion.json", {"page": page, "duration": length})

    def numbers(self, pixels: bytes) -> tuple[int | None, int | None]:
        return stripe_number(pixels[:STRIPES]), stripe_number(pixels[-STRIPES:])

    def test_frame_100_is_the_same_in_every_command_and_with_any_number_of_workers(self) -> None:
        numbered_clip(self.assets / "numbers.mp4", 4)
        self.write_film("numbers.mp4")
        self.write("work/projects/clips/film/film.js", CLIP_FILM)
        films = []
        for workers in ("1", "2"):
            films.append(self.root / f"{workers}.mp4")
            options = ("--from", "2.4", "--to", "3.6", "--quality", "standard", "--size", "720p", "--out", films[-1])
            self.reels("render", self.project, *options, "--workers", workers)
        shown = [self.numbers(pixels) for pixels in raw_pictures(films[0], (STRIPES, 4))]
        self.assertEqual([whole for whole, _ in shown], list(range(72, 108)))
        self.assertEqual([slow for _, slow in shown[4:]], [30 + (frame - 16) // 2 for frame in range(76, 108)])
        self.assertEqual(films[0].read_bytes(), films[1].read_bytes())
        cover, sheet = self.root / "cover.png", self.root / "sheet.png"
        self.reels("frames", self.project, "--at", "3.34", "--out", sheet)
        self.assertEqual(self.numbers(raw_picture(sheet, 0, (STRIPES, 4), "360:640:0:0")), (100, 72))
        for moment, expected in (("3.35", (100, 72)), ("3.97", (119, 81))):
            self.reels("cover", self.project, "--at", moment, "--size", "720p", "--out", cover)
            self.assertEqual(self.numbers(raw_picture(cover, 0, (STRIPES, 4))), expected, moment)

    def test_clip_from_a_phone_is_turned_and_loses_its_hdr(self) -> None:
        self.assets.mkdir(exist_ok=True)
        lying, phone = self.root / "lying.mp4", self.assets / "phone.mp4"
        source = "color=black:s=320x180:r=30:d=0.5,drawbox=w=iw/2:h=ih:color=white:t=fill,format=yuv420p"
        run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-c:v", "libx264", lying)
        run("ffmpeg", "-v", "error", "-display_rotation", "90", "-i", lying, "-c", "copy", phone)
        self.write_film(phone.name)
        cover = self.root / "cover.png"
        self.reels("cover", self.project, "--at", "0.2", "--size", "720p", "--out", cover)
        self.assertEqual((probe(phone)["video"]["width"], probe(phone)["video"]["height"]), (320, 180))
        self.assertLess(picture_distance((cover, 0), (phone, 0)), 3)
        for transfer, white, highlight in (("smpte2084", 143, 165), ("arib-std-b67", 180, 209)):
            with self.subTest(transfer=transfer):
                tags = f"setparams=range=tv:color_trc={transfer}"
                halves = f"geq=lum='if(lt(X,W/2),{white},{highlight})':cb=128:cr=128"
                source = f"color=gray:s=180x320:r=30:d=0.5,format=yuv420p,{halves},{tags}"
                hdr = self.assets / f"{transfer}.mp4"
                run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-c:v", "libx264", hdr)
                self.write_film(hdr.name)
                self.reels("cover", self.project, "--at", "0.2", "--size", "720p", "--out", cover)
                left, right = (raw_picture(cover, 0, (1, 1), f"1:1:{x}*iw/4:ih/2")[0] for x in (1, 3))
                self.assertAlmostEqual(left, 230, delta=12)
                self.assertTrue(left + 5 < right < 254, (left, right))

    def test_shaky_clip_is_steady_and_a_preview_shows_the_picture_of_the_film(self) -> None:
        shaky_clip(self.assets / "hand.mp4")
        shake = []
        for options in ("{}", "{ stabilize: true }"):
            self.write_film("hand.mp4", 3, options)
            output = self.reels("render", self.project, "--quality", "draft", "--size", "720p", "--workers", "2")
            shake.append(restlessness(self.project / "out/clips.mp4"))
        self.assertLess(shake[1], shake[0] / 5, shake)
        self.assertRegex(output, r'\[OK\] clip\("\.\./assets/hand\.mp4"\): stabilized, zoom \d+%')
        cover = self.root / "cover.png"
        self.reels("cover", self.project, "--at", "1", "--size", "720p", "--out", cover)
        self.assertLess(picture_distance((cover, 0), (self.project / "out/clips.mp4", 1)), 4)
        self.assertEqual(len(list((self.root / stabilize.CACHE).iterdir())), 1)

    def test_unusable_clips_are_explained(self) -> None:
        numbered_clip(self.assets / "numbers.mp4", 2)
        self.write("work/projects/clips/assets/broken.mp4", "not a video")
        for name in ("list.mpd", "list.mp4"):
            self.write(f"work/projects/clips/assets/{name}", DASH_LIST.format("numbers.mp4"))
        numbered_clip(self.root / "work/projects/private/1.mp4", 2)
        for file, options, code, expected in (
            ("none.mp4", "{}", "", "there is no file work/projects/clips/assets/none.mp4"),
            ("broken.mp4", "{}", "", "is damaged, not fully copied or not a video"),
            ("list.mpd", "{}", "", '/list.mpd") is damaged, not fully copied or not a video'),
            ("list.mp4", "{}", "", '/list.mp4") is damaged, not fully copied or not a video'),
            ("../../private/1.mp4", "{}", "", 'private/1.mp4"): it is outside the project and work/assets/'),
            (
                "numbers.mp4",
                "{ from: 1 }",
                "",
                "is too short: the film needs it up to 2.53 s, but the video ends at 2.00",
            ),
            ("numbers.mp4", "{ speed: 0 }", "", "speed must be a number above 0"),
            ("numbers.mp4", "{ stabilize: 2 }", "", "stabilize must be true, false or a number from 0 to 1"),
            ("numbers.mp4", "{ speed: 0.5 }", "if (t > 1) throw new Error('late scene');", "late scene"),
        ):
            with self.subTest(expected=expected):
                self.write_film(file, options=options, code=code)
                output = self.reels("frames", self.project, "--at", "0.5", "1.5", code=2)
                self.assertIn(expected, output)

    def test_deep_check_measures_text_beside_a_clip_and_opens_the_allowed_folders(self) -> None:
        numbered_clip(self.assets / "numbers.mp4", 4)
        self.write("work/brand/film.css", CLIP_WITH_TEXT_STYLE)
        self.write("work/projects/clips/film/style.css", "@import '/work/brand/film.css';")
        self.write_film("numbers.mp4")
        self.write("work/projects/clips/film/film.js", CLIP_WITH_TEXT_FILM)
        settings = self.project / "data/motion.json"
        spec = json.loads(settings.read_text(encoding="utf-8")) | {"allow_folders": ["work/brand"]}
        settings.write_text(json.dumps(spec), encoding="utf-8")
        output = self.reels("check", self.project, "--deep", code=1)
        self.assertIn('[FAIL] "Below the clip" leaves the safe area by', output)
        self.assertIn(" at 1 s: its bottom edge is at 14", output)

    def test_render_never_replaces_a_clip_of_the_film(self) -> None:
        clip = self.assets / "numbers.mp4"
        numbered_clip(clip, 2)
        self.write_film(clip.name, length=3)
        content = clip.read_bytes()
        options = ("--quality", "draft", "--size", "720p", "--out", clip)
        output = self.reels("render", self.project, *options, code=2)
        self.assertIn("and the render would replace it. Choose another --out", output)
        self.assertEqual(clip.read_bytes(), content)

    def test_folder_and_file_names_can_have_special_characters(self) -> None:
        numbered_clip(self.assets / "100% C# zdjęcie/1.mp4", 1)
        self.write_film("100% C# zdjęcie/1.mp4")
        self.project = self.project.rename(self.project.with_name("50%20 C# żółć"))
        page = f"work/projects/{self.project.name}/film/index.html"
        self.write(f"work/projects/{self.project.name}/data/motion.json", {"page": page, "duration": 4})
        cover = self.root / "cover.png"
        self.reels("cover", self.project, "--at", "0.7", "--size", "720p", "--out", cover)
        self.assertEqual(stripe_number(raw_picture(cover, 0, (STRIPES, 1))), 21)

    def test_interrupted_cut_leaves_no_pictures(self) -> None:
        numbered_clip(self.assets / "numbers.mp4", 30)
        self.write_film("numbers.mp4", length=30)
        options = ("render", self.project, "--quality", "draft", "--size", "720p", "--workers", "2")
        result = run(sys.executable, "-c", STOPPED_CUT, *options, cwd=self.root)
        self.assertEqual(result.returncode, 130, result.stdout + result.stderr)
        self.assertLess(float(result.stdout.split()[-2]), 5, result.stdout)


class SoundPictureTests(LiveTestCase):
    def assert_picture(self, project: Path, color: str) -> None:
        """Check the size of the picture and look for a color in it."""
        out = project / "out/wave.png"
        video = probe(out)["video"]
        self.assertEqual((video["codec_name"], video["width"]), ("png", WIDTH))
        pixels = raw_picture(out, 0, (WIDTH, video["height"]), pixels="rgb24")
        self.assertGreater(pixels.count(bytes.fromhex(color.removeprefix("#"))), 100)

    def test_moved_hit_of_an_animated_film_is_marked(self) -> None:
        self.reels("init", "motion")
        project = self.root / "work/projects/motion"
        page, score = (f"work/projects/motion/film/{name}" for name in ("index.html", "score.py"))
        self.write(score, CLICK)
        self.write("work/projects/motion/film/film.js", CUT_AT_1_S)
        self.write("work/projects/motion/data/motion.json", {"page": page, "duration": 3, "score": score})
        moved = "hit 0.20 s (6 frames) after the scene change"
        output = self.reels("wave", project)
        self.assertIn("Sound: made from the project, because motion.mp4 is missing", output)
        self.assertIn("[WARN] scene changes are unknown, because motion.mp4 is missing", output)
        self.assertNotIn(moved, output)
        self.reels("render", project, "--quality", "draft", "--size", "720p", "--workers", "2")
        output = self.reels("wave", project)
        self.assertIn("Sound: read from the finished film motion.mp4", output)
        self.assertIn("Scene changes: 1, found in the finished film motion.mp4", output)
        self.assertRegex(output, rf"0:01\.000 to 0:01\.\d+: {re.escape(moved)}")
        self.assert_picture(project, ALERT)

    def test_moved_hit_of_a_text_film_is_marked_without_a_render(self) -> None:
        self.reels("init", "text")
        project = self.root / "work/projects/text"
        (project / "data/motion.json").unlink()
        bursts = "0.5*sin(2*PI*220*t)*(between(t,1,1.1)+between(t,2.2,2.3)+between(t,3,3.1))"
        music = self.root / "work/assets/music/hits.wav"
        music.parent.mkdir(parents=True, exist_ok=True)
        run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"aevalsrc='0.02*sin(2*PI*220*t)+{bursts}':d=4", music)
        film = {
            "duration_s": 4,
            "size": [1080, 1920],
            "background": "#101018",
            "font": self.font(),
            "audio": {"file": "work/assets/music/hits.wav"},
            "scenes": [{"start": start, "end": start + 1, "text": f"Zażółć {start}: 100%"} for start in range(4)],
        }
        self.write("work/projects/text/data/film.json", film)
        output = self.reels("wave", project)
        self.assertIn("Scene changes: 3, written in film.json", output)
        self.assertEqual(output.count("[WARN]"), 1, output)
        self.assertRegex(output, r"0:02\.000 to 0:02\.\d+: hit 0\.(19|20|21) s \(6 frames\) after the scene change")
        self.assert_picture(project, ALERT)

    def test_peaks_above_full_scale_and_between_samples_are_measured(self) -> None:
        for name, samples, wave in (
            ("over.wav", "pcm_f32le", "1.5*sin(2*PI*997*t)"),
            ("between.wav", "pcm_s16le", "0.999*sqrt(2)*sin(2*PI*12000*t+PI/4)"),
        ):
            file = self.root / name
            source = ("-f", "lavfi", "-i", f"aevalsrc='{wave}':s=48000:d=1", "-c:a", samples, file)
            self.assertEqual(run("ffmpeg", "-v", "error", *source).stderr, "")
            with self.subTest(name):
                (place,) = loud_places(measure(file, 1))
                self.assertAlmostEqual(place.peak, 3.3, delta=0.5)


class FlashingTests(LiveTestCase):
    def film(self, name: str, source: str, filters: str, seconds: float = 3) -> Path:
        """Make a small film with a tone at 30 fps. The filters know the number of the frame as ``n``."""
        film = self.root / name
        film.parent.mkdir(parents=True, exist_ok=True)
        command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-f", "lavfi", "-i", "sine"]
        command += ["-t", str(seconds), "-vf", f"{filters},{video_filter(360, 640)}", "-r", "30"]
        result = run(*command, "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", film)
        self.assertEqual(result.returncode, 0, result.stderr)
        return film

    def test_film_with_ten_flashes_in_a_second_fails_and_its_softened_copy_passes(self) -> None:
        flash = "drawbox=color=white:thickness=fill:enable='between(n,30,59)*lt(mod(n,3),1)'"
        film = self.film("błysk.mp4", "color=black:rate=30", flash)
        before = film.read_bytes()
        output = self.reels("flashing", film, code=1)
        self.assertRegex(output, r"\[FAIL\] błysk\.mp4 from 1\.00 to 1\.9\d s: 10 flashes in one second")
        frames = sorted((self.root / "błysk.mp4-flashing").iterdir())
        light = [raw_picture(frame, 0, (1, 1))[0] > 127 for frame in frames]
        self.assertIn(light, ([True, False, True, False], [False, True, False, True]))
        self.assertIn("[OK] błysk.mp4.softened.mp4 passes", self.reels("flashing", film, "--soften", "--yes"))
        self.assertEqual(film.read_bytes(), before)
        copy = probe(self.root / "błysk.mp4.softened.mp4")
        self.assertEqual((copy["video"]["width"], copy["video"]["height"]), (360, 640))
        self.assertEqual((copy["video"]["nb_frames"], copy["video"]["color_space"]), ("90", "bt709"))
        self.assertEqual(copy["audio"]["codec_name"], "aac")

    def test_softened_copy_has_sound_that_mp4_can_hold(self) -> None:
        flash = "drawbox=color=white:thickness=fill:enable='between(n,30,59)*lt(mod(n,3),1)'"
        film = self.film("film.mp4", "color=black:rate=30", flash)
        for name, codec in (("film.avi", "pcm_u8"), ("film.mkv", "vorbis")):
            with self.subTest(sound=codec):
                encoder = ("-c:a", codec, "-strict", "experimental", "-ac", "2")
                result = run("ffmpeg", "-v", "error", "-i", film, "-c:v", "copy", *encoder, self.root / name)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"[OK] {name}.softened.mp4 passes", self.reels("flashing", name, "--soften", "--yes"))
                copy = probe(self.root / f"{name}.softened.mp4")
                self.assertEqual(copy["audio"]["codec_name"], "aac")
                self.assertAlmostEqual(float(copy["audio"]["duration"]), 3, delta=0.1)

    def test_red_flashes_fail_and_a_small_area_passes(self) -> None:
        box = "drawbox=color=0xE60000:thickness=fill:enable='lt(mod(n,6),3)'"
        red = self.film("red.mp4", "color=0x707070:rate=30", box)
        self.assertIn("5 flashes between red and another color", self.reels("flashing", red, code=1))
        box = "drawbox=x=120:y=250:w=110:h=120:color=white:thickness=fill:enable='lt(mod(n,4),2)'"
        self.reels("flashing", self.film("small.mp4", "color=black:size=360x640:rate=30", box))

    def test_finished_film_with_quick_cuts_passes(self) -> None:
        shots = "hue=h=120:enable='eq(mod(floor(n/6),3),1)',negate=enable='eq(mod(floor(n/6),3),2)'"
        film = self.film("reel/out/reel.mp4", "testsrc2=size=360x640:rate=30", shots)
        self.assertIn("[OK] reel.mp4 passes", self.reels("flashing", self.root / "reel"))
        self.assertEqual(list(film.parent.iterdir()), [film])

    def test_film_that_cannot_be_measured_is_an_error(self) -> None:
        film = self.film("film.mp4", "testsrc2=size=360x640:rate=30", "null", seconds=2)
        whole, bright = self.root / "whole.mp4", self.root / "hdr.mp4"
        run("ffmpeg", "-v", "error", "-i", film, "-c", "copy", "-movflags", "+faststart", whole)
        film.write_bytes(whole.read_bytes()[: whole.stat().st_size * 2 // 3])
        self.assertIn("it is damaged or not fully copied", self.reels("flashing", film, code=2))
        run("ffmpeg", "-v", "error", "-i", whole, "-vf", "setparams=color_trc=arib-std-b67", bright)
        self.assertIn("convert the film to SDR first", self.reels("flashing", bright, code=2))


class AssetReportTests(LiveTestCase):
    def picture(self, name: str, *options: str, bars: str = "", source: str = "") -> None:
        """Draw black bars, given as ``x:y:w:h``, on a transparent picture, or convert another picture."""
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        boxes = "".join(f",drawbox={box}:color=black:t=fill:replace=1" for box in bars.split())
        drawing = ("-f", "lavfi", "-i", f"color=black@0:s=800x600:d=1,format=rgba{boxes}")
        given = ("-i", str(self.root / source)) if source else drawing
        result = run("ffmpeg", "-v", "error", *given, *options, "-frames:v", "1", "-update", "1", file)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_same_logo_in_another_size_or_format_is_found(self) -> None:
        brand, own = "work/assets/brand", "work/projects/wiosna/assets"
        on_white = "split[a][b];[a]drawbox=color=white:t=fill:replace=1[c];[c][b]overlay,format=yuvj420p"
        self.picture(f"{brand}/one.png", bars="100:60:120:480 220:60:380:90 220:255:260:90 220:450:380:90")
        self.picture(f"{brand}/two.png", bars="100:60:120:480 580:60:120:480 220:255:360:90")
        self.picture(f"{own}/małe logo.png", "-vf", "scale=200:-1", source=f"{brand}/one.png")
        self.picture(f"{own}/logo.jpg", "-vf", on_white, source=f"{brand}/one.png")
        self.picture(f"{own}/logo.webp", "-c:v", "libwebp", "-vf", "scale=500:-1", source=f"{brand}/one.png")
        self.write(f"{brand}/damaged.png", "not a picture")
        self.write("work/projects/wiosna/film/index.html", '<img src="../assets/ma%C5%82e%20logo.png">')
        output = self.reels("assets", "report")
        similar = output.partition("Pictures that look the same")[2].partition("Not used")[0]
        rows = [re.split(" {2,}", line) for line in similar.splitlines() if "work/" in line]
        self.assertIn("(1 group)", similar)
        self.assertEqual(
            {file: users for _, _, file, users in rows},
            {
                f"{brand}/one.png": "nobody",
                f"{own}/logo.jpg": "nobody",
                f"{own}/logo.webp": "nobody",
                f"{own}/małe logo.png": "wiosna",
            },
        )
        self.assertIn(
            f"[WARN] ffmpeg cannot read 1 of the pictures, so they were not compared: {brand}/damaged.png", output
        )


class LoopTests(LiveTestCase):
    def film(self, name: str, picture: str, sound: str = "") -> Path:
        """Make a film of 30 frames per second from ffmpeg sources."""
        film = self.root / name
        sources = [part for source in filter(None, (picture, sound)) for part in ("-f", "lavfi", "-i", source)]
        run("ffmpeg", "-v", "error", *sources, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-b:a", "192k", film)
        return film

    def numbered_film(self, name: str, frames: int, sound: str = "", fps: float = 30) -> Path:
        """Make a film with the number of each frame in shades of gray: tens in the left half, ones in the right."""
        shade = "16+20*if(lt(X,32),floor(N/10),mod(N,10))"
        picture = f"color=black:s=64x64:r={fps},geq=lum='{shade}':cb=128:cr=128,trim=end_frame={frames}"
        return self.film(name, picture, sound)

    def photo_film(self, quality: str, frames: int) -> Path:
        """Make a film of a still photo with a small title that swings once in 90 frames."""
        length = f"r=30:d={frames / 30}"
        picture = (
            f"color=0x506070:s=360x640:{length},noise=alls=100,gblur=sigma=4[photo];"
            f"color=white:s=120x20:{length}[title];[photo][title]overlay=x=120:y='300+20*sin(2*PI*t/3)'"
        )
        film = self.root / f"{quality}-{frames}.mp4"
        run("ffmpeg", "-f", "lavfi", "-i", picture, *video_arguments(30, SIZES["720p"], QUALITIES[quality]), film)
        return film

    def shown_frames(self, film: Path, source: Path | None = None) -> list[int]:
        """Read the numbers of the frames in the preview of a numbered film, or of a film made from it."""
        numbered = raw_pictures(source or film, (2, 1))
        shown = raw_pictures(film.with_name(f"{film.stem}.loop.mp4"), (2, 1))
        return [min(range(len(numbered)), key=lambda number: math.dist(numbered[number], frame)) for frame in shown]

    def test_film_with_whole_periods_passes_after_its_render(self) -> None:
        self.reels("init", "motion")
        project = self.root / "work/projects/motion"
        config = json.loads((project / "data/reel.json").read_text(encoding="utf-8"))
        motion_file = {"page": "work/projects/motion/film/index.html", "duration": 3}
        score = "work/projects/motion/film/score.py"
        self.write("work/projects/motion/data/reel.json", config | {"duration_s": 3, "loop": True})
        self.write("work/projects/motion/data/motion.json", motion_file | {"score": score})
        self.write("work/projects/motion/film/film.js", LOOP_FILM)
        self.write(score, LOOP_SCORE)
        output = self.reels("render", project, "--quality", "draft", "--size", "720p", "--workers", "2")
        self.assertIn("[OK] loop of motion.mp4, picture: smooth, sound: smooth", output)
        self.assertNotIn("[WARN]", output)

    def test_only_a_wave_that_does_not_continue_clicks(self) -> None:
        for name, hertz, line in (
            ("whole.mp4", 220, "[OK] loop of whole.mp4, picture: smooth, sound: smooth"),
            ("cut.mp4", 220.125, "[WARN] loop of cut.mp4, picture: smooth, sound: click at the join"),
        ):
            film = self.film(name, "color=blue:s=180x320:r=30:d=2", f"sine=f={hertz}:r=48000:d=2")
            self.assertIn(line, self.reels("loop", film))

    def test_calm_motion_on_a_photo_is_smooth_in_a_draft_too(self) -> None:
        for quality in ("draft", "standard"):
            with self.subTest(quality=quality):
                self.assertIn("picture: smooth,", self.reels("loop", self.photo_film(quality, 90)))
                self.assertIn("picture: small jump,", self.reels("loop", self.photo_film(quality, 85)))

    def test_change_of_a_few_levels_is_not_a_jump(self) -> None:
        for levels, result in ((3, "smooth"), (8, "clear jump")):
            shade = f"100+{levels}*gte(N,15)"
            film = self.film(f"{levels}.mp4", f"color=black:s=64x64:r=30:d=1,geq=lum='{shade}':cb=128:cr=128")
            self.assertIn(f"picture: {result},", self.reels("loop", film))

    def test_sound_that_starts_before_the_picture_is_cut_with_it(self) -> None:
        for codecs, name in ((("libvpx", "libopus"), "webm"), (("libx264", "aac"), "ts")):
            for hertz, result in ((220, "smooth"), (220.125, "click at the join")):
                film = self.root / f"{hertz}.{name}"
                sources = ("color=blue:s=64x64:r=30:d=2", f"aevalsrc='0.5*sin(2*PI*{hertz}*t)':s=48000:d=2")
                inputs = [part for source in sources for part in ("-f", "lavfi", "-i", source)]
                run("ffmpeg", *inputs, "-c:v", codecs[0], "-c:a", codecs[1], "-b:a", "192k", film)
                with self.subTest(film=film.name):
                    self.assertIn(f"sound: {result}", self.reels("loop", film))

    def test_preview_plays_the_end_and_then_the_start(self) -> None:
        sound = "aevalsrc='0.5*sin(2*PI*440*t)*lt(t,0.5)':s=48000:d=3"
        film = self.numbered_film("numbered.mp4", 90, sound)
        self.assertIn("sound: jump in loudness", self.reels("loop", film))
        self.assertEqual(self.shown_frames(film), [*range(30, 90), *range(60)])
        preview = film.with_name("numbered.loop.mp4")
        self.assertEqual({float(stream["duration"]) for stream in probe(preview).values()}, {4.0})
        self.assertAlmostEqual(sound_start(preview), 2, delta=0.005)

    def test_preview_keeps_a_frame_rate_with_a_fraction(self) -> None:
        film = self.numbered_film("slow.mp4", 75, "sine=f=440:r=48000:d=6", fps=12.5)
        self.reels("loop", film)
        self.assertEqual(self.shown_frames(film), [*range(50, 75), *range(25)])
        lengths = [float(stream["duration"]) for stream in probe(film.with_name("slow.loop.mp4")).values()]
        self.assertEqual(lengths, [4.0, 4.0])

    def test_preview_of_a_film_with_uneven_frames_keeps_its_speed(self) -> None:
        source, film = self.numbered_film("even.mp4", 90), self.root / "uneven.mp4"
        run("ffmpeg", "-i", source, "-vf", "select='lt(n,45)+mod(n,2)'", "-fps_mode", "vfr", film)
        self.reels("loop", film)
        shown = self.shown_frames(film, source)
        side = len(shown) // 2
        for index, number in enumerate(shown):
            expected = index * 60 / side + 30 if index < side else (index - side) * 60 / side
            self.assertAlmostEqual(number, expected, delta=2)

    def test_second_check_replaces_only_its_own_preview(self) -> None:
        film = self.numbered_film("twice.mp4", 30)
        self.reels("loop", film)
        self.assertIn("[OK] saved the end", self.reels("loop", film))
        own = film.replace(film.with_name("twice.loop.mp4"))
        content = own.read_bytes()
        self.assertIn(
            "is not a preview from `reels loop`", self.reels("loop", self.numbered_film("twice.mp4", 30), code=2)
        )
        self.assertEqual(own.read_bytes(), content)

    def test_film_shorter_than_two_seconds_plays_twice(self) -> None:
        film = self.numbered_film("short.mp4", 30)
        self.assertIn("sound: none", self.reels("loop", film))
        self.assertEqual(self.shown_frames(film), [*range(30), *range(30)])


class FootageTests(LiveTestCase):
    def test_repeated_frames_lower_the_recommended_fps(self) -> None:
        self.reels("init", "clip", "--content", "gaming")
        project = self.root / "work/projects/clip"
        target = project / "video/doubled.mp4"
        target.parent.mkdir(exist_ok=True)
        command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=4"]
        command += ["-r", "60", "-c:v", "libx264", "-preset", "ultrafast", str(target)]
        subprocess.run(command, check=True)
        output = self.reels("recommend", project)
        self.assertIn("doubled.mp4", output)
        self.assertIn("30 fps", output)

    def test_only_a_clip_from_a_phone_gets_notes(self) -> None:
        self.reels("init", "clip")
        project = self.root / "work/projects/clip"
        for name, kept, transfer in (
            ("steady.mp4", "1", "bt709"),
            ("phone.mov", "lt(n,120)+gt(mod(n,5),1)", "arib-std-b67"),
        ):
            filters = ("-vf", f"select='{kept}',setparams=color_trc={transfer}", "-fps_mode", "vfr")
            run(
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=1080x1920:d=8",
                *filters,
                project / "video" / name,
            )
        output = self.reels("recommend", project)
        self.assertIn("phone.mov: its frame rate changes around 25 fps, so the render converts it", output)
        self.assertIn("phone.mov is HDR, it will be converted to the normal colors of the film", output)
        self.assertNotIn("steady.mp4", output)
        self.assertRegex(output, r"fps +25 ")

    def test_damaged_clip_is_skipped_and_the_good_one_sets_the_fps(self) -> None:
        self.reels("init", "clip")
        project = self.root / "work/projects/clip"
        shutil.copytree(ROOT / "templates/project/film", project / "film", dirs_exist_ok=True)
        self.write("work/projects/clip/data/motion.json", {"page": "work/projects/clip/film/index.html", "duration": 4})
        self.write("work/projects/clip/video/broken.mp4", "not a film")
        good = project / "video/good.mp4"
        run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=2", good)
        output = self.reels("render", project, "--quality", "draft", "--workers", "1", "--to", "0.5")
        self.assertEqual(output.count("[WARN]"), 1, output)
        self.assertIn("[WARN] video/broken.mp4", output)
        self.assertIn("Settings: 24 fps (recommended)", output)
        self.assertEqual(probe(project / "out/clip.preview.mp4")["video"]["nb_frames"], "12")
        self.assertNotIn("[WARN]", self.reels("cover", project, "--at", "1", "--size", "720p"))


if __name__ == "__main__":
    unittest.main()

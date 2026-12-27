import { followTime } from './animations.js';
import { checkOptions, styleCaptions } from './caption-styles.js';
import { film } from './film.js';
import { loaded } from './loading.js';

export { captionStyles } from './caption-styles.js';
export * from './cues.js';
export * from './easing.js';
export * from './film.js';
export * from './timeline.js';

export const clamp = (v, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
export const lerp = (a, b, p) => a + (b - a) * p;

export const ease = {
  linear: (p) => p,
  in: (p) => p ** 3,
  out: (p) => 1 - (1 - p) ** 3,
  inOut: (p) => (p < 0.5 ? 4 * p ** 3 : 1 - (-2 * p + 2) ** 3 / 2),
  expoIn: (p) => (p <= 0 ? 0 : 2 ** (10 * p - 10)),
  expoOut: (p) => (p >= 1 ? 1 : 1 - 2 ** (-10 * p)),
  expoInOut: (p) => (p <= 0 ? 0 : p >= 1 ? 1 : p < 0.5 ? 2 ** (20 * p - 10) / 2 : (2 - 2 ** (-20 * p + 10)) / 2),
  backOut: (p) => 1 + 2.7 * (p - 1) ** 3 + 1.7 * (p - 1) ** 2,
};

export const tween = (t, at, duration, curve = ease.expoOut) => curve(clamp((t - at) / duration));

export function track(t, keys) {
  if (t <= keys[0][0]) return keys[0][1];
  for (let i = 1; i < keys.length; i += 1) {
    const [end, value, curve = ease.inOut] = keys[i];
    const [start, previous] = keys[i - 1];
    if (t < end) return lerp(previous, value, curve((t - start) / (end - start)));
  }
  return keys.at(-1)[1];
}

export function spring(t, at, frequency = 2.4, damping = 7) {
  const x = t - at;
  return x <= 0 ? 0 : 1 - Math.exp(-damping * x) * Math.cos(2 * Math.PI * frequency * x);
}

export const pulse = (t, at, decay = 0.12) => (t < at ? 0 : Math.exp(-(t - at) / decay));

const hash = (n) => {
  const x = Math.sin(n * 127.1) * 43758.5453;
  return x - Math.floor(x);
};

export const random = (seed) => hash(seed + 0.37);

export function wobble(t, seed = 0) {
  const i = Math.floor(t);
  const f = t - i;
  return lerp(hash(i + seed * 57), hash(i + 1 + seed * 57), f * f * (3 - 2 * f)) * 2 - 1;
}

export function el(parent, selector, html = '') {
  const [tag, ...classes] = selector.split('.');
  const node = document.createElement(tag || 'div');
  node.className = classes.join(' ');
  node.innerHTML = html;
  parent.append(node);
  return node;
}

const SVG = 'http://www.w3.org/2000/svg';

export function svg(parent, tag, attributes = {}) {
  const node = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  parent.append(node);
  return node;
}

const graphemes = new Intl.Segmenter(undefined, { granularity: 'grapheme' });

export function split(node) {
  const text = node.textContent;
  node.textContent = '';
  return Array.from(graphemes.segment(text), ({ segment: character }) => {
    const mask = el(node, 'span.mask');
    const inner = el(mask, 'span.char');
    inner.textContent = character === ' ' ? '\u00a0' : character;
    return inner;
  });
}

export function fit(node, width) {
  node.style.fontSize = '100px';
  node.style.fontSize = `${(100 * width) / node.offsetWidth}px`;
}

export function pose(node, { x = 0, y = 0, z = 0, s = 1, sx = 1, sy = 1, rx = 0, ry = 0, rz = 0, skew = 0, o, blur }) {
  node.style.transform =
    `translate3d(${x}px,${y}px,${z}px) rotateX(${rx}deg) rotateY(${ry}deg) rotateZ(${rz}deg) ` +
    `skewX(${skew}deg) scale(${s * sx},${s * sy})`;
  if (o !== undefined) node.style.opacity = o;
  if (blur !== undefined) node.style.filter = blur > 0.05 ? `blur(${blur}px)` : 'none';
}

function letterDelays(count, stagger) {
  const isList = Array.isArray(stagger);
  const delays = Array.from({ length: count }, (_, i) => (isList ? stagger[i] : i * stagger));
  if (isList && stagger.length < count) {
    throw new Error(`stagger of reveal must have a delay for each of the ${count} letters, not ${stagger.length}`);
  }
  if (!delays.every(Number.isFinite)) throw new Error('stagger of reveal must be a number of seconds or a list of them');
  return delays;
}

export function reveal(chars, t, { at, stagger = 0.02, duration = 0.5, from = 110, rotate = 0, out, outTo = -110 }) {
  const delays = letterDelays(chars.length, stagger);
  chars.forEach((node, i) => {
    const enter = tween(t, at + delays[i], duration);
    const leave = out === undefined ? 0 : tween(t, out + delays[i] * 0.5, 0.25, ease.in);
    node.style.transform = `translateY(${from * (1 - enter) + outTo * leave}%) rotate(${rotate * (1 - enter)}deg)`;
  });
}

function words(node, { start, end, text }) {
  const spoken = [];
  let at = start;
  for (const part of text.split(/(\s+)/)) {
    if (part.trim()) {
      const word = el(node, 'span.word');
      word.textContent = part;
      spoken.push({ word, from: at });
    } else {
      node.append(part);
    }
    at += ((end - start) * part.length) / text.length;
  }
  return spoken;
}

function timedWords(node, { text, words: timed }) {
  let rest = text;
  return timed.map(({ text: part, start }) => {
    const at = rest.indexOf(part);
    node.append(rest.slice(0, at));
    rest = rest.slice(at + part.length);
    const word = el(node, 'span.word');
    word.textContent = part;
    return { word, from: start };
  });
}

export function captions(parent, list, options = {}) {
  checkOptions(options);
  const blocks = list.map((caption) => {
    const node = el(parent, 'p.caption');
    return { ...caption, node, words: (caption.words?.length ? timedWords : words)(node, caption) };
  });
  const draw = styleCaptions(blocks, options);
  return (t) => {
    for (const block of blocks) {
      const shown = t >= block.start && t < block.end;
      block.node.style.display = shown ? '' : 'none';
      if (!shown) continue;
      for (const { word, from } of block.words) word.classList.toggle('spoken', t >= from);
      draw(block, t);
    }
  };
}

export { clip } from './clip.js';
export { lottie } from './lottie.js';

export function createFilm({ duration, scenes, always, ready }) {
  const moveAnimations = followTime(scenes);
  window.film = {
    ...film,
    duration,
    ready: loaded(ready),
    seek(t) {
      const active = scenes.filter((scene) => t >= scene.from && t < scene.to);
      for (const scene of scenes) scene.root.style.display = active.includes(scene) ? 'block' : 'none';
      moveAnimations(t);
      for (const scene of active) scene.update(t - scene.from, t);
      always?.(t);
      moveAnimations(t);
    },
  };
}

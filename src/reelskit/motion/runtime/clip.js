import { el } from './motion.js';

const SLACK = 1e-6;
const STYLE = '<style>:where(img.clip) { display: block; width: 100%; height: 100%; object-fit: cover }</style>';

const clips = [];
let fps = 0;
let folder = '';
let frame = -1;

function mistake(file, { at, from, duration, speed, stabilize }) {
  if (typeof file !== 'string' || !file) return 'the second value must be the path of a video file';
  if (!Number.isFinite(at)) return 'at must be a number of seconds';
  if (!Number.isFinite(from) || from < 0) return 'from must be a number of seconds, 0 or more';
  if (!(duration > 0)) return 'duration must be a number of seconds above 0';
  if (!Number.isFinite(speed) || !(speed > 0)) return 'speed must be a number above 0, for example 0.5 or 2';
  const strength = typeof stabilize === 'boolean' ? Number(stabilize) : stabilize;
  if (!Number.isFinite(strength) || strength < 0 || strength > 1) return 'stabilize must be true, false or a number from 0 to 1';
  return fps ? 'create it before the film starts, not inside update' : '';
}

function choose(item, elapsed, length) {
  const shown = elapsed >= 0 && elapsed < length;
  item.frame = frame;
  item.picture = shown ? Math.floor(elapsed) : -1;
  item.node.style.display = shown ? '' : 'none';
  if (shown) item.wanted.add(item.picture);
}

export function clip(parent, file, { at = 0, from = 0, duration = Infinity, speed = 1, stabilize = false } = {}) {
  const wrong = mistake(file, { at, from, duration, speed, stabilize });
  if (wrong) throw new Error(`clip("${file}"): ${wrong}`);
  if (!clips.length) document.head.insertAdjacentHTML('afterbegin', STYLE);
  const node = el(parent, 'img.clip');
  node.decoding = 'sync';
  node.style.display = 'none';
  const item = { node, file, from, speed, stabilize, wanted: new Set(), frame, picture: -1, loaded: -1 };
  clips.push(item);
  return (t) => {
    if (item.frame !== frame) choose(item, (t - at) * fps + SLACK, duration * fps);
  };
}

export const address = (file) => new URL(file.split('/').map(encodeURIComponent).join('/'), document.baseURI).pathname;

async function load(item, index) {
  if (item.frame !== frame || item.picture < 0 || item.picture === item.loaded) return;
  item.node.src = `${folder}/${index}/${String(item.picture).padStart(6, '0')}.jpg`;
  try {
    await item.node.decode();
  } catch {
    throw new Error(`clip("${item.file}") has no picture for this moment, so update must depend only on its time`);
  }
  item.loaded = item.picture;
}

window.filmClips = {
  start(rate) {
    fps = rate;
    return clips.length > 0;
  },
  list: () =>
    clips.map(({ file, from, speed, stabilize, wanted }) => ({
      name: `clip("${file}")`,
      path: address(file),
      from,
      speed,
      stabilize,
      pictures: [...wanted],
    })),
  open(path) {
    folder = path;
  },
  seek(t) {
    const next = Math.floor(t * fps + SLACK);
    if (next !== frame) {
      frame = next;
      if (next / fps < t) window.film.seek(next / fps);
    }
    window.film.seek(t);
  },
  draw: () => Promise.all(clips.map(load)),
};

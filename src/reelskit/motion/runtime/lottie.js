import { address } from './clip.js';
import { waitFor } from './loading.js';
import { el } from './motion.js';

const PLAYER = 'vendor/dotlottie-web';
const PARTS = 'index.js and dotlottie-player.wasm';
const PACKAGE = '@lottiefiles/dotlottie-web';
const ZIP = [0x50, 0x4b, 0x03, 0x04];
const FIELDS = ['fr', 'ip', 'op', 'layers'];
const DAMAGED = 'the file is damaged or is not a Lottie animation';
const STEPS = 100;
const STYLE = '<style>:where(canvas.lottie) { display: block; width: 100%; height: 100% }</style>';

const density = window.devicePixelRatio;
let player;

function mistake(file, { at, speed, loop }) {
  if (typeof file !== 'string' || !file) return 'the second value must be the path of a .lottie or .json file';
  if (!Number.isFinite(at)) return 'at must be a number of seconds';
  if (!Number.isFinite(speed) || !(speed > 0)) return 'speed must be a number above 0, for example 0.5 or 2';
  return typeof loop === 'boolean' ? '' : 'loop must be true or false';
}

async function startPlayer() {
  const folder = new URL(`${PLAYER}/`, document.baseURI);
  try {
    const { DotLottie } = await import(new URL('index.js', folder));
    DotLottie.setWasmUrl(new URL('dotlottie-player.wasm', folder).href);
    await DotLottie.preload();
    return DotLottie;
  } catch (error) {
    const advice = `Take ${PARTS} from the folder dist of the npm package ${PACKAGE} and put them into`;
    const place = decodeURIComponent(folder.pathname.slice(1));
    throw new Error(`the kit does not contain the player of Lottie files. ${advice} ${place} (${error.message})`);
  }
}

function parsed(text) {
  try {
    return JSON.parse(text);
  } catch {
    return {};
  }
}

function checked(text) {
  const animation = parsed(text);
  if (!FIELDS.every((name) => name in animation)) throw new Error(DAMAGED);
  const outside = animation.assets?.find(({ p, e }) => p && !e && !p.startsWith('data:'));
  if (outside) throw new Error(`it needs the separate file ${outside.p}, so export it with the pictures inside`);
  return text;
}

async function read(file) {
  const answer = await fetch(address(file));
  if (!answer.ok) throw new Error(`cannot load the file (status ${answer.status})`);
  const bytes = await answer.arrayBuffer();
  const start = new Uint8Array(bytes.slice(0, ZIP.length));
  return ZIP.every((byte, i) => start[i] === byte) ? bytes : checked(new TextDecoder().decode(bytes));
}

async function open(item) {
  player ??= startPlayer();
  const [DotLottie, data] = await Promise.all([player, read(item.file)]);
  const picture = new OffscreenCanvas(item.canvas.width, item.canvas.height);
  const movie = new DotLottie({ canvas: picture, data, autoplay: false });
  await new Promise((resolve, reject) => {
    movie.addEventListener('ready', resolve);
    movie.addEventListener('loadError', ({ error }) => reject(error));
  });
  if (!movie.isLoaded || !(movie.duration > 0)) throw new Error(DAMAGED);
  Object.assign(item, { movie, picture, frames: movie.totalFrames, rate: movie.totalFrames / movie.duration });
}

async function load(item) {
  try {
    await open(item);
  } catch (error) {
    throw new Error(`lottie("${item.file}"): ${error.message}`);
  }
}

function frameAt({ at, speed, loop, frames, rate }, t) {
  const step = Math.round(Math.max(0, t - at) * speed * rate * STEPS);
  return Math.min((loop ? step % (frames * STEPS) : step) / STEPS, frames - 1);
}

function resize({ canvas, movie, picture }) {
  const width = Math.round(canvas.offsetWidth * density);
  const height = Math.round(canvas.offsetHeight * density);
  if (!width || !height || (canvas.width === width && canvas.height === height)) return;
  for (const area of [canvas, picture]) Object.assign(area, { width, height });
  movie.resize();
}

function draw(item, t) {
  const { file, canvas, movie, picture } = item;
  if (!movie) throw new Error(`lottie("${file}") is not loaded yet. Create it before createFilm, which waits for it`);
  resize(item);
  movie.setFrame(frameAt(item, t));
  const paper = canvas.getContext('2d');
  paper.clearRect(0, 0, canvas.width, canvas.height);
  paper.drawImage(picture, 0, 0);
}

export function lottie(parent, file, { at = 0, speed = 1, loop = false } = {}) {
  const wrong = mistake(file, { at, speed, loop });
  if (wrong) throw new Error(`lottie("${file}"): ${wrong}`);
  if (!document.querySelector('canvas.lottie')) document.head.insertAdjacentHTML('afterbegin', STYLE);
  const item = { canvas: el(parent, 'canvas.lottie'), file, at, speed, loop };
  waitFor(load(item));
  return (t) => draw(item, t);
}

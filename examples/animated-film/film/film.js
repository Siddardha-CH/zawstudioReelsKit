import {
  captions,
  createFilm,
  ease,
  el,
  lerp,
  pose,
  pulse,
  random,
  reveal,
  sequence,
  split,
  spring,
  stagger,
  svg,
  tween,
  wobble,
} from 'motion';

const BEAT = 0.5;
const stage = document.getElementById('stage');
const load = (file) => fetch(`../data/${file}`).then((response) => response.json());
const { parts, end } = sequence((await load('timeline.json')).parts);

const onBeat = (t, decay) => pulse(t % BEAT, 0, decay);

function title(parent, lines) {
  const block = el(parent, 'h1.title');
  return lines.map((text) => {
    const line = el(block, 'span.line');
    line.textContent = text;
    return split(line);
  });
}

function startWithABeat() {
  const root = el(stage, 'section.scene.beat');
  const world = el(root, 'div.world');
  const rings = Array.from({ length: 4 }, () => el(world, 'div.ring'));
  const disc = el(world, 'div.disc');
  const lines = title(root, ['Start', 'with a', 'beat']);

  return {
    root,
    from: parts.beat.start,
    to: parts.beat.end,
    update(t) {
      rings.forEach((ring, i) => {
        const age = t - i * BEAT;
        pose(ring, { s: age < 0 ? 0 : 0.2 + age * 1.5, o: age < 0 ? 0 : 1 });
      });
      pose(disc, { s: 1 + onBeat(t, 0.1) * 0.5 });
      pose(world, { x: wobble(t * 2, 1) * 10, y: wobble(t * 2, 2) * 10 });
      lines.forEach((line, i) => reveal(line, t, { at: i * BEAT - 0.12, stagger: 0.02, duration: 0.4 }));
    },
  };
}

function cutOnTheBar() {
  const root = el(stage, 'section.scene.cut');
  const art = el(root, 'div.art');
  const bars = Array.from({ length: 6 }, (_, i) => {
    const bar = el(art, 'div.bar');
    bar.style.left = `${20 + i * 175}px`;
    return bar;
  });
  const lines = title(root, ['Cut on', 'the bar']);

  return {
    root,
    from: parts.cut.start,
    to: parts.cut.end,
    update(t) {
      const step = Math.floor(t / (BEAT / 2));
      const move = tween(t % (BEAT / 2), 0, BEAT / 2);
      bars.forEach((bar, i) => {
        const height = (k) => (k < 0 ? 0 : 0.18 + 0.78 * random(k * 7 + i));
        pose(bar, { sy: lerp(height(step - 1), height(step), move) });
      });
      lines.forEach((line, i) => reveal(line, t, { at: i * 0.1 - 0.05, stagger: 0.015, duration: 0.45, rotate: 12 }));
    },
  };
}

function oneIdea() {
  const root = el(stage, 'section.scene.idea');
  const dots = Array.from({ length: 12 }, () => el(root, 'div.dot'));
  const delays = stagger(dots.length, { each: 0.03 });
  const lines = title(root, ['One idea', 'per scene']);

  return {
    root,
    from: parts.idea.start,
    to: parts.idea.end,
    update(t) {
      const gather = tween(t, 0.8, 0.4, ease.expoIn);
      const hit = spring(t, 1.2, 2.6, 6);
      dots.forEach((dot, i) => {
        const x = ((i % 4) - 1.5) * 210 + wobble(t * 3, i) * 30;
        const y = (Math.floor(i / 4) - 1) * 140 + wobble(t * 3, i + 20) * 30;
        const first = i === 0;
        const s = spring(t, delays[i], 2.4, 8) * (1 - gather * 0.5) + (first ? hit * 3 : 0);
        pose(dot, { x: x * (1 - gather), y: y * (1 - gather), s: first || t < 1.2 ? s : 0 });
      });
      lines.forEach((line, i) => reveal(line, t, { at: i * 0.1 - 0.05, stagger: 0.015, duration: 0.45 }));
    },
  };
}

function keepTheEdgesFree() {
  const root = el(stage, 'section.scene.edges');
  const top = el(root, 'div.shade.top');
  const bottom = el(root, 'div.shade.bottom');
  const card = el(root, 'div.card');
  const drawing = svg(root, 'svg', { viewBox: '0 0 1080 1920', width: 1080, height: 1920, class: 'art' });
  const guides = [130, 950].map((x) => svg(drawing, 'path', { class: 'guide', d: `M${x} 0V1920` }));
  const lines = title(root, ['Keep the', 'edges', 'free']);

  return {
    root,
    from: parts.edges.start,
    to: parts.edges.end,
    update(t) {
      const close = tween(t, 0.5, 0.6);
      pose(top, { sy: close });
      pose(bottom, { sy: close });
      guides.forEach((guide, i) => {
        guide.style.opacity = tween(t, 1, 0.3);
        guide.setAttribute('transform', `translate(${(i ? 200 : -200) * (1 - tween(t, 1, 0.6))} 0)`);
      });
      const inside = spring(t, 1.5, 1.6, 6);
      pose(card, { x: lerp(-330, 0, inside), rz: lerp(-9, 0, inside), s: tween(t, 0.1, 0.5) });
      lines.forEach((line, i) => reveal(line, t, { at: i * 0.1 - 0.05, stagger: 0.015, duration: 0.45 }));
    },
  };
}

function makeYours() {
  const root = el(stage, 'section.scene.finish');
  const lines = title(root, ['Now', 'make', 'yours']);
  const command = el(root, 'div.command');
  const typed = el(command, 'span');
  const caret = el(command, 'span.caret');
  const text = 'reels init my-film';

  return {
    root,
    from: parts.finish.start,
    to: parts.finish.end,
    update(t) {
      const letters = Math.max(0, Math.floor((t - 0.75) / 0.06));
      typed.textContent = text.slice(0, letters);
      caret.style.opacity = letters < text.length || t % 0.5 < 0.25 ? 1 : 0;
      pose(command, { y: 260 * (1 - spring(t, 0.3, 1.8, 7)), o: tween(t, 0.3, 0.2) });
      lines.forEach((line, i) => reveal(line, t, { at: i * 0.12 - 0.05, stagger: 0.02, duration: 0.45, rotate: 12 }));
    },
  };
}

const scenes = [startWithABeat(), cutOnTheBar(), oneIdea(), keepTheEdgesFree(), makeYours()];
const showCaptions = captions(stage, (await load('captions.json')).captions);
const fonts = document.fonts.load("100px 'Archivo Black'");

createFilm({ duration: end, scenes, always: showCaptions, ready: fonts });

import { createFilm, ease, el, fit, pose, reveal, split, spring, tween, wobble } from 'motion';

const DURATION = 4;

function title(stage) {
  const root = el(stage, 'section.scene');
  const disc = el(root, 'div.disc');
  const text = el(root, 'h1.title', 'Your title');
  const bar = el(root, 'div.bar');
  const letters = split(text);
  fit(text, 640);

  return {
    root,
    from: 0,
    to: DURATION,
    update(t) {
      const exit = tween(t, 3.4, 0.6, ease.expoIn);
      pose(root, { x: wobble(t * 0.8, 1) * 8, y: wobble(t * 0.8, 2) * 8, s: 1 + t * 0.012 });
      pose(disc, { s: spring(t, 0) * (1 - exit), y: wobble(t, 3) * 24 });
      pose(bar, { sx: tween(t, 0.7, 0.7) * (1 - exit) });
      reveal(letters, t, { at: 0.3, stagger: 0.035, out: 3.4 });
    },
  };
}

createFilm({ duration: DURATION, scenes: [title(document.getElementById('stage'))], ready: document.fonts.ready });

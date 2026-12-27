const moved = new Set();
const skipped = new Set();

const SCROLL =
  'follows the scroll position, and a film does not scroll. ' +
  'Remove its scroll or view timeline, then it follows the film time';
const PAUSE =
  'changes between paused and running, and nothing remembers when, because the frames are drawn in any order. ' +
  'Let it run and use animation-delay, or keep it paused and move it with currentTime';

const nameOf = (animation) => animation.animationName ?? 'element.animate()';

function refuse(animation, reason) {
  const { target, pseudoElement } = animation.effect;
  const element = `<${target.localName}${target.id && ` id="${target.id}"`}>${pseudoElement ?? ''}`;
  throw new Error(`${nameOf(animation)} of ${element} ${reason}`);
}

function pausedByStyle({ animationName, effect }) {
  if (!animationName) return false;
  const style = getComputedStyle(effect.target, effect.pseudoElement);
  const states = style.animationPlayState.split(', ');
  return states[style.animationName.split(', ').lastIndexOf(animationName) % states.length] === 'paused';
}

function hold(animation, scenes, held) {
  if (held.has(animation) || animation.playState === 'paused') return;
  if (animation.timeline && !(animation.timeline instanceof DocumentTimeline)) refuse(animation, SCROLL);
  const around = scenes.filter(({ root }) => root.contains(animation.effect.target));
  held.set(animation, { start: Math.max(0, ...around.map(({ from }) => from)), runs: !pausedByStyle(animation) });
  moved.add(nameOf(animation));
}

function place(animation, elapsed) {
  const rate = animation.playbackRate;
  const origin = rate < 0 ? animation.effect.getComputedTiming().endTime : 0;
  animation.pause();
  animation.currentTime = origin + Math.round(elapsed * rate * 1e6) / 1e3;
}

const isTransition = (animation) => animation instanceof CSSTransition;

function endTransitions() {
  const running = document.getAnimations().filter((item) => isTransition(item) && item.playState !== 'paused');
  for (const transition of running) {
    skipped.add(transition.transitionProperty);
    transition.finish();
  }
  if (running.length) endTransitions();
}

export function followTime(scenes) {
  const held = new Map();
  window.filmAnimations = { list: () => ({ moved: [...moved], skipped: [...skipped] }) };
  return (t) => {
    for (const animation of document.getAnimations()) if (!isTransition(animation)) hold(animation, scenes, held);
    for (const [animation, { runs }] of held) {
      if (animation.playState === 'idle') held.delete(animation);
      else if (runs && pausedByStyle(animation)) refuse(animation, PAUSE);
    }
    for (const [animation, { start }] of held) place(animation, t - start);
    endTransitions();
  };
}

const cues = [];
let closed = false;

function mistake(at, sound, strength, unknown) {
  if (!Number.isFinite(at) || at < 0) return 'the first value must be a second of the film, 0 or more';
  if (typeof sound !== 'string' || !sound.trim()) return 'the second value must be the name of a sound';
  if (unknown.length) return `unknown option ${unknown[0]}, a cue takes only strength`;
  if (!Number.isFinite(strength) || strength <= 0 || strength > 1) return 'strength must be above 0 and at most 1';
  return closed ? 'call it while the page loads, not inside update' : '';
}

export function cue(at, sound, { strength = 1, ...others } = {}) {
  const wrong = mistake(at, sound, strength, Object.keys(others));
  if (wrong) throw new Error(`cue(${at}, '${sound}'): ${wrong}`);
  cues.push({ at, sound, strength });
}

window.filmCues = {
  list: () => cues,
  close() {
    closed = true;
  },
};

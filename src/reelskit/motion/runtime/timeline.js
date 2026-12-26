const TICKS_PER_SECOND = 1e9;

const tidy = (seconds) => Math.floor(seconds * TICKS_PER_SECOND + 0.01) / TICKS_PER_SECOND;

const NO_SPACING = { overlap: 0, gap: 0 };

const isPositive = (value) => Number.isFinite(value) && value > 0;

const isZeroOrMore = (value) => value === 0 || isPositive(value);

const isWholePositive = (value) => Number.isInteger(value) && value > 0;

const isObject = (value) => typeof value === 'object' && value !== null && !Array.isArray(value);

function readSpacing(options, owner) {
  for (const [option, value] of Object.entries(options)) {
    if (option !== 'overlap' && option !== 'gap') {
      throw new Error(`unknown option ${option} of ${owner}: a part takes overlap and gap, the sequence also takes at`);
    }
    if (!isZeroOrMore(value)) throw new Error(`the ${option} of ${owner} must be a number of 0 or more`);
  }
  return { ...NO_SPACING, ...options };
}

function readPart(part, number) {
  const [name, duration, options] = Array.isArray(part) && [2, 3].includes(part.length) ? part : [];
  if (typeof name !== 'string' || !name || (options !== undefined && !isObject(options))) {
    throw new Error(`part ${number} of the sequence must be [name, length] or [name, length, options]`);
  }
  if (!isPositive(duration)) throw new Error(`the length of ${name} must be a number above 0`);
  return { name, duration, spacing: options && readSpacing(options, name) };
}

function checkOverlap(name, overlap, duration, previous) {
  if (overlap && !previous) throw new Error(`${name} is the first part, so it cannot overlap another one`);
  if (overlap > duration) throw new Error(`the overlap of ${name} is longer than the part itself`);
  if (overlap > previous) throw new Error(`the overlap of ${name} is longer than the part before it`);
}

export function sequence(parts, { at = 0, ...common } = {}) {
  if (!Array.isArray(parts)) throw new Error('the parts of the sequence must be a list');
  if (!Number.isFinite(at)) throw new Error('at of the sequence must be a number');
  const shared = readSpacing(common, 'the sequence');
  const times = new Map();
  let previous = 0;
  let end = tidy(at);
  for (const [index, part] of parts.entries()) {
    const { name, duration, spacing = index ? shared : NO_SPACING } = readPart(part, index + 1);
    if (times.has(name)) throw new Error(`the name ${name} is used twice in the sequence, give every part its own`);
    checkOverlap(name, spacing.overlap, duration, previous);
    const start = tidy(end - spacing.overlap + spacing.gap);
    end = tidy(start + duration);
    times.set(name, { start, end, duration });
    previous = duration;
  }
  return { parts: Object.fromEntries(times), end };
}

function randomNumbers(seed) {
  let state = seed;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let mixed = Math.imul(state ^ (state >>> 15), state | 1);
    mixed ^= mixed + Math.imul(mixed ^ (mixed >>> 7), mixed | 61);
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 2 ** 32;
  };
}

function shuffledRanks(count, seed) {
  const next = randomNumbers(seed);
  const ranks = Array.from({ length: count }, (_, index) => index);
  for (let last = count - 1; last > 0; last -= 1) {
    const other = Math.floor(next() * (last + 1));
    [ranks[last], ranks[other]] = [ranks[other], ranks[last]];
  }
  return ranks;
}

function origin(from, count, [rows, columns]) {
  if (from === 'center') return [(rows - 1) / 2, (columns - 1) / 2];
  const index = { start: 0, end: count - 1 }[from] ?? from;
  if (!Number.isInteger(index) || index < 0 || index >= count) {
    throw new Error(`from of stagger must be start, end, center, random or an index from 0 to ${count - 1}`);
  }
  return [Math.floor(index / columns), index % columns];
}

function distances(count, from, grid) {
  if (!Array.isArray(grid) || grid.length !== 2 || !grid.every(isWholePositive) || grid[0] * grid[1] < count) {
    throw new Error(`grid of stagger must be [rows, columns] with a place for all ${count} elements`);
  }
  const [row, column] = origin(from, count, grid);
  return Array.from({ length: count }, (_, index) => {
    const down = Math.floor(index / grid[1]) - row;
    const right = (index % grid[1]) - column;
    return Math.sqrt(down * down + right * right);
  });
}

export function stagger(count, { each, from = 'start', grid = [1, count], seed = 0, ...unknown } = {}) {
  if (count !== 0 && !isWholePositive(count)) throw new Error('count of stagger must be a whole number of 0 or more');
  const [option] = Object.keys(unknown);
  if (option) throw new Error(`unknown option ${option} of stagger: it takes each, from, grid and seed`);
  if (!isZeroOrMore(each)) throw new Error('each of stagger must be a number of seconds, 0 or more');
  if (!Number.isInteger(seed)) throw new Error('seed of stagger must be a whole number');
  if (count === 0) return [];
  const ranks = from === 'random' ? shuffledRanks(count, seed) : distances(count, from, grid);
  const first = Math.min(...ranks);
  return ranks.map((rank) => tidy((rank - first) * each));
}

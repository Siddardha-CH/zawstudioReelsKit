const NUMBER = /^[+-]?(\d*\.)?\d+(e[+-]?\d+)?$/i;
const COMMENT = /\/\*.*?\*\//gs;
const SETTLED = 0.001;
const ROUNDING = 1e-9;

function demand(valid, message) {
  if (!valid) throw new RangeError(message);
}

const polynomial = (first, second) => {
  const c = 3 * first;
  const b = 3 * (second - first) - c;
  const a = 1 - c - b;
  return { at: (s) => ((a * s + b) * s + c) * s, slope: (s) => (3 * a * s + 2 * b) * s + c };
};

function solve({ at, slope }, target) {
  let [low, high, s] = [0, 1, target];
  for (let attempt = 0; attempt < 100; attempt += 1) {
    const miss = at(s) - target;
    if (miss === 0) break;
    if (miss < 0) low = s;
    else high = s;
    const step = s - miss / slope(s);
    const next = step >= low && step <= high ? step : (low + high) / 2;
    if (Math.abs(next - s) < 1e-10) return next;
    s = next;
  }
  return s;
}

export function bezier(x1, y1, x2, y2) {
  for (const [name, x] of Object.entries({ x1, x2 })) {
    demand(Number.isFinite(x) && x >= 0 && x <= 1, `bezier(): ${name} must be a number from 0 to 1, not ${x}`);
  }
  for (const [name, y] of Object.entries({ y1, y2 })) {
    demand(Number.isFinite(y), `bezier(): ${name} must be a number, not ${y}`);
  }
  const [x, y] = [polynomial(x1, x2), polynomial(y1, y2)];
  return (p) => (p <= 0 ? 0 : p >= 1 ? 1 : y.at(solve(x, p)));
}

export function steps(count) {
  demand(Number.isInteger(count) && count > 0, `steps(): the count must be a whole number above 0, not ${count}`);
  return (p) => Math.floor(p * count + ROUNDING) / count;
}

const isNumber = (word) => NUMBER.test(word);
const isPosition = (word) => word.endsWith('%') && isNumber(word.slice(0, -1));

function readPoints(item) {
  const words = item.trim().split(/\s+/);
  const [value, ...positions] = isPosition(words[0]) ? [words.at(-1), ...words.slice(0, -1)] : words;
  demand(
    isNumber(value) && positions.length < 3 && positions.every(isPosition),
    `linear(): '${item.trim()}' must be a number with up to two positions, for example 0.5 or 0.5 20% 40%`,
  );
  const inputs = positions.length ? positions.map((position) => Number.parseFloat(position) / 100) : [undefined];
  return inputs.map((input) => ({ input, output: Number(value) }));
}

function placePoints(points) {
  points[0].input ??= 0;
  points.at(-1).input ??= 1;
  let highest = points[0].input;
  for (const point of points.filter(({ input }) => input !== undefined)) {
    highest = Math.max(highest, point.input);
    point.input = highest;
  }
  for (let i = 1; i < points.length; i += 1) {
    if (points[i].input !== undefined) continue;
    const start = points[i - 1].input;
    const next = points.findIndex(({ input }, j) => j > i && input !== undefined);
    points[i].input = start + (points[next].input - start) / (next - i + 1);
  }
  return points;
}

export function linear(text) {
  const list = /^\s*linear\(([^()]*)\)\s*$/i.exec(typeof text === 'string' ? text.replace(COMMENT, ' ') : '');
  demand(list, `linear(): write the curve as in CSS, for example 'linear(0, 0.8 30%, 1)', not ${text}`);
  const items = list[1].split(',');
  demand(items.length > 1, `linear(): the curve needs at least two values, not ${text}`);
  const points = placePoints(items.flatMap(readPoints));
  return (p) => {
    const after = points.findIndex(({ input }) => input > p + ROUNDING);
    const end = after < 0 ? points.length - 1 : Math.max(after, 1);
    const [from, to] = [points[end - 1], points[end]];
    if (from.input === to.input) return to.output;
    return from.output + ((to.output - from.output) * (p - from.input)) / (to.input - from.input);
  };
}

function springCurve(settle, dampingRatio) {
  const swing = Math.sqrt(1 - dampingRatio ** 2);
  const decay = -Math.log(SETTLED * swing);
  const angle = (decay * swing) / dampingRatio;
  const distance = (p) => Math.exp(-decay * p) * (Math.cos(angle * p) + (dampingRatio / swing) * Math.sin(angle * p));
  return Object.assign((p) => (p <= 0 ? 0 : p >= 1 ? 1 : 1 - distance(p)), { settle });
}

export const springs = {
  soft: springCurve(1, 0.9),
  snappy: springCurve(0.5, 0.65),
  bouncy: springCurve(1.2, 0.35),
  heavy: springCurve(1.6, 0.6),
};

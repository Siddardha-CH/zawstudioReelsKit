const files = [];

export function waitFor(file) {
  files.push(file);
}

export const loaded = (ready) => Promise.resolve(ready).then(() => Promise.all(files));

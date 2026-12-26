"use strict";

const element = (id) => document.getElementById(id);
const review = JSON.parse(element("review").textContent);
const film = element("film");
const field = element("text");
const capital = review.kind[0].toUpperCase() + review.kind.slice(1);
const state = { now: { second: 0, part: null }, place: { second: 0, part: null }, notes: [], saved: true };

const draft = () => field.value.trim();

const clock = (second) => {
  const tenths = Math.floor(second * 10 + 0.001);
  return `${Math.floor(tenths / 600)}:${((tenths % 600) / 10).toFixed(1).padStart(4, "0")}`;
};

const describe = (place) =>
  clock(place.second) + (place.part === null ? "" : `, ${review.kind} ${place.part.number}`);

const make = (tag, text, className = "") => {
  const result = document.createElement(tag);
  result.textContent = text;
  if (className) {
    result.className = className;
  }
  return result;
};

const makeButton = (text, action, label = text) => {
  const button = make("button", text);
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.addEventListener("click", action);
  return button;
};

const say = (message) => {
  element("status").textContent = message;
};

const holds = (part, second) => part !== null && part.start <= second && second < part.end;

const partAt = (second) => {
  const last = review.parts[review.parts.length - 1];
  const found = review.parts.filter((part) => holds(part, second)).pop();
  return found ?? (second >= last.end && second - last.end < 0.25 ? last : null);
};

const reveal = (button) => {
  const list = element("parts");
  const [inner, outer] = [button.getBoundingClientRect(), list.getBoundingClientRect()];
  if (inner.left < outer.left || inner.right > outer.right) {
    list.scrollLeft += inner.left - outer.left - 5;
  }
  if (inner.top < outer.top || inner.bottom > outer.bottom) {
    list.scrollTop += inner.top - outer.top - 5;
  }
};

const showCurrent = () => {
  const number = state.now.part === null ? "" : String(state.now.part.number);
  for (const button of element("parts").querySelectorAll("button")) {
    if (button.dataset.number !== number) {
      button.removeAttribute("aria-current");
    } else if (!button.hasAttribute("aria-current")) {
      button.setAttribute("aria-current", "true");
      reveal(button);
    }
  }
};

const showPlace = () => {
  const moved = Math.abs(state.now.second - state.place.second) >= 0.1;
  element("place").textContent = describe(state.place);
  element("move").hidden = !(draft() && moved);
  element("move").textContent = `Move this note to ${clock(state.now.second)}`;
  showCurrent();
};

const follow = () => {
  const second = Math.round(film.currentTime * 100) / 100;
  const part = holds(state.now.part, second) ? state.now.part : partAt(second);
  state.now = { second, part };
  if (!draft()) {
    state.place = state.now;
  }
  showPlace();
};

const jump = (second, part) => {
  state.now = { second, part };
  state.place = state.now;
  film.currentTime = second;
  showPlace();
};

const choose = (part) => {
  jump(part.shown, part);
  say(draft() ? `Moved your note to ${describe(state.place)}.` : "");
};

const showNotes = () => {
  const items = state.notes.map((note) => {
    const item = document.createElement("li");
    const row = make("div", "", "row");
    const name = `the note at ${describe(note)}`;
    row.append(
      makeButton(describe(note), () => watch(note), `Show the film at ${describe(note)}`),
      makeButton("Edit", () => edit(note), `Edit ${name}`),
      makeButton("Delete", () => remove(note), `Delete ${name}`),
    );
    item.append(row, make("p", note.text));
    return item;
  });
  element("notes").replaceChildren(...items);
  element("empty").hidden = items.length > 0;
  element("notes-title").textContent = items.length ? `Notes (${items.length})` : "Notes";
};

const add = () => {
  if (!draft()) {
    field.focus();
    say("Write the note first.");
    return false;
  }
  if (state.notes.length >= review.max_notes) {
    say(`This page holds up to ${review.max_notes} notes. Save them and open the page again for more.`);
    return false;
  }
  const note = { ...state.place, text: draft() };
  state.notes = [...state.notes, note].sort((first, second) => first.second - second.second);
  state.saved = false;
  field.value = "";
  follow();
  showNotes();
  say(`Added the note at ${describe(note)}.`);
  return true;
};

const watch = (note) => {
  if (draft()) {
    film.currentTime = note.second;
  } else {
    jump(note.second, note.part);
  }
};

const edit = (note) => {
  if (draft() && !add()) {
    return;
  }
  state.notes = state.notes.filter((other) => other !== note);
  state.saved = false;
  field.value = note.text;
  jump(note.second, note.part);
  showNotes();
  field.focus();
  say(`Change the note at ${describe(note)}, then add it again.`);
};

const remove = (note) => {
  if (!window.confirm(`Delete the note at ${describe(note)}?`)) {
    return;
  }
  state.notes = state.notes.filter((other) => other !== note);
  state.saved = state.notes.length === 0;
  showNotes();
  field.focus();
  say("Deleted the note.");
};

const collect = () => {
  if (draft() && !add()) {
    return false;
  }
  if (!state.notes.length) {
    say("There are no notes yet.");
    return false;
  }
  return true;
};

const save = () => {
  if (!collect()) {
    return;
  }
  const notes = state.notes.map(({ second, part, text }) => ({
    second,
    scene: part === null ? null : part.number,
    scene_text: part === null ? "" : part.text,
    text,
  }));
  const { version, project, film: name, kind } = review;
  const content = JSON.stringify({ version, project, film: name, kind, notes }, null, 2);
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([`${content}\n`], { type: "application/json" }));
  link.download = review.file;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  state.saved = true;
  say(`Look for ${review.file} in your downloads and send it to the person who sent you this page.`);
};

const copy = async () => {
  if (!collect()) {
    return;
  }
  const notes = state.notes.map((note) => `${describe(note)}\n${note.text}`);
  try {
    await navigator.clipboard.writeText([`Notes about ${review.project}`, ...notes].join("\n\n"));
    say("Copied. Paste the notes into a message.");
  } catch {
    say("This browser does not let the page copy. Use Save notes.");
  }
};

const showParts = () => {
  element("parts-title").textContent = `${capital}s`;
  const items = review.parts.map((part) => {
    const item = document.createElement("li");
    const button = makeButton("", () => choose(part));
    button.removeAttribute("aria-label");
    button.dataset.number = part.number;
    button.append(
      make("span", `${capital} ${part.number}, ${clock(part.start)} to ${clock(part.end)}`, "time"),
      make("span", part.text, "words"),
    );
    item.append(button);
    return item;
  });
  element("parts").replaceChildren(...items);
};

const showChecks = () => {
  const good = review.checks.filter((check) => check.ok).length;
  element("checks-title").textContent = `Checks of the finished film: ${good} of ${review.checks.length} passed`;
  const items = review.checks.map((check) => {
    const item = document.createElement("li");
    const result = check.ok ? make("strong", "Passed") : make("strong", "To look at", "look");
    item.append(result, make("span", `${check.name}: ${check.result}`));
    return item;
  });
  element("checks").replaceChildren(...items);
};

const loadFilm = () => {
  const text = atob(element("film-data").textContent);
  const bytes = new Uint8Array(text.length);
  for (let index = 0; index < text.length; index += 1) {
    bytes[index] = text.charCodeAt(index);
  }
  film.src = URL.createObjectURL(new Blob([bytes], { type: "video/mp4" }));
};

film.addEventListener("timeupdate", follow);
film.addEventListener("seeking", follow);
film.addEventListener("error", () => {
  element("film-problem").hidden = false;
});
field.addEventListener("focus", () => film.pause());
field.addEventListener("input", showPlace);
field.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    add();
  }
});
element("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  if (add()) {
    field.focus();
  }
});
element("move").addEventListener("click", () => {
  state.place = state.now;
  showPlace();
  field.focus();
});
element("save").addEventListener("click", save);
element("copy").addEventListener("click", copy);
window.addEventListener("beforeunload", (event) => {
  if (!state.saved || draft()) {
    event.preventDefault();
    event.returnValue = "";
  }
});

showParts();
showChecks();
showNotes();
follow();
loadFilm();

---
name: reel-product-demo
description: >-
  Plans and builds a demo film of an app or a website: one task, at most three steps, readable screens and no private data. Use
  when the user wants an app demo, a feature walkthrough or a product tutorial, or brings screenshots or a screen recording.
---

# Product demo

Goal: the viewer sees one task done and knows how to start. Ten screens in fifteen seconds explain nothing.

A film about a whole brand and its services follows `reel-promo-film`.

## Steps

1. **Choose one task.** Finish the sentence "After this film the viewer can ...". A second task is a second film.
2. **Ask for** a sample account, the right to show the app, and the exact next action. Mark gaps as `[to be completed]`.
3. **Storyboard** (`reel-storyboard`) from the parts below. Mark every shot as a still picture or a recording, and wait for approval.
4. **Capture** with the sample account, a clean browser profile, notifications off and other programs closed.
5. **Check for private data** before a file is used in the film.
6. **Build** one scene per step (`reel-motion-design`), then run `reels check work/projects/<slug>`.
7. **Look at three moments of every step:** `reels frames work/projects/<slug> --at 4.0 5.3 5.8` for the whole screen, just before the click and just after it.
8. Show the sheet. Render after approval, then use `reel-quality-review`.

## Parts of the film

| Part | 15 s | 30 s | What the viewer sees |
|---|---|---|---|
| Problem | 0 to 2 | 0 to 4 | the trouble without the app, no logo and no menu |
| Task | 2 to 4 | 4 to 7 | the app for the first time, with the task in up to 5 words |
| Steps | 4 to 10, two of 3 s | 7 to 21, three of 4 to 5 s | one click or one entry per step |
| Result | 10 to 12 | 21 to 26 | what the user has now, not one more menu |
| Next action | 12 to 15 | 26 to 30 | one address, app name or button |

Three steps are the limit. When the task needs more, start later in the app or choose a smaller task.
Do not hide a step that costs the user something: name a sign-up, a payment or a paid plan.

## Rules for screens

- **One place.** Zoom to the smallest area that holds the click **and** the words that change after it.
- **34 px** is the smallest text to read (`reel-transitions-typography`). The zoom is the number of film pixels for one pixel of the screen,
  so it is at least `34 / text size`: 2 for 17 px text, 2.3 for 15 px text.
- **Fits.** A window 796 px wide shows `796 / zoom` pixels of the screen: a whole phone of 390 px at zoom 2, but less than a third of a page of 1280 px.
  Calculate this for the click and the words. If they do not fit, capture the page in a narrower browser window or choose another place.
- **Sharp.** A screenshot needs a [device pixel ratio](https://developer.chrome.com/docs/devtools/device-mode) as high as the zoom.
  A screen drawn in HTML is sharp at every zoom.
- **One movement at a time:** the camera, then the pointer, then the click, then the change. In a step of 3 s the camera moves
  for 0.6 s, the pointer for 0.5 s, the click comes at 1.4 s and the new state stays until the end.
- **Pointer.** 70 to 90 px at every zoom: an arrow for a computer, a round mark for a finger. A dark fill with a light edge is visible on every colour.
  It is in the window before it moves, and it stops on the lower right corner of a small button. There the tap is clear and the label stays free.
- **Before and after.** Show both states from the same camera position, at least 0.5 s before the click and 1 s after it.
- **Frame.** A plain window with round corners, without the marks of a phone brand. Its outer edge stays in the free area (`reel-safe-margins`).
- **True.** Show only what the app really does. Do not speed up or cut a wait when the film promises speed.

## Still picture or recording

| Choose | When |
|---|---|
| still picture | the step is one click with a state before and a state after |
| still picture | the zoom is higher than the pixel ratio of the recording, so the text would be soft |
| still picture | private data cannot be replaced in the app: one picture can be redrawn, hundreds of frames cannot |
| still picture | the screen loads slowly, or it will change soon and the film must be easy to update |
| recording | the movement is the message: a drag, a drawing, a map, a game or an animation of the app |
| recording | the film proves a speed, in one take and in real time |

When both fit, choose the still picture. A recording also needs a sample account, and at most 5 s per step.

## Private data

Look for it in every screenshot and recording, also outside the planned zoom, because the camera passes over it:

- **People:** names, user names, faces, avatars, initials, signatures, e-mail addresses, phone numbers, birth dates.
- **Messages:** notifications, chats, mail subjects, calendar entries, contacts, autofill and search suggestions.
- **Browser:** open tabs, bookmarks, history, profile picture, extensions, internal addresses, addresses with tokens or session numbers.
- **Secrets:** passwords, one-time codes, QR codes, API keys, `.env` files, terminal history, developer tools.
- **Computer:** file paths with a user name, desktop icons, recent files, names of the computer, Wi-Fi and phone operator, serial numbers.
- **Customers:** names and logos, orders, invoices, account, card and tax numbers, support tickets, health data.
- **Places and time:** map positions, home and delivery addresses, routes, IP addresses, dates that show when somebody is away.
- **Business:** prices under contract, discounts, revenue, salaries, features that are not public, code names.
- **Sound and files:** names said aloud, message sounds, file names, the location saved inside a photo.

How to check:

1. **Replace the data in the app and capture again.** Use invented names and addresses at `example.com`, a
   [domain reserved for examples](https://www.iana.org/help/example-domains).
2. **Step through the whole recording, not only the first frame.** A notification can last half a second. This saves one sheet for each second:

   ```sh
   ffmpeg -i work/projects/<slug>/video/<file> -vf "fps=10,scale=640:-2,tile=2x5" work/projects/<slug>/out/check-%03d.png
   ```

   For an upright recording use `scale=360:-2,tile=5x2`. Open a doubtful moment in full size.
   Something shorter than 0.1 s can be missing on these sheets. To see every frame of second 12, put `-ss 12 -t 1` before `-i` and use `scale=320:-2,tile=6x5` without `fps=10`.
3. **Cut or record again** when you find something. A solid box is the last choice and must cover every frame. Blur and mosaic can leave text readable.
4. **Check the finished MP4** with the same command, then delete the sheets, because they hold the same data.

An agent sends a picture that it opens to its AI service. Ask the user before you open a screen that may hold real data.

## Building a screen

The kit has no ready device frame, pointer or zoom to the cursor. Build a `div` with `overflow: hidden` as the window, the screen inside it
with `position: absolute` and `transform-origin: 0 0`, and the pointer above the screen:

```js
import { clamp, pose, track } from 'motion';

const WINDOW = { w: 796, h: 740 };

export function look(screen, t, keys) {
  const at = (name) => track(t, keys.map((key) => [key.t, key[name]]));
  const s = at('s');
  const place = (centre, size, view) => clamp(view / 2 - centre * s, view - size * s, 0);
  const x = place(at('x'), screen.offsetWidth, WINDOW.w);
  const y = place(at('y'), screen.offsetHeight, WINDOW.h);
  pose(screen, { x, y, s });
  return (px, py) => [x + px * s, y + py * s];
}
```

- `keys` holds `{ t, x, y, s }`: the time, the point of the screen in the middle of the window, and the zoom. Start with `s: WINDOW.w / 390` for a whole phone.
- The returned function turns a point of the screen into a place in the window. Give it to `pose` for the pointer. Then the pointer follows the screen and keeps its size.
- Do not guess the point of a button drawn in HTML. Read it from `offsetLeft`, `offsetTop`, `offsetWidth` and `offsetHeight`.
- A `<video>` element does not follow the time of the film and stays on one picture. Cut the recording into numbered pictures at the fps of the film,
  load all of them before `createFilm`, and draw number `Math.floor(local * fps + 0.01)` on a canvas.

## Example storyboard

An example with an invented app, DemoLeaf, that reminds people to water their plants. 15 seconds, all shots are still pictures drawn in HTML.

| Time | Shot | On-screen text | Sound |
|---|---|---|---|
| 0:00–0:02 | a plant hangs its leaves | "Forgot to water it again?" | low hit on the first frame |
| 0:02–0:04 | the app slides in with a list of three plants, user Sam Sample | "One plant, one reminder" | whoosh, the beat starts |
| 0:04–0:07 | zoom to the row "Fern, no reminder", a tap, the row turns green | "1. Pick a plant" | click on the tap |
| 0:07–0:10 | zoom to the days and the line below, a tap on "Thu", "No reminder" becomes "Every Thursday" | "2. Choose a day" | click on the tap |
| 0:10–0:12 | a message slides in: "Water the fern" | "Now it remembers" | bell |
| 0:12–0:15 | the plant stands up again, the address below the text | "Try it: demoleaf.example" | last chord |

## Done when

- Somebody who does not know the app can say, without sound, what it does and what to do next.
- Every step has a frame before and after the click, and all text to read has at least 34 px.
- Every second of each recording and of the finished film was checked for private data, and the user confirmed it.

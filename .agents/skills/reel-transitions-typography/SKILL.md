---
name: reel-transitions-typography
description: >-
  Chooses scene transitions and animates typography: match cut, fly-through a letter, whip, masks, letter by letter, counters.
  Use when the user asks for better transitions, smooth cuts or kinetic text, or when scenes look like separate slides.
---

# Transitions and typography

Goal: one continuous story. The end of a scene is the beginning of the next.

## Choosing a transition

| Situation | Transition | How |
|---|---|---|
| same thought, new example | hard cut on the beat | no effect, shared direction of movement |
| going deeper into the topic | fly through a letter or window | scale grows with `expoIn`, the next scene waits inside |
| similar shape in both scenes | match cut | same position and size on both sides of the cut |
| change of topic | whip (fast turn or slide) | exit with `ease.in`, entrance with `expoOut` in the same direction |
| revealing a result | mask (`clip-path`) | the edge of the mask leads the eye to the new element |
| drop or finale | flash and impact | `pulse` of 0.07 s, only 2 to 4 times per film |

## Steps

1. List the scene pairs and name what joins them: shape, direction, color or sound. No link means the scenes are split badly.
2. Choose one main transition for the film and at most two supporting ones.
3. Put the middle of the transition exactly on the beat. The whoosh starts before the cut and ends on it.
4. Text: one key word per hit, with `fit(node, 820)` for the full width of the safe area.
5. Bring letters in from a mask with `split` and `reveal`, `stagger` 0.015 to 0.03 s. Long sentences enter by words, not letters.
6. Look at three frames of every cut: 0.1 s before, on the cut and 0.1 s after.

## Rules

- Two typefaces at most, only from the brand. Build hierarchy with scale: a heading at least 3 times larger than its caption.
- The smallest readable text is 34 px at a width of 1080 px.
- After the entrance, text stands still for at least 0.4 s or drifts very slowly. Do not rotate sentences meant to be read.
- Count up only to numbers that are true and have a source. End on the full value, on the beat.
- After a render with flashes, a strobe or very fast cuts, run `reels flashing <file>`: more than three flashes in one second can be dangerous, and a film that passes is still not medically tested.
- Remove effects without meaning. A good cut needs no decoration.

---
name: reel-hook-pacing
description: >-
  Designs the hook and editing rhythm of a reel: the first 2 seconds, beat grid, shot lengths, drop and loop. Use when the
  user says the film is boring, slow or does not grab attention, or asks for a hook, dynamic editing or cuts to the music.
---

# Hook and pacing

Goal: the viewer understands the topic within 2 seconds and keeps getting new reasons to stay.

## Steps

1. **Write the promise in 3 to 6 words.** That is the hook. A logo, a greeting or "about us" is not.
   `reel-hook-writer` prepares three openings to choose from.
2. **Choose the tempo before the picture.** A beat is `60 / BPM` seconds and a bar is 4 beats. At 120 BPM a beat takes 0.5 s and a bar 2 s.
3. **Draw the grid.** Every cut and every text hit lands on a beat or half a beat:

   | Time | Picture | Motion | Sound | Why it is here |
   |---|---|---|---|---|

4. **Shape the energy:** hook (0 to 2 s), tension (2 to 4 s), drop and proof (middle), a breath, and a finale with one call to action.
5. **Set shot lengths:** hook 0.5 to 0.75 s, proof 1.5 to 2 s, the key scene up to 4 s, call to action 2 to 4 s.
6. **Change something inside each shot** every 0.5 to 1 s: a new element, camera move, scale or color.
7. **Close the loop.** The last frame matches the first in color or motion. With `"loop": true` in `reel.json` each full render checks this, and `reels loop <folder>` checks a finished film.
8. **Check readability:** about 0.3 s per word and at least 0.5 s for a single word.

## Rules

- The first frame is already a full picture. No black, no slow fade in.
- Contrast matters more than speed. After three fast shots, give one calmer shot.
- One shot carries one thought.
- Show instead of telling: build a website on screen rather than saying "we make websites".
- Do not promise reach or results. Take numbers only from a source the owner provided.

## Done when

- Without sound, 2 seconds are enough to say what the film is about.
- No shot stands still for more than a second.
- Every cut has a time from the grid.

Next: `reel-sound-design` for music on the same grid, then `reel-motion-design` for the picture.

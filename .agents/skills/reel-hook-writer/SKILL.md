---
name: reel-hook-writer
description: >-
  Writes ten opening lines of different kinds for a reel, compares them with the brief and prepares the best three for a
  person to choose, in Polish or English. Use when the user asks for a first line, opening ideas, a stronger hook text or
  several hooks to choose from.
---

# Opening lines

Goal: a person chooses between three honest openings instead of getting the first idea. This skill finds the words,
`reel-hook-pacing` sets their rhythm.

## Input

Read `work/projects/<slug>/brief.md`, or start with `reel-brief` when there is none.

| You need | Line in `brief.md` | When it is missing |
|---|---|---|
| promise | `Main idea in one sentence` | ask and wait |
| audience and what they know already | add `- Audience:` | ask and wait |
| proof: numbers, quotes and results with a source | add `- Proof:` | ask once, go on without it |

A source says who counted or said it, and when. The owner's word is enough for opening hours, not for results.

## Steps

1. **Fix the promise.** Finish the sentence "After this film the viewer..." and plan the payoff: the second and the picture that fulfil it.
2. **List the facts** from the brief with their sources. Openings use nothing else.
3. **Write ten openings** in the language of the audience, one of each kind, with the first picture next to each. When a kind has
   no proof, write `no proof:` and what is missing, and add another line of a kind that needs none.
4. **Strike out** every line that breaks a rule or takes too long to read.
5. **Score** the others, with a short reason for each number.
6. **Choose three** with the highest sums, of three kinds and with three different first pictures. At equal sums take the shorter
   reading time. When fewer than three are left, write new lines and keep the rules.
7. **Prepare the first three seconds** of each and let a person decide.

## Ten kinds

The film in these examples is invented: how to clean a bicycle chain. Take the kinds, not the sentences.

| Kind | English | Polish | Proof it needs |
|---|---|---|---|
| question | Is your chain squeaking again? | Łańcuch znowu skrzypi? | none |
| instruction | Check your chain before you ride | Sprawdź łańcuch przed jazdą | none |
| address | For everyone who rides in winter | Dla każdego, kto jeździ zimą | none |
| demonstration | Watch this rag turn black | Zobacz, co zostaje na szmatce | the real process, filmed or drawn |
| result | Same chain, one cleaning later | Ten sam łańcuch po czyszczeniu | a true picture of the result |
| contrast | Dirty left, clean right | Po lewej brud, po prawej blask | both sides, shown in the same way |
| mistake | Stop oiling a dirty chain | Nie oliw brudnego łańcucha | who says so, and the reason |
| myth | More oil does not help | Więcej oleju wcale nie pomaga | a source that disproves it |
| number | A clean chain in four steps | Cztery kroki do czystego łańcucha | the number with its source |
| story | My chain snapped in the rain | Łańcuch pękł mi w deszczu | a true event and its owner's consent |

## Length

- **3 to 6 words, read within 2 s**, as in `reel-hook-pacing`. The reading time is the larger of 0.3 s per word and all characters
  with spaces divided by 20, or by 17 in Polish. `reels captions` uses the same limits from `src/reelskit/standards.py`. So a line
  has at most 40 characters in English and 34 in Polish.
- **At most three lines** on the screen. About 13 characters fill the safe width in the type of `examples/text-film`.
- **Write Polish, do not translate.** Take the form of address (ty, Państwo) from the brief, avoid past forms that guess the
  gender of the viewer, and never break a line after "w", "z", "i" or "o".

## Score

| Criterion | 0 | 1 | 2 |
|---|---|---|---|
| clear | the topic is a guess | clear with the first picture | the words alone name the topic |
| for this viewer | fits everybody | fits the audience | names a moment they know |
| own | fits any film | fits other films of this owner | fits only this film |
| picture | text on a background | a picture of the topic | an action that works without the words |
| payoff | the film only says it | the film shows a part | one picture shows all of it |

The sum sorts the lines. It is not a forecast of views.

## First three seconds

Write rows in the format of `reel-storyboard` for each of the three, with the payoff as the last row:

| Time | Shot | On-screen text | Sound |
|---|---|---|---|
| 0:00–0:02 | oil runs down a black chain, a hand takes the bottle away | "Stop oiling a dirty chain" | one drop, then a low hit |
| 0:02–0:03 | first step to the payoff: a rag closes around the chain | none | the music enters on the beat |
| 0:14–0:17 | payoff: the wiped chain turns, the black rag lies next to it | "Clean first, then oil" | the chain runs quietly |

The words are there from 0:00 and work without sound. A voice says the same words: read them aloud with a clock and end before 0:03.

## A person decides

Show the ten lines with their scores, the three tables, the footage that is still missing and your recommendation with a reason.
Ask which one to use and wait. The highest sum is not a decision. When the person changes a word, check the line again.

Save the rows of the chosen opening in `brief.md`, in the scene table below the answers. Start that table when there is none. The
line stands word for word in the **first row, column `On-screen text`**. In a text film it is later the `text` of the first scene
in `data/film.json`.

## Rules

- **Never invent numbers, quotes, clients or results**, also when the user asks for it. Say which source is missing and offer the
  closest opening that needs none. A quote stays word for word. A line in the first person is a quote or a story too.
- **Ask for proof exactly:** "Who counted the 90%, and when?". A line with `[to be completed]` is never one of the three.
- **Keep the promise** in the film, at the planned second, with the thing itself and not something similar.
- **No clickbait:** no hidden topic, no false hurry, no "you won't believe" or "nie uwierzysz". After the film the viewer must agree
  that the first line was true.
- This skill renders and publishes nothing.

Next: `reel-hook-pacing` for the time grid, then `reel-storyboard` for the other scenes.

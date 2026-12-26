# What stays and what goes

Silence, filler words and coughs are cut by `bin/vae cut`. The numbers are in `settings.json`, and so are the filler words, a list for each language. Put only sounds there that are never a word in that language: "um" is a word in German. `bin/vae look` lists the sentences that were said twice. These rules are for the cuts that need judgment.

- Said twice: keep the last complete take. Keep an earlier one only if it is clearly better, and say so.
- `look` finds only repeats with the same words. The same point in other words is also a repeat. Keep the stronger one.
- Not every repeat is a mistake. A sentence that comes back as a summary stays.
- Cut at the end of a sentence or a clause, never inside a phrase. Read the words on both sides of the cut together.
- Talk about the recording itself goes ("let me start again", "is this on?").
- Start with the first sentence that means something to the viewer.
- A pause that is there on purpose stays, for example while the viewer reads the screen. Write it into `cuts` with `"keep": true`: `{"start": 30, "end": 34, "keep": true, "why": "time to read"}`. The same brings back a word that was cut by mistake.
- When you are not sure whether something is a mistake, keep it and tell the person.

---
name: learn-from-edit
description: Turn the corrections from one edit into rules, so the next edit does not repeat the mistake. Use after a review, or when the user says "remember this", "save this as a rule" or "do not do that again".
---

# Learn from an edit

1. Collect the corrections: `edits/NAME/markers.json`, and what the person said in this chat.
2. For each one, find the cause. Which rule was missing, wrong or ignored?
3. Choose the place where the fix works by itself:

   | The correction is about | It goes into |
   | --- | --- |
   | a number: pause length, loudness, camera size and place, colors, filler words | `rules/settings.json` |
   | taste: which take, when to show the face, when a diagram helps | one line in `rules/cut.md`, `rules/layout.md` or `rules/graphics.md` |
   | a step that was skipped | `.claude/skills/edit-video/SKILL.md` |
   | a command that did the wrong thing | the code in `editor/`, with a test in `tests/` that fails without the fix |

4. Write a rule that would have prevented the mistake in any video, not only in this one. Say when it applies. If an old rule says the opposite, replace it.
5. Show the person the list: the correction in their words, then the change. Write only what they agree to.
6. After a change to a number or to code, run `bin/vae cut` on the last edit again and check that the correction is now right by itself. After a change to code, also run `uv run python -m unittest discover -s tests`.

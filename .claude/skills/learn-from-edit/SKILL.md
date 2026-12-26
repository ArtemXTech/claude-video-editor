---
name: learn-from-edit
description: Turn the corrections from one edit into rules, so the next edit does not repeat the mistake. Use after a review, or when the user says "remember this", "save this as a rule" or "do not do that again".
---

# Learn from an edit

1. Collect the corrections: `edits/NAME/comments.json`, and what the person said in this chat. `comments.json` holds the comments from the review page, and the notes from Resolve after `bin/vae resolve markers NAME`. Read the replies too: where the first repair was still wrong, there is most to learn.
2. For each one, find the cause. Which rule was missing, wrong or ignored? One correction for one video only is not a rule.
3. Choose the place where the fix works by itself:

   | The correction is about | It goes into |
   | --- | --- |
   | a number: pause length, loudness, size and place of the camera, zoom, colors, music level, filler words | `rules/settings.json` |
   | taste | one line in the file of that part: `rules/cut.md`, `layout.md`, `motion.md`, `graphics.md`, `hook.md`, `chapters.md`, `broll.md` or `sound.md`. For all of them: `style.md` |
   | a step that was skipped | `.claude/skills/edit-video/SKILL.md` |
   | a command that did the wrong thing | the code in `editor/`, with a test in `tests/` that fails without the fix |

4. Write a rule that would have prevented the mistake in any video, not only in this one. Say when it applies. If an old rule says the opposite, replace it.
5. Ask. Nothing goes into `rules/` without a yes.
   - The review page is open: put the question under the comment it comes from. The person can change the words there. A yes writes the rule at once.
     ```sh
     bin/vae comments NAME --rule 3 "The screen stands still for 8 seconds: a drawing takes its place." --into graphics.md
     bin/vae comments NAME --set 4 cut.longest_pause 0.3
     ```
   - Otherwise show the list in this chat: the correction in the person's words, then the change. Write only what they agree to.
6. After a change to a number or to code, run `bin/vae cut NAME` and `bin/vae make NAME` on the last edit again and check that the correction is now right by itself. After a change to code, also run `uv run python -m unittest discover -s tests`.

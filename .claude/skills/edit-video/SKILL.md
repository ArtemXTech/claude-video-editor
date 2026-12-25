---
name: edit-video
description: Edit a screen and camera recording into a DaVinci Resolve timeline. Use when the user says "edit this video", "edit this recording" or gives you a recording.
---

# Edit a video

Read every file in `rules/` first. They win over your own taste.

## 1. Start

1. Run `bin/vae doctor`. If something needed is missing, tell the person the command it prints and stop.
2. Start the edit. Pick a short name.
   - separate files: `bin/vae new NAME --screen FILE --camera FILE [--voice FILE]`
   - a Cap recording: `bin/vae new NAME --cap FOLDER.cap`
   If the files did not start at the same moment, pass `--camera-late` or `--voice-late` in seconds.
3. Run `bin/vae transcribe NAME`, then read all of `edits/NAME/transcript.md`. The numbers are seconds in the recording.

## 2. Decide what goes

Write the cuts into `edits/NAME/edit.json`. All times are seconds in the recording, never in the edit.

```json
{
  "cuts":     [{"start": 12.4, "end": 19.0, "why": "first try, said again at 19.2"}],
  "layouts":  [{"start": 60, "end": 75, "layout": "camera"}],
  "graphics": [{"at": 80, "seconds": 7, "title": "How it works", "steps": ["Record", "Cut", "Review"], "full": true}],
  "chapters": [{"at": 0, "title": "What this is"}, {"at": 58, "title": "The idea"}]
}
```

Look for sentences that were started again, the same point made twice, and talk that was not meant for the viewer. Follow `rules/cut.md`. Silence, filler words and coughs go by themselves.

Run `bin/vae cut NAME`. On FAIL, a spoken word is clipped: read the line, fix `edit.json` or the settings, and run it again. Look up every CHECK line in the transcript.

Then read the edit as the viewer hears it: go through the transcript, skip what `cut.json` removed, and check that each sentence next to a cut is whole.

## 3. Picture

- Layouts: follow `rules/layout.md`. A stretch without an entry uses `default_layout`.
- Look at the screen before you place a diagram. Take one still every 10 seconds:
  `ffmpeg -i edits/NAME/media/screen.mp4 -vf "fps=1/10,scale=960:-2" edits/NAME/still-%03d.jpg`
  Where the screen does not change while the person explains something, `rules/graphics.md` says what to do.
- Words in a diagram come from the transcript, not from you.
- Your own film (for example a HyperFrames render) works too: put it in `edits/NAME/media/` and write `{"at": 80, "file": "mine.mov"}`.

## 4. Build and check

```sh
bin/vae graphics NAME
bin/vae timeline NAME
bin/vae preview NAME
```

Check `edits/NAME/preview.mp4` before you show it. Take stills at each layout change and in the middle of each diagram, and look at them. Is anything covered that the viewer must read? Is a diagram there when its words are spoken?

## 5. Hand over

- With DaVinci Resolve Studio open: ask the person to save their open project, because this switches to another one. Then run `bin/vae resolve build NAME`. It must end with PASS.
- With free DaVinci Resolve: tell the person to make a new project, set its timeline frame rate to `fps` from `rules/settings.json`, choose File > Import > Timeline and open `edits/NAME/timeline.otio`. If clips are offline, they relink them to `edits/NAME/media`. The camera arrives in full size on track 2, and track 2 is empty where the layout hides it. They set its size once, then use Paste Attributes for the other camera clips.

Tell the person: how long the recording was and how long the edit is, what you cut besides silence and why, and what you are unsure about. Then ask them to watch it and press M in Resolve wherever something is wrong, with a note.

## 6. Corrections

1. `bin/vae resolve markers NAME` reads the notes. `recording_second` is the time to use in `edit.json`.
2. One note often names a mistake that happens in other places too. Look for all of them.
3. Change `edit.json`, then run `cut`, `graphics`, `timeline` and `resolve build` again. This makes a new timeline version. Work the person did by hand in the old version is not carried over, so ask before you rebuild if they changed something themselves.
4. When the person is happy, use the `learn-from-edit` skill.

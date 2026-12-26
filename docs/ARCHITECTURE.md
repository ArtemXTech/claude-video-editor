# The architecture

![You record screen, camera, voice, mouse, computer sound and phone. Claude puts them on one clock, finds the words, looks and cuts. It decides in edit.json with your rules. Motion, diagrams, hook, chapters, B-roll and sound are drawn. Timeline, preview and check. You review, and your notes become rules.](architecture.svg)

This is the system from [the film](https://youtu.be/6XkozJ4tLzA?t=331). You can build your own from it, or use this one.

## Four ideas carry it

1. **The words come first.** Everything hangs on what is said and when. So the words are found, the cut is made, and then the cut is locked. If somebody changes the cut later, every later step stops and says which command to run.
2. **Claude decides, small programs do.** Claude reads the transcript and looks at stills. It writes its decisions into one file, `edit.json`. Plain programs turn that file into pictures and sound. The same file gives the same video every time.
3. **Everything stays editable.** Each part is its own clip on its own track. Take a zoom away, and the plain screen is under it.
4. **A correction is made once.** It goes into `rules/`. The next edit, and the next model, start with it.

## One edit is one folder

```
edits/my-video/
  project.json     what was recorded, on one clock
  words.json       every word with its start and end
  edit.json        every decision. The only file Claude writes by hand
  cut.json         the frames that stay
  layers/          what each step puts on the timeline
  media/           recordings and everything that was drawn
  timeline.otio    the timeline for DaVinci Resolve
  preview.mp4      the edit as a small video
```

Times in `edit.json` are seconds of the recording. They stay right when the cut changes. The programs work out where each one lands in the edit.

## The steps

| Step | Reads | Makes |
| --- | --- | --- |
| `new` | your files | screen and camera with a constant frame rate, clean voice, all of one length |
| `transcribe` | the voice | words with times, from ElevenLabs Scribe or Whisper on your Mac, in the language you chose |
| `look` | screen, words | stills, stretches where the screen stands still, sentences said twice |
| `cut` | voice, words, `edit.json` | the frames that stay. PASS only if no word was lost |
| `motion` | mouse, `edit.json` | the mouse, zooms, highlights, covers, round corners |
| `graphics`, `chapters`, `hook`, `broll` | words, `edit.json` | diagrams, chapter cards, the opening, films over the screen |
| `sound` | all of the above | effects on the first frame of what appears, music, the sound of the computer |
| `timeline` | all layers | the timeline file with up to 13 tracks |
| `preview`, `check` | the timeline | a video to watch, and PASS or FAIL for length, black frames, loudness, silence and lost words |

`bin/vae make` runs everything from `motion` to `check`. Four of the drawing steps do not need each other, so they run at the same time. What did not change is not drawn again.

## The tracks

| | From bottom to top |
| --- | --- |
| Picture | Screen, Cursor, Zoom, B-roll, Camera, Frame, Diagrams, Chapters, Hook |
| Sound | Voice, System, Sounds, Music |

The voice is cut from the same frames as the picture. At 48,000 samples and 30 frames a second, a frame is exactly 1,600 samples, so picture and sound cannot drift apart.

**Frame** is a plate in the color of the background with two round windows and a shadow. It lies over screen and camera. That gives round corners in every version of Resolve, without an effect that only one version has.

## Add your own step

1. Write `editor/mystep.py` with a function `run(name)`. It puts its files into `media/` and calls `layers.write(folder, "mystep", items)`. An item says which track, which file, from which frame, how many frames.
2. Add the step to `USES` in `editor/layers.py`, with the parts of `edit.json` it reads, and to `STEPS` in `editor/make.py`.
3. Add its command in `editor/__main__.py`.

The timeline, the preview and Resolve then know it. How the connection to Resolve works is in [RESOLVE.md](RESOLVE.md).

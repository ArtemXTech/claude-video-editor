---
name: edit-video
description: Edit a whole video from one instruction, from the raw recordings to a DaVinci Resolve timeline and a preview. Use when the user says "edit this video", "edit this video using my system", "edit this recording", or gives you recordings.
---

# Edit a video

One instruction starts this. Do the whole job and come back with a finished first edit. The person may be away, so decide by the rules, write down what you were unsure about, and tell them at the end.

Stop and ask only for these:

- a recording is missing, or you cannot tell which file is which
- `bin/vae doctor` says FAIL and you cannot repair it
- something would leave this computer or cost money, such as Auphonic or Scribe, and the person has not set it up

Use only `bin/vae` and your tools for reading and writing files. The person may be away, and Claude Code stops and asks before every other program.

Read every file in `rules/` first. They win over your own taste. Keep a list of the eight steps below and tick them off.

## 1. The material

1. Run `bin/vae doctor`.
2. `bin/vae files FOLDER` lists every file with its length and makes a still of each. Look at the stills. Read "sound only" and "no sound" as well.

   | It is | when |
   | --- | --- |
   | screen | wide, shows apps |
   | camera | shows the person, about as long as the screen |
   | voice | sound only, about as long as the screen |
   | system sound | sound only, silent most of the time |
   | mouse data | a `.json` file |
   | an extra recording | the person speaks in it, but it was recorded at another time, for example with a phone |
   | B-roll | nobody speaks. `bin/vae library FILE` copies it into the library |

3. Start the edit. Pick a short name. Leave out what does not exist.
   ```sh
   bin/vae new NAME --screen FILE --camera FILE --voice FILE --system FILE --cursor FILE --extra FILE
   bin/vae new NAME --cap FOLDER.cap --extra FILE
   ```
4. A CHECK line about the start of a file means picture and voice do not fit. Start again under a new name, with the number it names, for example `--camera-late 0.8`. Go on with the new one, and tell the person at the end that the first one can go.
5. A noisy extra recording, or the person said it is noisy: `bin/vae voice NAME --strong TAKE`. `new` printed the name of the take.

## 2. Understand it

1. `bin/vae transcribe NAME`, then read all of `edits/NAME/transcript.md`. The numbers are seconds of the recording. If the text makes no sense, or a CHECK line says that words repeat, the speech model does not know the language of the person. `bin/vae doctor` shows which language is set. Another one is set with `bin/vae transcribe-setup whisper --language CODE`, for example `de`. This may download a model of about 470 MB, so ask first.
2. `bin/vae look NAME`, then open every sheet of stills. You now know what is on the screen when, where it stands still (STILL), and what was said twice (TWICE). Write down every private thing you see: names, addresses, messages, keys, numbers.
3. Say to yourself in three sentences: what the viewer gets, which parts the story has, and where each extra recording belongs.

## 3. Cut, then lock it

Write `cuts`, `inserts` and `system_sound` into `edits/NAME/edit.json`, by `rules/cut.md`. All times are seconds of the recording, never of the edit.

```json
{"cuts":    [{"start": 12.4, "end": 19.0, "why": "first try, said again at 19.2"}],
 "inserts": [{"start": 1210.0, "end": 1222.5, "at": 84.2}]}
```

An insert is a part of an extra recording: `start` and `end` lie inside it, `at` is the place in the main recording where it goes. Silence and filler words go by themselves.

Run `bin/vae cut NAME`. On FAIL a spoken word is clipped: repair it and run it again. Look up every CHECK line. Then read the transcript without the removed parts, as the viewer hears it. Is each sentence next to a cut whole?

**From here on the cut is locked.** Everything else hangs on it. If you change it later, run `cut` and `make` again.

## 4. Decide what the viewer sees and hears

`examples/edit.json` shows every part once. Decide in this order:

| Part | How to find the moment | Rules |
| --- | --- | --- |
| `covers` | every private thing on your list, from the second before it appears until it is gone. In doubt, cover it | `motion.md` |
| `chapters` | where a new question of the viewer starts | `chapters.md` |
| `layouts` | the normal one is `side`. Full camera for the promise, a warning, a personal story, the close | `layout.md` |
| `graphics` | every STILL stretch in which something is explained gets a full diagram. Then the few places where a relation is hard to follow | `graphics.md` |
| `zooms`, `highlights` | the words point to a small thing on the screen. `bin/vae motion NAME --suggest` proposes zooms from the clicks. Take only the good ones | `motion.md` |
| `broll` | the words speak about something that is not on the screen. See what there is: `bin/vae library` | `broll.md` |
| `hook` | last, because it shows the best moments of all the others | `hook.md` |
| `sounds`, `music` | effects and music come by themselves. Write only what is missing or too much | `sound.md` |

Words in a diagram or on a card come from the transcript, not from you.

A video longer than 5 minutes: let two helpers (subagents) work at the same time, now that the cut is locked. One chooses the diagrams, one writes the hook. Give each the transcript, the sheets of stills and its rules file. Each returns only its part of `edit.json`. You put the parts in, so that one hand writes the file.

## 5. Build it

```sh
bin/vae make NAME
```

It draws everything, some of it at the same time, and builds the timeline and the preview. For a long video, run it in the background. On FAIL, read the line, repair `edit.json`, run it again. It goes on where it stopped.

## 6. Check it yourself, before anybody else sees it

```sh
bin/vae stills NAME
bin/vae stills NAME --at 12.5 75 131
```

The first one makes sheets with a still every 3 seconds. Look at every sheet. The second one makes single, larger stills. Take one in the middle of each diagram, card and zoom. The seconds here are those of the edit.

- [ ] `make` ended with PASS, and there is an answer to every ADVICE line
- [ ] the first sentence is a promise, and the hook shows proof
- [ ] the face can be seen, except where a rule says otherwise
- [ ] nothing covers what the viewer has to read
- [ ] each diagram is there when its words are spoken, and its words are spelled right
- [ ] no still screen for longer than 8 seconds without a drawing while something is explained
- [ ] each extra recording is where the story talks about it
- [ ] nothing private can be read: not on the screen, in a zoom, on a card of the hook, in B-roll
- [ ] no sentence starts or ends in the middle
- [ ] the last frame is the end of a thought

Repair what you find, run `make` again, and look again.

## 7. Ask for the review

1. With DaVinci Resolve Studio open: ask the person to save their open project, because this switches to another one. Then `bin/vae resolve build NAME`. It must end with PASS.
   With free Resolve: `bin/vae timeline NAME --free`, then tell them the three steps under "The free version" in `docs/RESOLVE.md`. Without Resolve, the preview is enough.
2. Open the review page in the background, because it runs until they are done: `bin/vae review NAME`. Give them the address it prints. They stop where something is wrong, draw a circle or pick words, and write or speak.
3. Tell them in a few lines: how long the recording was and how long the edit is, what you cut besides silence and why, how many diagrams, zooms and chapters there are, what you covered, and what you are unsure about. `bin/vae report NAME` has the times. Say that you cannot promise to have seen every private thing.

## 8. Corrections

1. `bin/vae comments NAME` lists the open comments. Each has the second of the recording to use in `edit.json`, the words around it, what lies there, and a still to look at. A circle on the screen comes as a `box` that fits `covers` and `highlights`. Notes the person left in Resolve join this list with `bin/vae resolve markers NAME`.
2. One comment often names a mistake that happens in other places too. Look for all of them.
3. Change `edit.json`, then run `bin/vae cut NAME` and `bin/vae make NAME`. Only what changed is drawn again. The person can go on watching the old version meanwhile.
4. Look at the new preview at that second yourself. Only when it is right: `bin/vae comments NAME --fixed 3 "The camera is away while you show this."` The page then shows before and after, and the person ticks it or sends it back. A question or a no: `--answer 3 "text"`.
5. For Resolve, run `bin/vae resolve build NAME` again. This makes a new timeline version. Work the person did by hand in the old version is not carried over, so ask before you rebuild if they changed something themselves.
6. When everything is ticked, use the `learn-from-edit` skill. That is how the next video starts better.
7. The finished video comes from Resolve, or from `bin/vae preview NAME --full`. `edits/NAME/chapters.txt` has the chapters for the description. Publishing is the person's own click.

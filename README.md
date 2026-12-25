# Claude Video Editor

Give Claude Code your camera and screen recording, and get an edit you can open and change in DaVinci Resolve.

**Please read first:** this is the first version. It cuts, lays out camera and screen, builds the timeline and learns from your corrections. Zooms, the cursor, animation, sound and a review page come next, into this repository. The timelines have not been tested in a real DaVinci Resolve yet.

[![A frame from the video: a timeline made with my own, bigger setup](docs/timeline.jpg)](https://youtu.be/6XkozJ4tLzA)

[Watch the video](https://youtu.be/6XkozJ4tLzA): one instruction, a whole YouTube video. The picture and the video show my own, bigger setup.

## How it works

![Your recording, words with times, cut, layouts and diagrams, timeline in Resolve, your notes, rules, the next edit, and back to the start](docs/how-it-works.svg)

## What it does

1. Cuts silence, filler words, coughs and repeated takes. It checks that every other word in the transcript is still there.
2. Places the screen, the camera and your voice on separate tracks, with the camera layouts you choose.
3. Draws simple diagrams while you explain something.
4. Reads the notes you leave in Resolve and corrects the edit.
5. Saves your corrections as rules in `rules/`, so the next edit starts with them.

## What you need

- A Mac with Apple silicon
- [Claude Code](https://claude.com/claude-code)
- DaVinci Resolve. The video uses **Studio 21** (paid), where Claude builds the timeline for you. In the free version you import the timeline file yourself, and Claude cannot read your notes.
- A screen recording, a camera recording and a microphone. It can also read a [Cap](https://cap.so) recording made in Studio mode.

## Install

**The easy way.** Make a new, empty folder, open [Claude Code](https://claude.com/claude-code) in it and paste this:

> Install the editor from https://github.com/ArtemXTech/claude-video-editor and make the test edit.

Claude installs what is missing and shows you the finished test edit. It asks before it runs a command. If your Mac has no [Homebrew](https://brew.sh) yet, Claude gives you one line to paste into the Terminal app, because that step needs your Mac password. Plan for a download of more than 500 MB.

(Claude: your steps are in [CLAUDE.md](CLAUDE.md) under "Install and test edit". A Mac without Homebrew often has no git either, so start with Homebrew there.)

Then close Claude Code and open it again in the new folder `claude-video-editor`. That is where you edit.

**By hand.** The same steps in the Terminal app:

1. Install [Homebrew](https://brew.sh) if you do not have it, and run the "Next steps" it prints at the end. Then install the tools:
   ```sh
   brew install ffmpeg uv whisper-cpp
   ```
2. Get this folder and go into it:
   ```sh
   git clone https://github.com/ArtemXTech/claude-video-editor.git
   cd claude-video-editor
   ```
3. Set up the transcript. This downloads a speech model of about 470 MB, which then runs on your Mac:
   ```sh
   bin/vae transcribe-setup whisper
   ```
4. Only for Resolve Studio: open Resolve and set Preferences > System > General > External scripting using to **Local**.
5. Check it:
   ```sh
   bin/vae doctor
   ```

## Your first edit

Try it with a made-up 10 second recording first. Every command prints what it wrote.

```sh
sh examples/make-recording.sh edits/_recording
bin/vae new first --screen edits/_recording/screen.mp4 --camera edits/_recording/camera.mp4
bin/vae transcribe first
bin/vae cut first
bin/vae timeline first
bin/vae preview first
```

Open `edits/first/preview.mp4`. The silence and the "um" are gone.

Now open the timeline in Resolve. This is the part that is not tested in a real Resolve yet. Save the project you have open first, because the Studio command switches to another project.

- **Studio:** `bin/vae resolve build first`
- **Free version:** make a new project and set its timeline frame rate to 30 in File > Project Settings. Then choose File > Import > Timeline and open `edits/first/timeline.otio`. If the clips say "Media Offline", relink them to the folder `edits/first/media`. Where the layout hides the camera, track 2 is empty. Set the size of the camera on track 2 once and paste it to the other camera clips.

With your own recording, let Claude do it. Run `claude` in this folder and write:

> Edit this video. The screen is ~/Movies/screen.mp4 and the camera is ~/Movies/camera.mp4.

Claude asks before it runs a command. Read it, then allow it.

Watch the result in Resolve. Where something is wrong, press **M** twice and write a note. Then tell Claude:

> Read my notes, fix them, and save what you learned as rules.

## Make it yours

`rules/` is how the edit looks and feels. `settings.json` has the numbers: pause length, camera size, colors, filler words. The other files have the taste, in plain sentences. Change them, or let Claude change them after a review.

## What it can't do yet

- It does not finish a video alone. In the film I still had to correct the first edit, and you will too.
- The film shows more than this first version has. Zooms, the cursor, the animated hook, chapter cards, rounded camera corners, sound effects, music and a review page come next. Until then you can place your own animation with `"file"` in `edit.json`.
- The commands that talk to Resolve Studio have only been tested against a stand-in, never in a real Resolve. If one fails, try to import `timeline.otio` by hand. That way is not tested in Resolve either.
- A correction builds a new timeline version. Changes you made by hand in the old one do not move over.
- Whisper sometimes mishears a word or misses an "um", and then that "um" stays in. ElevenLabs Scribe, a paid service, does better. To use it, set `ELEVENLABS_API_KEY` and run `bin/vae transcribe-setup scribe`. Your voice recording is then sent to ElevenLabs.
- It does not look for private things on your screen. Check that yourself before you publish.
- Tested on macOS only.

## License

[MIT](LICENSE). The tools it calls have their own licenses: see [THIRD_PARTY.md](THIRD_PARTY.md).

# Claude Video Editor

Give Claude Code your recordings and one instruction. You get an edited video, and a timeline you can change in DaVinci Resolve.

> Edit this video using my system. The files are in ~/Movies/my-video.

![Six moments of one edit: hook with a marked caption, the screen in the hook, a chapter card, a diagram beside the face, a zoom on a click with a covered address, a highlight](docs/example.jpg)

This is the complete system from the film [I Gave Claude One Instruction to Edit My Whole YouTube Video](https://youtu.be/6XkozJ4tLzA): cut, zooms, mouse, diagrams, chapter cards, hook, B-roll, clean voice, sound effects, music, timeline, review. [Every part, with its moment in the film](#every-part-of-the-film). You can use and change the editor under the [MIT license](LICENSE).

**Please read first:** nobody has opened these timelines in a real DaVinci Resolve yet. See [What is not tested](#what-is-not-tested). The finished video (`preview --full`) does not need Resolve.

## Install

Make a new, empty folder, open [Claude Code](https://claude.com/claude-code) in it and paste this one sentence:

> Install the editor from https://github.com/ArtemXTech/claude-video-editor and make the test edit.

Claude asks which language you speak in your videos, installs what is missing and shows you a finished test edit. It asks before it runs a command. Then close Claude Code and open it again in the new folder `claude-video-editor`. That is where you edit.

You need a Mac with Apple silicon and room for a download of more than 500 MB. If your Mac has no [Homebrew](https://brew.sh) yet, Claude gives you one line to paste into the Terminal app, because that step asks for your Mac password.

(Claude: your steps are in [CLAUDE.md](CLAUDE.md) under "Install and test edit". A Mac without Homebrew often has no git either, so start with Homebrew there.)

<details>
<summary>Install by hand</summary>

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
   You don't speak English in your videos? Name your language, for example German: `bin/vae transcribe-setup whisper --language de`. The English model does not notice another language. It writes invented words.
4. Only for Resolve Studio: open Resolve and set Preferences > System > General > External scripting using to **Local**.
5. Check it:
   ```sh
   bin/vae doctor
   ```

</details>

## Your first edit

Open Claude Code in this folder and write:

> Edit this video using my system. The files are in ~/Movies/my-video.

Claude looks at the files, cuts, chooses the layouts, writes the hook and the chapters, places diagrams, zooms and sounds, builds the timeline, checks its own work and asks for your review. When you trust this folder, [the project permissions](.claude/settings.json) allow Claude Code to run `bin/vae` and edit files in `edits/` and `library/`. Stay for the first run. Claude may still ask about access to your recordings, missing files or paid services.

**What to record:** the screen and your voice. Better: also a camera. It reads every file FFmpeg can read, and a [Cap](https://cap.so) recording made in Studio mode, which brings the mouse with it.

**How long it takes:** Claude needed 7 minutes for a made-up recording of 41 seconds, and asked nothing. The edit in the film took about 2.5 hours. Paid through the API it would have cost about $67 ([16:12](https://youtu.be/6XkozJ4tLzA?t=972)). Yours depends on the length.

Both examples use an English computer voice. If you set another language, switch to English with `bin/vae transcribe-setup whisper` for these examples, then run your original setup command again before editing your recordings. Each new model needs a separate download.

**No recording yet?** Try it with a made-up one of 10 seconds. The silence and the "um" are gone afterwards. Open `edits/first/preview.mp4`:

```sh
sh examples/make-recording.sh edits/_recording
bin/vae new first --screen edits/_recording/screen.mp4 --camera edits/_recording/camera.mp4
bin/vae transcribe first
bin/vae cut first
bin/vae timeline first
bin/vae preview first
```

**Everything once.** A made-up recording of 20 seconds, with a mouse, a phone film and B-roll, becomes an edit that uses every part of the system. This is the edit in the picture at the top. Its decisions are in [examples/edit.json](examples/edit.json):

```sh
sh examples/make-recording.sh edits/_complete complete
bin/vae new second --screen edits/_complete/screen.mp4 --camera edits/_complete/camera.mp4 --voice edits/_complete/voice.wav \
  --system edits/_complete/system.wav --cursor edits/_complete/mouse.json --extra edits/_complete/phone.mp4
cp edits/_complete/walk.mp4 edits/second/media/ && cp examples/edit.json edits/second/edit.json
bin/vae transcribe second && bin/vae look second && bin/vae cut second && bin/vae make second
```

For a 1920×1080 video, run `bin/vae preview second --full` and open `edits/second/final.mp4`. For the free version of Resolve, run `bin/vae timeline second --free` and import `edits/second/timeline-free.otio`. Both files were built with this example. The exact duration depends on the voice and transcript.

## Say what is wrong

Claude opens a review page on your computer. Stop where something is wrong, draw a circle or pick words, and write or speak. Or press **M** twice in Resolve and write a note. Then tell Claude:

> Read my comments, fix them, and save what you learned as rules.

The first edit is not perfect. In the film I still had to correct it, and you will too. The second one starts with your corrections.

## How it works

![You record screen, camera, voice, mouse, computer sound and phone. Claude finds the words, looks and cuts. It decides with your rules. Motion, diagrams, hook, chapters, B-roll and sound are drawn. Timeline, preview and check. You review, and your notes become rules.](docs/architecture.svg)

Claude decides, small programs do. Claude reads the words, looks at stills and writes its decisions into one file, `edit.json`. The programs turn that file into pictures and sound, each part on its own track. [The architecture](docs/ARCHITECTURE.md) explains every step, for people who want to build their own ([13:05](https://youtu.be/6XkozJ4tLzA?t=785) in the film).

**Make it yours.** `rules/` is how the edit looks and feels. `settings.json` has the numbers: pause length, camera place, colors, zoom, music level. The other files have the taste, in plain sentences, for example [style.md](rules/style.md). Change them, or let Claude change them after a review. `library/` is for films and photos you use again and again.

**What leaves your computer.** The programs here send nothing out, unless you set up a paid service. Claude Code itself sends what it reads to Anthropic: the transcript, the stills it looks at and your comments.

## Every part of the film

| In the film | | Here |
| --- | --- | --- |
| [0:05](https://youtu.be/6XkozJ4tLzA?t=5) | One instruction, and the whole job runs | the skill `edit-video` |
| [1:18](https://youtu.be/6XkozJ4tLzA?t=78) | Screen, camera, microphone, computer sound and mouse as separate files | `new` |
| [1:50](https://youtu.be/6XkozJ4tLzA?t=110) | A phone recording with its own voice, placed where the story needs it | `new --extra`, `inserts` |
| [5:47](https://youtu.be/6XkozJ4tLzA?t=347) | Everything on one clock, so nothing drifts | `new` |
| [6:14](https://youtu.be/6XkozJ4tLzA?t=374) | Clean voice, noise out, one loudness. Auphonic if you want | `voice` |
| [6:28](https://youtu.be/6XkozJ4tLzA?t=388) | Every word with its time, from Scribe or a local Whisper | `transcribe` |
| [5:08](https://youtu.be/6XkozJ4tLzA?t=308) | Finds what was said twice, and where the screen stands still | `look` |
| [7:02](https://youtu.be/6XkozJ4tLzA?t=422) | Cuts silence and filler words, and checks that no word is lost | `cut` |
| [8:25](https://youtu.be/6XkozJ4tLzA?t=505) | The cut is locked before anything is built on it | every step checks it |
| [5:56](https://youtu.be/6XkozJ4tLzA?t=356) | The mouse as its own track, large and smooth, with clicks | `motion` |
| [9:12](https://youtu.be/6XkozJ4tLzA?t=552) | Camera and screen always at the same place, round corners, shadow | layout `side` |
| [9:25](https://youtu.be/6XkozJ4tLzA?t=565) | Zooms and highlights | `motion` |
| [10:48](https://youtu.be/6XkozJ4tLzA?t=648) | Blur or a box over private things | `covers` |
| [9:31](https://youtu.be/6XkozJ4tLzA?t=571) | Diagrams that build up on the spoken word | `graphics` |
| [18:10](https://youtu.be/6XkozJ4tLzA?t=1090) | A full diagram where the screen stands still, and the face stays | `look`, `graphics` |
| [9:46](https://youtu.be/6XkozJ4tLzA?t=586) | Chapter cards, and the name of the chapter at the top left | `chapters` |
| [16:26](https://youtu.be/6XkozJ4tLzA?t=986) | The animated hook, with captions that follow the voice | `hook` |
| [10:02](https://youtu.be/6XkozJ4tLzA?t=602) | B-roll, and a library of it for all your videos | `broll`, `library` |
| [11:01](https://youtu.be/6XkozJ4tLzA?t=661) | Sound effects and music, lower under the voice | `sound` |
| [11:43](https://youtu.be/6XkozJ4tLzA?t=703) | Every part on its own track, all of it can be changed | `timeline` |
| [14:06](https://youtu.be/6XkozJ4tLzA?t=846) | The timeline in DaVinci Resolve | `resolve build`, not tested in a real Resolve yet |
| [12:15](https://youtu.be/6XkozJ4tLzA?t=735) | See the edit without a long render | `preview` |
| [13:42](https://youtu.be/6XkozJ4tLzA?t=822) | The time each step took | `report` |
| [23:16](https://youtu.be/6XkozJ4tLzA?t=1396) | Diagrams and hook at the same time | `make` |
| [18:28](https://youtu.be/6XkozJ4tLzA?t=1108) | Your notes with M in Resolve, or on a review page without Resolve | `resolve markers`, `review` |
| [21:46](https://youtu.be/6XkozJ4tLzA?t=1306) | Corrections become rules for the next video | the skill `learn-from-edit` |

## DaVinci Resolve

[docs/RESOLVE.md](docs/RESOLVE.md) says what works in the free version and in Studio, and how your notes are read. This editor talks to Resolve by itself. If you also want to change a timeline by talking, Resolve Studio 21.1 has an MCP server built in, and there is the community project from the film ([13:09](https://youtu.be/6XkozJ4tLzA?t=789)): [davinci-resolve-mcp](https://github.com/samuelgursky/davinci-resolve-mcp) (MIT).

[![A frame from the film: the finished timeline in DaVinci Resolve](docs/timeline.jpg)](https://youtu.be/6XkozJ4tLzA?t=846)

This is the timeline from the film. The system in the film built it, not this version.

## What it can't do

- It works in languages with spaces between the words. Chinese, Japanese and Thai do not work yet. Filler words are known for English, German, Spanish and French. For others, Claude adds a list to `settings.json`.
- It does not find private things by itself. Claude looks at stills and covers what it sees, but it can miss something. Look yourself before you publish.
- A correction builds a new timeline version. Changes you made by hand in the old one do not move over.
- Zooms, transitions and round corners come as drawn clips. You change them in `edit.json`, not with handles in Resolve.
- Whisper sometimes mishears a word or misses an "um", and then that "um" stays in. ElevenLabs Scribe, a paid service, does better. To use it, set `ELEVENLABS_API_KEY` and run `bin/vae transcribe-setup scribe`. Your voice recordings and spoken comments are then sent to ElevenLabs. `bin/vae voice NAME --with auphonic` sends the voice to Auphonic, with your own key.
- My own pictures and my B-roll library are not in here. You start with a plain style and make it yours.
- It does not upload to YouTube.

## What is not tested

- **A real DaVinci Resolve.** The commands were tested with a stand-in, and OpenTimelineIO reads the timeline files. If `resolve build` fails, import `timeline-free.otio` by hand ([how](docs/RESOLVE.md#the-free-version)), or use `bin/vae preview NAME --full` for a finished video.
- **Other languages than English and German.** For German, the transcript and the cut were tested with one computer voice.
- **A long video with this version.** It was tested with short, made-up recordings and computer voices.
- **How the sound feels.** Loudness, noise and music level were measured. Listen before you publish.
- **Another system than macOS.**
- **Auphonic with a real account.** It was tested with a stand-in.

## License

[MIT](LICENSE). The tools it calls have their own licenses: see [THIRD_PARTY.md](THIRD_PARTY.md).

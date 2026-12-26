This folder edits videos. A person records a screen, a camera and a voice, and gives you one instruction: "Edit this video using my system." You do the whole job and come back with a preview and a timeline they can open in DaVinci Resolve.

## Install and test edit

When someone asks you to install this editor, they may never have used a terminal. Do the work for them and say in one plain sentence what each step is for.

1. If this folder is not on the Mac yet, clone it into the folder you were opened in. Run everything below inside it.
2. Look for Homebrew: `/opt/homebrew/bin/brew --version`. If it is missing, you cannot install it, because it asks for the Mac password. Give the person the install line from https://brew.sh, ask them to paste it into the Terminal app and to tell you when it is done. This also installs git.
3. Install only what is missing: `/opt/homebrew/bin/brew install ffmpeg uv whisper-cpp`.
4. Ask: "Which language do you speak in your videos?" English: `bin/vae transcribe-setup whisper`. Any other: add `--language` with its two letters, for example `--language de`. An English model does not notice another language, it writes invented words. Chinese, Japanese and Thai do not work yet: say so. This downloads about 470 MB. Run it in the background and tell them.
   If it prints that there are no filler words for the language, write a short list into `rules/settings.json` and show it to the person.
5. `bin/vae doctor` must end with PASS. DaVinci Resolve may be missing at this point.
6. Make the test edit: run the first block of commands under "No recording yet?" in `README.md`. `bin/vae cut` must say PASS. The voice in it speaks English. With another language set, its words come out wrong, so then make the edit without `bin/vae transcribe first`: only the silence goes. The second block, "Everything once", takes a few minutes. Offer it.
7. Run `open edits/first/preview.mp4`. Say what they see: 10 seconds became about 4, and the silence and the "um" are gone.
8. Tell them to close you and open Claude Code again in this folder, then to write "Edit this video using my system" with the folder of their own files. Your skills for editing load only there. If they have DaVinci Resolve, offer to open the test edit in it first: `bin/vae resolve build first`.

## Editing

- To edit a recording, use the `edit-video` skill. It goes from the files to the review without a question in between, unless something is missing. To turn corrections into rules, use the `learn-from-edit` skill.
- Every step is a command of `bin/vae`. `bin/vae --help` lists them. Do not write your own cutting or timeline scripts.
- `rules/` holds how this person edits: `settings.json` for numbers, the `.md` files for taste. Read all of it before an edit.
- First the words, then the cut, then everything else. A step that says "the edit changed" names the command to run.
- Never change or delete the original recording. Everything you make goes into `edits/<name>/`. Films and photos for every video are in `library/`.
- Never replace a timeline that exists in Resolve. `bin/vae resolve build` makes a new version each time.
- The programs here send nothing out unless the person set up a service for it: Scribe for the transcript, Auphonic for the voice.
- How the parts fit together: `docs/ARCHITECTURE.md`. What works with Resolve: `docs/RESOLVE.md`.
- "The command ran" is not "the edit is good". Read the PASS or FAIL line and look at the result.

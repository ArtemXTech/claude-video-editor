This folder edits videos. A person records a screen and a camera; you turn that into a timeline they can open in DaVinci Resolve.

## Install and test edit

When someone asks you to install this editor, they may never have used a terminal. Do the work for them and say in one plain sentence what each step is for.

1. If this folder is not on the Mac yet, clone it into the folder you were opened in. Run everything below inside it.
2. Look for Homebrew: `/opt/homebrew/bin/brew --version`. If it is missing, you cannot install it, because it asks for the Mac password. Give the person the install line from https://brew.sh, ask them to paste it into the Terminal app and to tell you when it is done. This also installs git.
3. Install only what is missing: `/opt/homebrew/bin/brew install ffmpeg uv whisper-cpp`.
4. `bin/vae transcribe-setup whisper` downloads about 470 MB. Run it in the background and tell them.
5. `bin/vae doctor` must end with PASS. DaVinci Resolve may be missing at this point.
6. Make the test edit: run the block of commands under "Your first edit" in `README.md`. `bin/vae cut` must say PASS.
7. Run `open edits/first/preview.mp4`. Say what they see: 10 seconds became about 4, and the silence and the "um" are gone.
8. Tell them to close you and open Claude Code again in this folder, then to write "Edit this video" with their own files. Your skills for editing load only there. If they have DaVinci Resolve, offer to open the test edit in it first: see "Your first edit".

## Editing

- To edit a recording, use the `edit-video` skill. To turn corrections into rules, use the `learn-from-edit` skill.
- Every step is a command of `bin/vae`. `bin/vae --help` lists them. Do not write your own cutting or timeline scripts.
- `rules/` holds how this person edits: `settings.json` for numbers, the `.md` files for taste. Read all of it before an edit.
- Never change or delete the original recording. Everything you make goes into `edits/<name>/`.
- Never replace a timeline that exists in Resolve. `bin/vae resolve build` makes a new version each time.
- "The command ran" is not "the edit is good". Read the PASS or FAIL line and look at the result.

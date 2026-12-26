# The hook

The first 10 to 45 seconds: what the viewer gets, and proof that it is real. `bin/vae hook` draws it from `hook` in `edit.json`.

- Start with the promise, spoken to the camera: look `talk`. No greeting, no channel name.
- Change the look when a new thought starts, on its first word. A look stays for 2 to 6 seconds. Come back to the face often.
- `card` shows the real result on the screen. Take the moment (`from`) at which it can be seen best, not the moment of speaking.
- `cards` is for a list of 2 to 4 things. `steps` is for a way from one thing to the next: 2 to 4 boxes. The words on them are words that are spoken, then they appear on time.
- `square` is for a sentence that needs no picture.
- `mark` puts a marker behind the most important words. Once or twice in a hook, not more.
- Nothing private on a card. Covers from `edit.json` hold here too.
- End the hook where the video itself starts. The picture then glides into the next layout, or the first chapter card takes over. A card less than a second after the hook starts under the last frames of the hook to prevent a flash of the normal layout.

Short of time? Leave `scenes` out and choose a ready `style`:

| style | for |
| --- | --- |
| `face` | a story or an opinion: the face, in two places |
| `screen` | a demo: face and screen take turns |
| `drawing` | an idea: face, then the drawing in `steps`, then face |

The person asks for more than this, for example flying screens or 3D? Then make the film with [HyperFrames](https://github.com/heygen-com/hyperframes) (Apache-2.0, a separate tool, not in this folder). Export 1920x1080 with the frame rate of the edit and without sound, put the file into `media/` of the edit or into `library/`, and name it: `"hook": {"start": 0, "end": 45, "file": "my-hook.mp4"}`. A single animation for the middle of the video goes into `media/` and into `graphics`: `{"at": 80, "file": "mine.mov"}`.

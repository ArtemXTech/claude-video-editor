# The connection to DaVinci Resolve

| | Free version | Studio |
| --- | --- | --- |
| The timeline | `bin/vae timeline NAME --free`, then you import `timeline-free.otio` | `bin/vae resolve build NAME` |
| Screen, mouse, zoom, B-roll, camera, frame | one track, put together already | a track for each |
| Diagrams, chapters, hook, voice, computer sound, effects, music | a track for each | a track for each |
| Notes with M | use the review page: `bin/vae review NAME` | `bin/vae resolve markers NAME` |
| Render | in Resolve | in Resolve, or `bin/vae resolve render NAME` |

**Not tested in a real Resolve yet.** The commands were tested with a stand-in that reads the same file, and [OpenTimelineIO](https://opentimeline.io) reads the timeline file. If something is wrong in your Resolve, please open an issue with the text the command printed.

## The free version

A timeline file carries clips and times, but not the size and place of a picture. In the free version no program can set those. So `--free` puts everything that has a place into one film, cut like the edit. On top of it, the diagrams, chapter cards and the hook stay clips of their own, and so do all sounds.

1. Make a new project. In File > Project Settings, set the timeline frame rate to `fps` from `rules/settings.json` (30).
2. Choose File > Import > Timeline and open `edits/NAME/timeline-free.otio`.
3. If the clips say "Media Offline", relink them to `edits/NAME/media`.

## Allow Studio once

In Resolve Studio: Preferences > System > General > External scripting using > **Local**. Resolve must be open.

The free version does not let programs outside of it in. Since version 21.1 (September 2026) it also has no Python scripting inside.

## What `resolve build` does

1. It opens the Resolve project with the name of the edit, or makes a new one. **Save the project you have open first**, because Resolve switches.
2. It imports the timeline file as a new timeline: `my-video v1`, next time `v2`, and so on. An older version is never touched. Your work by hand stays in the old version, but it does not move over to the new one.
3. It sets the size, place and crop of every screen, mouse, zoom, B-roll and camera clip. The numbers are the same as in the preview.
4. It puts a blue marker at each chapter.
5. It reads everything back and compares it with the plan: number of clips, first frame, length, missing media, sizes. Then it says PASS or FAIL.

## Your notes

Press M twice on a clip or on the timeline and write what is wrong. `bin/vae resolve markers NAME` reads both kinds of markers and finds the second of the recording for each. Then tell Claude: "Read my notes and fix them."

## What the supported scripting interface can do

This editor uses only the interface that Blackmagic documents. The document is on your Mac in `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/README.txt`.

It can open and make projects, import media and timeline files, set the size, place and crop of a clip, read and write markers, and render. It has no call for keyframes on a clip. That is why a zoom comes as a drawn clip on its own track, and not as a movement you can bend in Resolve.

Up to version 21.0 a script cannot move or trim a clip that lies on the timeline. The newest versions seem to have calls for that. We have not tried them. This editor works the same way in all versions: a correction makes a new timeline version.

## With a Resolve MCP server

An MCP server lets Claude talk to Resolve directly: "make this clip 10 % smaller", "delete the music under chapter 2". You do not need one for this editor. It is good for small changes after `resolve build`, when you do not want a new version.

| Server | From | For | License |
| --- | --- | --- | --- |
| Built into Resolve Studio 21.1 and later: File > Setup AI Assistants | Blackmagic Design | Studio | part of Resolve |
| [samuelgursky/davinci-resolve-mcp](https://github.com/samuelgursky/davinci-resolve-mcp), the community project from the film | Samuel Gursky | Studio, and a limited way for the free version up to 21.0 | MIT |

Checked on December 25, 2026, from what is written about them. We did not run them, and nothing here installs them. Read what a server may do before you install it: it has the same access to your Mac as you.

If Claude has one, it works like this:

1. `bin/vae resolve build NAME` makes the timeline. The server does not replace this step.
2. Small changes go through the server, on the newest version. Ask Claude to copy the timeline first.
3. If a change should also be there in the next version, it belongs into `edit.json`. If it should be there in every video, it belongs into `rules/`.

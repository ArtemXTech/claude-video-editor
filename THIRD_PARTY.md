# Other people's work

This repository contains no code, fonts, icons, pictures, music or sounds from others. The icons, the mouse, the sound effects and the music are made by the code in `editor/`. It calls these tools, which you install yourself:

| Tool | Used for | License |
| --- | --- | --- |
| [FFmpeg](https://ffmpeg.org/legal.html) | reading and writing media | LGPL or GPL, depending on the build |
| [uv](https://github.com/astral-sh/uv) | installing the Python packages | MIT or Apache-2.0 |
| [NumPy](https://numpy.org) | measuring the voice, making the effects, the music and the mix | BSD 3-Clause and others |
| [Pillow](https://python-pillow.github.io) | drawing | MIT-CMU |
| [whisper.cpp](https://github.com/ggml-org/whisper.cpp) and the Whisper models | transcript | MIT |
| [ElevenLabs Scribe](https://elevenlabs.io) (optional) | transcript | paid service, their terms |
| [Auphonic](https://auphonic.com) (optional) | cleaning the voice | paid service, their terms |
| DaVinci Resolve (optional) | the timeline | Blackmagic Design's terms |

`docs/timeline.jpg` is a frame of the author's film and shows the window of DaVinci Resolve.

The timeline file uses the format of [OpenTimelineIO](https://opentimeline.io) (Apache-2.0, not included; two optional tests use it). Everything that is drawn uses a font that is on your Mac.

The editor can read the recordings of [Cap](https://cap.so), and contains no code of it. Cap has its own license. The documents name other projects that are not in here and not needed: [HyperFrames](https://github.com/heygen-com/hyperframes) (Apache-2.0), and a Resolve MCP server (MIT) in [docs/RESOLVE.md](docs/RESOLVE.md).

DaVinci Resolve is a trademark of Blackmagic Design. Claude is a trademark of Anthropic. This project belongs to neither of them.

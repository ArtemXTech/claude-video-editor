# Voice, sound effects and music

`settings.json` has the levels under `sound`, and `voice_lufs`. The voice always wins.

## Voice

- Every recording is cleaned when the edit starts. `bin/vae new` says which one has a lot of noise. For that one run `bin/vae voice NAME --strong phone`. Only there: it costs a little of the sound of the voice.
- `bin/vae voice` must end with PASS: loudness near `voice_lufs`, peak below -1 dB.
- `--with auphonic` sends the voice to a paid service. Only when the person asks for it and has their own key.

## Effects

- They come by themselves with the first frame of a chapter card, a scene of the hook, a diagram, a zoom and a new layout. A mouse click is heard only while the screen is zoomed in, because there the viewer looks at it.
- No effect on a normal cut, and none on the first frame of the video. A viewer should not notice a cut.
- Never two within 0.3 seconds. The more important one stays.
- Add one by hand only where something happens in the picture that has no sound yet: `"sounds": [{"at": 12.3, "sound": "chime"}]`. There are whoosh, swish, pop, tick, click, rise, thud and chime. A file from `media/` or `library/` works too.
- To take one away: `{"at": 12.3, "sound": "none"}`. If the person takes away the same kind twice, remove it from `sound.on`.
- Never put a sound on a serious or personal sentence.

## Music

- It belongs under the hook and under chapter cards. That happens by itself (`sound.music_on`). Under an explanation there is no music.
- `"music": [{"start": 0, "end": 45, "mood": "calm"}]` asks for more. Moods: `calm`, `drive`, `bright`. `"mood": "none"` keeps a part silent.
- The person's own music wins: `library/music/calm.mp3`, or several files in `library/music/calm/`. Ask if they may use it on YouTube.
- It is about 16 dB under the voice and comes up only where nobody speaks for a second.
- End it with a thought, not in the middle of a sentence.

## The sound of the computer

- `"system_sound": [{"start": 440, "end": 452}]` only where the viewer must hear it: a film that plays, an app that speaks. Everywhere else it stays out.

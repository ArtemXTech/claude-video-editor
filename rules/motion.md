# Mouse, zooms, highlights, covers

`bin/vae motion NAME` makes them from `edit.json`. All times are seconds of the recording. Places go from 0 to 1 of the recorded screen, from the top left.

## Zooms

```json
"zooms": [{"start": 61, "end": 68, "x": 0.3, "y": 0.4, "scale": 1.8},
          {"start": 90, "end": 99},
          {"start": 120, "end": 300, "auto": true}]
```

With `x` and `y`: look at one place. Without: follow the mouse. With `auto`: zoom in on its own wherever there is a click. The last two need mouse data. `bin/vae motion NAME --suggest` lists zooms for all clicks, to choose from.

- Zoom when the viewer has to read or find something small. Not to make a calm part busy.
- It starts about a second before the person names the thing or clicks it, and ends with the thought. At least 3 seconds.
- 1.4 to 1.8 is enough for most screens. Over 2 only for one line of text.
- Two places close in time: let the second zoom start less than half a second after the first one ends. The picture then glides across instead of going out and in.
- Leave at least 5 calm seconds before the next zoom.
- No zoom while the person shows how the whole screen looks.

## Highlights

```json
"highlights": [{"start": 62, "end": 65, "box": [0.2, 0.3, 0.4, 0.1]}]
```

A thin line around the box, and the rest gets darker. Use it for one thing among many: a line in a list, one button, one number. Not together with a zoom on the same thing, unless the screen is very full.

## Covers

```json
"covers": [{"start": 30, "end": 41, "box": [0.1, 0.2, 0.3, 0.1], "style": "blur"}]
```

`blur` or `box`. They are burned into the screen, so a zoom or the hook cannot show what is under them.

- Look for: names and mail addresses of other people, keys and passwords, private messages, prices and account numbers, file names that say too much.
- A cover does not move. When the page scrolls, use several covers, one after the other, or one large one.
- Start it one second early and end it one second late.
- Look at stills from the preview after every change. Nothing finds private words by itself. The person looks last, before publishing.

## Mouse

A large, calm mouse with a ring at each click. It needs mouse data: a Cap recording in Studio mode has it, and `bin/vae record-cursor FILE` writes it while you record with another program. Switch the normal mouse off in that program, or there are two.

`cursor_size` is the size, `cursor_smooth` how calm it is (0 is exactly as recorded), `click_ring` switches the rings.

## Good to know

- Each of these is a clip of its own in Resolve. Delete a zoom there and the plain screen is back. To change one, change `edit.json` and run `motion`, `timeline` and `preview` again.
- A moved zoom shows another moment than the screen under it. So trim it in Resolve, but move it in `edit.json`.
- The mouse needs about 65 MB of disk space for each minute of the edit, because its film is transparent. Drawing it takes about 10 seconds for each minute.

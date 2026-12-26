# Chapters

- A chapter is a new question of the viewer, not a new window on the screen. 4 to 8 chapters fit a video of 15 to 30 minutes.
- Title: at most 4 words, the way a person says it. `short` is one word for the row on the card, for example "Rules".
- The first chapter starts at 0:00 and has no card. The next one is chapter 1.
- `at` is the first word of the new thought. The voice goes on under the card, so nothing on the screen may be important in these 5 seconds. If it is, start the card a sentence earlier or set `"card": false`.
- `"card": "path"`: a walker reaches the next place on the road. For a video that is a journey, and for a friendly tone. This is what `true` means.
- `"card": "plain"`: number and title only. For a serious topic. Use one style in a video.
- A chapter that starts less than a second after the hook: its card follows the hook directly, so that the normal picture does not flash up between them.
- The mark at the top left stays for 6 seconds after each card. `"label": false` in `settings.json` takes it away.
- A video in another language: change `word` and `of` in `settings.json`, for example to "Kapitel" and "von".

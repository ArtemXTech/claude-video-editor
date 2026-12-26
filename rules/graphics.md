# Diagrams

- A diagram explains a relation: steps, a comparison, cause and effect. If it only repeats the sentence, leave it out.
- The screen does not change and the person explains something: use a full diagram (`"full": true`). It takes the place of the screen, the face stays where the layout has it beside the screen.
- The person shows something on the screen: no full diagram. Use a panel, or nothing.
- One idea for each diagram. At most 5 steps, at most 4 words for each step.
- It starts when its first word is spoken and ends with the thought.
- A result appears when the person says it, not before. A step finds its word alone if its text is spoken. If other words are spoken, give it `at`, the second of that word in `words.json`. `bin/vae graphics` says how many steps found their word.

Which kind:

| kind | says |
| --- | --- |
| `steps` | first this, then that |
| `list` | these things belong together, the order does not matter |
| `compare` | this or that. Steps are read left, right, left, right. With more than 2, the first two are the headings |
| `hub` | one thing feeds many. The first step is the middle |
| `loop` | the end leads back to the start |

An icon helps when the step is a thing one can see. Do not give an icon to only some of the steps. The icons: calendar, camera, chart, chat, check, clock, cloud, code, cross, data, eye, file, flag, folder, gear, heart, home, idea, layers, link, list, lock, loop, mail, mic, money, mouse, music, pen, person, phone, photo, play, prompt, robot, scissors, screen, search, spark, star, text, up, voice.

"""Diagrams, hook and chapter cards. No film is read or written here: the drawings are functions of time."""
import contextlib
import io
import itertools
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from editor import chapters, draw, frame, graphics, hook, layers
from editor.project import EditError, read_json, settings, write_json

CONF = settings()
CONF["hook"] = {**CONF["hook"], "caption_words": 3, "caption_size": 78, "caption_upper": True, "move_seconds": 0.4}
LAYOUTS, LOOK, FPS = CONF["layouts"], CONF["graphics"], 30
WIDE, PHONE = [96, 0, 1728, 1080], [656, 0, 608, 1080]


def say(text, start=0.0, each=0.3, gap=0.1):
    """Words with times, one after the other."""
    return [{"word": w, "start": round(start + i * (each + gap), 3), "end": round(start + i * (each + gap) + each, 3)} for i, w in enumerate(text.split())]


def clip(source, record, frames, layout="side"):
    return {"source": source, "record": record, "frames": frames, "layout": layout, "take": 0}


def cross(a, b):
    return min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]) > 0.5 and min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]) > 0.5


class Words(unittest.TestCase):
    clips = [clip(30, 0, 60), clip(90, 60, 30, "camera"), clip(300, 90, 90)]

    def test_words_follow_the_cut(self):
        got = draw.spoken([{"word": "gone", "start": 0.2, "end": 0.6}, {"word": "kept", "start": 1.5, "end": 1.9},
                           {"word": "later", "start": 10.5, "end": 11}], self.clips, FPS)
        self.assertEqual([(w["word"], w["start"], w["end"]) for w in got], [("kept", 15, 27), ("later", 105, 120)])

    def test_a_word_over_a_change_of_layout_stays_whole(self):
        got, = draw.spoken([{"word": "whole", "start": 2.9, "end": 3.3}], self.clips, FPS)
        self.assertEqual((got["start"], got["end"]), (57, 69))

    def test_a_text_is_found_on_its_first_word(self):
        words = [{**w, "start": round(w["start"] * FPS)} for w in say("so one instruction goes in and the layouts come out")]
        self.assertEqual(draw.on_words(["One instruction", "Layout", "Never said"], words, 0, 999), [12, 84, None])

    def test_texts_keep_their_order(self):
        words = [{**w, "start": round(w["start"] * FPS)} for w in say("cut then record then cut")]
        self.assertEqual(draw.on_words(["Record", "Cut"], words, 0, 999), [24, 48])

    def test_missing_times_are_spread_between_their_neighbours(self):
        self.assertEqual(draw.fill_gaps([None, None], 0, 4), [0, 2])
        self.assertEqual(draw.fill_gaps([None, 6, None, None], 2, 12), [2, 6, 8, 10])


class Icons(unittest.TestCase):
    def test_every_icon_stays_on_its_field(self):
        for name, lines in draw.ICONS.items():
            for x, y in itertools.chain(*lines):
                self.assertTrue(0 <= x <= 24 and 0 <= y <= 24, f"{name}: {x}, {y}")

    def test_an_unknown_icon_names_the_ones_there_are(self):
        with self.assertRaisesRegex(EditError, "scissors"):
            draw.icon_lines("banana")


class Diagrams(unittest.TestCase):
    areas = [graphics.area_of(LAYOUTS[name], active, full) for name in LAYOUTS for active in (WIDE, PHONE) for full in (True, False)]

    def test_every_kind_fits_in_every_place(self):
        for (area, _, panel), (kind, most), icons in itertools.product(self.areas, graphics.MOST.items(), (True, False)):
            body = [area[0] + 44, area[1] + 90, area[2] - 88, area[3] - 120] if panel else [area[0] + 70, area[1] + 180, area[2] - 140, area[3] - 250]
            for count in range(2 if kind == "compare" else 1, most + 1, 2 if kind == "compare" else 1):
                boxes, links = graphics.places(kind, count, body, icons)
                note = f"{kind} {count} in {body}"
                self.assertEqual(len(boxes), count, note)
                for b in boxes:
                    self.assertTrue(b[2] > 60 and b[3] > 30, f"{note}: {b} is too small")
                    self.assertTrue(b[0] > body[0] - 1 and b[1] > body[1] - 1 and b[0] + b[2] < body[0] + body[2] + 1 and b[1] + b[3] < body[1] + body[3] + 1, f"{note}: {b}")
                for a, b in itertools.combinations(boxes, 2):
                    self.assertFalse(cross(a, b), f"{note}: {a} and {b} overlap")
                for _, points, _ in links:
                    self.assertGreater(len(points), 1, note)
                    for x, y in points:
                        self.assertFalse(any(b[0] < x < b[0] + b[2] and b[1] < y < b[1] + b[3] for b in boxes), f"{note}: a line runs through a box")

    def test_beside_the_face_a_full_diagram_covers_the_screen_and_leaves_the_face(self):
        area, radius, _ = graphics.area_of(LAYOUTS["side"], WIDE, True)
        places = frame.boxes(LAYOUTS["side"], WIDE, 960, 540)
        item = {"seconds": 6, "title": "T", "steps": ["a", "b"], "full": True}
        alpha = np.asarray(graphics.draw_frame(item, 4, (960, 540), LOOK, area, radius))[..., 3]
        x, y, w, h = (round(v) for v in places["screen"])
        self.assertEqual(int(alpha[y + 16:y + h - 16, x + 16:x + w - 16].min()), 255)
        x, y, w, h = (round(v) for v in places["camera"])
        self.assertEqual(int(alpha[y:y + h, x:x + w].max()), 0)

    def timed(self, item, words, clips=None):
        clips = clips or [clip(0, 0, 900)]
        record = layers.to_record(clips, round(item["at"] * FPS))
        return graphics.on_time(item, clips, draw.spoken(words, clips, FPS), record, FPS)

    def test_a_step_appears_with_its_word_and_not_before(self):
        item, heard = self.timed({"at": 1, "seconds": 8, "steps": ["Record", "Cut", {"text": "Done", "at": 7}]},
                                 say("first you record it and then we cut everything", 1))
        self.assertEqual(([s["in"] for s in item["steps"]], heard), ([0.8, 2.8, 6.0], 3))
        self.assertEqual(graphics.moment(item, 2.8 - 1 / FPS)[2][1], 0)
        self.assertGreater(graphics.moment(item, 2.8 + 1 / FPS)[2][1], 0)

    def test_a_word_in_a_removed_take_does_not_count(self):
        words = [{"word": "cut", "start": 2, "end": 2.3}, {"word": "cut", "start": 6, "end": 6.3}]
        item, _ = self.timed({"at": 1, "seconds": 5, "steps": ["Cut"]}, words, [clip(0, 0, 45), clip(150, 45, 300)])
        self.assertEqual(item["steps"][0]["in"], 1.5)

    def test_a_time_outside_the_diagram_is_refused(self):
        with self.assertRaisesRegex(EditError, "not there at that time"):
            self.timed({"at": 1, "seconds": 3, "steps": [{"text": "Late", "at": 9}]}, [])

    def test_steps_in_the_wrong_order_are_refused(self):
        with self.assertRaisesRegex(EditError, "order"):
            self.timed({"at": 1, "seconds": 8, "steps": [{"text": "a", "at": 5}, {"text": "b", "at": 3}]}, [])

    def test_wrong_diagrams_say_what_is_wrong(self):
        for item, words in (({"kind": "pie", "steps": ["a"]}, "steps, list, compare, hub, loop"), ({"kind": "compare", "steps": ["a", "b", "c"]}, "even"),
                            ({"steps": ["a"] * 7}, "at most 6"), ({}, "title or steps"), ({"steps": [{"text": "a", "icon": "x"}]}, "no icon")):
            with self.assertRaisesRegex(EditError, words):
                graphics.check({"seconds": 5, **item})

    def test_a_picture_is_drawn_again_only_when_something_moves(self):
        drawn = []
        item = {"seconds": 6, "title": "T", "steps": ["a"]}
        self.assertEqual(len(list(graphics.pictures(item, 180, FPS, lambda s: drawn.append(s) or s))), 180)
        self.assertLess(len(drawn), 60)

    def test_every_kind_is_drawn(self):
        for kind in graphics.MOST:
            for full in (True, False):
                item = {"seconds": 6, "kind": kind, "title": "A title that is really long for a small panel", "full": full,
                        "steps": [{"text": "Something with icon", "icon": "gear"}, "Two", "Three", "A much longer text than fits"]}
                area, radius, _ = graphics.area_of(LAYOUTS["side"], WIDE, full)
                self.assertEqual(np.asarray(graphics.draw_frame(item, 4.5, (480, 270), LOOK, area, radius))[..., 3].max(), 255)


TEXT = "I gave Claude one instruction, and it made a whole video. This is the timeline it produced. The hard part is the pacing, the layouts and the graphics. So I built a system."


class Hook(unittest.TestCase):
    clips = [clip(0, 0, 150), clip(210, 150, 900)]   # 5 to 7 seconds are cut
    words = say(TEXT, 0.4, 0.32, 0.08)[:11] + say(TEXT, 3.4, 0.32, 0.08)[11:]
    scenes = [{"at": 0, "look": "talk"}, {"at": 7.8, "look": "card"}, {"at": 10, "look": "square"},
              {"at": 13, "look": "cards", "labels": ["Pacing", {"text": "Layouts", "icon": "screen"}, "Graphics"]},
              {"at": 16, "look": "steps", "steps": ["System", "Claude", "A video"]}]

    def plan(self, **changes):
        return hook.plan({"start": 0, "end": 18, "scenes": self.scenes, **changes}, self.clips, self.words, CONF, FPS)

    def test_captions_match_the_spoken_word(self):
        _, groups = self.plan()
        spoken = {w["start"]: draw.bare_words(w["word"]) for w in draw.spoken(self.words, self.clips, FPS)}
        shown = [w for g in groups for w in g["set"]]
        self.assertEqual(len(shown), len([s for s in spoken if s < 18 * FPS - 60]))
        for word in shown:
            near = [s for s in spoken if abs(s - word["start"]) <= 2 and spoken[s] == draw.bare_words(word["text"])]
            self.assertTrue(near, word)
        for a, b in itertools.pairwise(groups):
            self.assertLessEqual(a["end"], b["start"])     # never two captions on top of each other

    def test_no_caption_leaves_the_picture_or_lies_on_the_face(self):
        long = say("extraordinarily complicated internationalization requirements, misunderstandings notwithstanding, unquestionably everywhere", 0.4, 0.5)
        for words, look in itertools.product((self.words, long), hook.LOOKS):
            scene = {"at": 0, "look": look, "labels": ["a", "b"], "steps": ["a", "b"]}
            _, groups = hook.plan({"start": 0, "end": 18, "scenes": [scene]}, self.clips, words, CONF, FPS)
            face = hook.LOOKS[look]["face"]
            for group in groups:
                for word in group["set"]:
                    place = [word["left"], word["y"] - group["size"] / 2, word["right"] - word["left"], group["size"]]
                    self.assertTrue(40 <= place[0] and place[0] + place[2] <= 1880 and place[1] + place[3] < 1070, f"{look}: {word}")
                    self.assertFalse(cross(place, face), f"{look}: {word} lies on the face")

    def test_a_caption_is_gone_when_the_face_moves(self):
        scenes, groups = self.plan()
        for group in groups:
            if group["scene"] + 1 < len(scenes) and len(group["words"]) > 1:
                self.assertLess(group["end"], scenes[group["scene"] + 1]["frame"])

    def test_captions_break_between_phrases(self):
        _, groups = self.plan()
        self.assertEqual([" ".join(w["text"] for w in g["set"]) for g in groups][:6],
                         ["I GAVE CLAUDE", "ONE INSTRUCTION", "AND IT MADE", "A WHOLE VIDEO", "THIS IS THE TIMELINE", "IT PRODUCED"])

    def test_a_part_said_at_the_very_end_is_still_seen_whole(self):
        words = say("so it makes words and then the timeline", 0.4, 0.4)
        scenes, _ = hook.plan({"start": 0, "end": 4.4, "scenes": [{"at": 0, "look": "steps", "steps": ["Words", "Timeline"]}]},
                              self.clips, words, CONF, FPS, last=125)
        self.assertEqual([round(p["in"] * FPS) for p in scenes[0]["parts"]], [57, 95])

    def test_the_marker_finds_its_words(self):
        _, groups = self.plan(mark="whole video")
        self.assertEqual([w["text"] for g in groups for w in g["set"] if w.get("mark")], ["WHOLE", "VIDEO"])

    def test_the_face_glides_and_never_jumps(self):
        scenes, _ = self.plan()
        landing = {"frame": 460, "camera": [46, 300, 304, 450], "screen": [388, 77, 1494, 934], "radius": 24}
        places = [hook.face_place(scenes, now, 12, landing)[0] for now in range(475)]
        steps = [max(abs(a - b) for a, b in zip(p, q)) for p, q in itertools.pairwise(places)]
        self.assertLess(max(steps), 320)
        self.assertEqual([round(v, 3) for v in places[-1]], landing["camera"])

    def test_the_hook_ends_where_the_edit_goes_on(self):
        project = {"width": 1920, "height": 1080, "frames": 2000, "camera": True, "takes": [{"extra": False, "start": 0, "frames": 2000, "active": WIDE}]}
        goes_on = hook.where_it_goes_on(self.clips, 480, project, CONF)
        self.assertEqual({k: goes_on[k] for k in ("screen", "camera")}, frame.boxes(LAYOUTS["side"], WIDE, 1920, 1080))
        self.assertEqual(hook.where_it_goes_on(self.clips, 5000, project, CONF), {})

    def test_ready_styles_need_no_scenes(self):
        for style in ("face", "screen"):
            scenes, _ = self.plan(scenes=[], style=style)
            self.assertGreater(len(scenes), 2)
        scenes, _ = self.plan(scenes=[], style="drawing", steps=["Timeline", "Produced"])
        self.assertEqual([s["look"] for s in scenes], ["talk", "steps", "square"])
        with self.assertRaisesRegex(EditError, "needs \"steps\""):
            self.plan(scenes=[], style="drawing")

    def test_wrong_hooks_say_what_is_wrong(self):
        for changes, words in (({"scenes": [{"at": 0, "look": "disco"}]}, "talk, square"), ({"scenes": [{"at": 0, "look": "cards"}]}, "2 to 5 labels"),
                               ({"scenes": [{"at": 0, "look": "talk"}, {"at": 0.5, "look": "card"}]}, r"scene 1 of the hook \(talk, at 0\) lasts 0.5 seconds"),
                               ({"scenes": [{"at": 0, "look": "talk"}, {"at": 9, "look": "card"}, {"at": 8, "look": "talk"}]}, "scene 2.*order of time"), ({"end": 0.5}, "at least 2 seconds")):
            with self.assertRaisesRegex(EditError, words):
                self.plan(**changes)


def card(number=2, count=4, style="path", seconds=5.0):
    return {"style": style, "title": "Something new", "number": number, "seconds": seconds, "cloth": CONF["hook"]["marker"],
            "chapters": [{"title": f"Chapter with name {i}"} for i in range(count)]}


class Chapters(unittest.TestCase):
    clips = [clip(0, 0, 3000)]

    def plan(self, chapters_, hook_end=0, **changes):
        # Our own numbers, so that the tests hold for every settings.json.
        return chapters.plan(chapters_, self.clips, {"card": True, "card_seconds": 5, "label": False, "label_seconds": 6, **changes}, FPS, hook_end)

    def test_the_first_chapter_has_no_card_and_the_rest_are_counted(self):
        parts, notes = self.plan([{"at": 40, "title": "B"}, {"at": 0, "title": "Intro"}, {"at": 20, "title": "A", "card": "plain"}])
        self.assertEqual([(p["title"], p["number"], p["record"], p["frames"], p["style"]) for p in parts], [("A", 1, 600, 150, "plain"), ("B", 2, 1200, 150, "path")])
        self.assertEqual(notes, [])

    def test_a_card_is_left_out_under_the_hook_and_in_a_short_chapter(self):
        parts, notes = self.plan([{"at": 0, "title": "I"}, {"at": 10, "title": "A"}, {"at": 30, "title": "B"}, {"at": 31, "title": "C"}, {"at": 50, "title": "D", "card": False}], 400)
        self.assertEqual([p["title"] for p in parts], ["C"])
        self.assertEqual(len(notes), 2)

    def test_cards_and_marks_never_overlap(self):
        parts, _ = self.plan([{"at": t, "title": str(t)} for t in (0, 9, 13, 40, 98.5)], 100, label=True)
        for a, b in itertools.pairwise(parts):
            self.assertLessEqual(a["record"] + a["frames"], b["record"])
        self.assertLessEqual(parts[-1]["record"] + parts[-1]["frames"], 3000)
        self.assertEqual(parts[0]["record"], 100)

    def test_a_card_right_after_the_hook_starts_under_it(self):
        listed = [{"at": 0, "title": "I"}, {"at": 10.2, "title": "A"}, {"at": 40, "title": "B"}]
        parts, notes = self.plan(listed, 300, label=True)
        self.assertEqual([(p["kind"], p["record"], p["frames"]) for p in parts], [("chapter", 288, 162), ("label", 450, 180), ("chapter", 1200, 150), ("label", 1350, 180)])
        self.assertEqual(notes, [])
        self.assertEqual(self.plan([*listed[:1], {"at": 11, "title": "A"}], 300)[0][0]["record"], 330)     # a second later is not a mistake

    def test_a_wrong_style_names_the_right_ones(self):
        with self.assertRaisesRegex(EditError, "path, plain"):
            self.plan([{"at": 0, "title": "I"}, {"at": 10, "title": "A", "card": "gold"}])

    def test_one_to_twelve_chapters_fit(self):
        for count in range(1, 13):
            wide = 1550 / count - 12
            names, size = chapters.short_names([{"title": "The surprisingly long name of it"}] * count, wide, LOOK["font"])
            self.assertTrue(all(draw.font(LOOK["font"], size * 2).getlength(n) / 2 <= wide for n in names))
            self.assertTrue(names[0], f"{count} chapters")
        self.assertEqual(chapters.short_names([{"title": "Timeline in Resolve"}], 130, LOOK["font"])[0], ["Timeline"])

    def test_every_card_comes_and_goes_softly(self):
        for style, number in itertools.product(chapters.STYLES, (1, 4)):
            alpha = [np.asarray(chapters.draw_card(card(number, 4, style), t, (480, 270), LOOK, CONF["hook"]["background"]))[..., 3].max() for t in (0, 2.5, 5 - 1 / FPS)]
            self.assertLess(alpha[0], 90)
            self.assertEqual(alpha[1], 255)
            self.assertLess(alpha[2], 90)

    def test_the_walker_arrives_before_the_title_is_read(self):
        def picture(t):
            return np.asarray(chapters.draw_card(card(), t, (480, 270), LOOK, CONF["hook"]["background"]).convert("RGB")).astype(int)
        self.assertLess(picture(1)[40:90, 100:380].max(), 120)     # no title yet
        self.assertGreater(picture(3)[40:90, 100:380].max(), 240)
        self.assertLess(np.abs(picture(3.3) - picture(3.4)).max(), 3)     # he stands still while one reads


class Steps(unittest.TestCase):
    """The three commands from edit.json to the layer file, with made-up films."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.project = {"name": "t", "fps": FPS, "width": 480, "height": 270, "frames": 900, "camera": True,
                        "takes": [{"name": "main", "extra": False, "start": 0, "frames": 900, "active": [24, 0, 432, 270], "cursor": None}]}
        write_json(self.folder / "project.json", self.project)
        write_json(self.folder / "cut.json", {"keeps": [[0, 150], [210, 900]]})
        write_json(self.folder / "words.json", {"words": say(TEXT, 0.4)})
        self.read, self.written = [], {}

        def frames(path, start, count, fps, size):
            self.read.append(Path(path).name)
            return (np.full((size[1], size[0], 3), 90, np.uint8) for _ in range(count))

        def write(path, pictures, fps, size, alpha=False):
            pictures = [p.copy() for p in pictures]
            (self.folder / "media").mkdir(exist_ok=True)
            Path(path).touch()
            self.written[Path(path).name] = pictures
            self.assertEqual({p.mode for p in pictures}, {"RGBA" if alpha else "RGB"})
            return len(pictures)
        for target, change in (("editor.film.frames", frames), ("editor.film.write", write), ("editor.graphics.load", lambda name: (self.folder, self.project)),
                               ("editor.hook.load", lambda name: (self.folder, self.project)), ("editor.chapters.load", lambda name: (self.folder, self.project))):
            patch = mock.patch(target, change)
            patch.start()
            self.addCleanup(patch.stop)

    def run_step(self, step, edit, **options):
        write_json(self.folder / "edit.json", edit)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(step.run("t", **options), 0, out.getvalue())
        self.assertIn("PASS", out.getvalue())
        return out.getvalue()

    def test_the_hook_becomes_one_film_with_its_scenes(self):
        self.run_step(hook, {"hook": {"start": 0, "end": 12, "scenes": [{"at": 0, "look": "talk"}, {"at": 3, "look": "card", "from": 25}, {"at": 8, "look": "square"}]}})
        data = read_json(self.folder / "layers" / "hook.json")
        self.assertEqual((data["items"], data["scenes"]), ([{"offset": 0, "track": "hook", "file": "hook.mp4", "record": 0, "frames": 300}], [0, 90, 180]))
        self.assertEqual(len(self.written["hook.mp4"]), 300)
        self.assertEqual({p.size for p in self.written["hook.mp4"]}, {(480, 270)})

    def test_the_hook_ends_in_the_card_that_follows(self):
        """Else the normal picture is seen for a moment between the two."""
        lines = {"at": 0, "look": "talk"}
        with mock.patch("editor.hook.where_it_goes_on", return_value={}) as goes_on:
            for second, lands in ((12.2, 0), (14, 1)):
                goes_on.reset_mock()
                self.run_step(hook, {"hook": {"start": 0, "end": 12, "scenes": [lines]}, "chapters": [{"at": 0, "title": "I"}, {"at": second, "title": "A"}]})
                self.assertEqual(goes_on.call_count, lands, second)

    def test_the_hook_shows_only_the_covered_screen(self):
        edit = {"covers": [{"start": 1, "end": 5, "box": [0, 0, 1, 1]}], "hook": {"start": 0, "end": 10, "scenes": [
            {"at": 0, "look": "card"}, {"at": 3, "look": "cards", "labels": [{"text": "a", "from": 2}, "b"]},
            {"at": 8, "look": "card", "file": "screen.mp4"}]}}
        (self.folder / "media").mkdir()
        (self.folder / "media" / "screen.mp4").touch()
        write_json(self.folder / "edit.json", edit)
        with self.assertRaisesRegex(EditError, "not covered yet"):
            hook.run("t")
        layers.write(self.folder, "motion", [], screen_file="screen-covered.mp4")
        with mock.patch("editor.hook.duration", lambda path: 30.0):
            self.run_step(hook, edit)
        self.assertEqual(set(self.read), {"screen-covered.mp4", "camera.mp4"})

    def test_without_a_camera_the_screen_is_shown(self):
        self.project["camera"] = False
        said = self.run_step(hook, {"hook": {"start": 0, "end": 10, "style": "face"}})
        self.assertIn("no camera", said)
        self.assertEqual(set(self.read), {"screen.mp4"})
        self.assertGreater(np.asarray(self.written["hook.mp4"][60])[40:150, 100:380].mean(), 60)

    def test_a_removed_hook_and_removed_chapters_leave_nothing(self):
        for step, name in ((hook, "hook"), (chapters, "chapters")):
            self.run_step(step, {})
            self.assertEqual(read_json(self.folder / "layers" / f"{name}.json")["items"], [])
        self.assertEqual(layers.read(self.folder)["items"], [])

    def test_chapters_give_cards_and_marks(self):
        with mock.patch("editor.chapters.settings", lambda: {**CONF, "chapters": {"card": True, "card_seconds": 5, "label": True, "label_seconds": 6}}):
            self.run_step(chapters, {"chapters": [{"at": 0, "title": "Intro"}, {"at": 12, "title": "The idea"}]})
        items = layers.read(self.folder)["items"]
        self.assertEqual([(i["file"], i["record"], i["frames"]) for i in items], [("label-01.mov", 0, 180), ("chapter-01.mov", 300, 150), ("label-02.mov", 450, 180)])
        self.assertEqual(len(self.written["chapter-01.mov"]), 150)

    def test_diagrams_are_drawn_all_or_one(self):
        items = [{"at": 1, "seconds": 4, "title": "A", "steps": ["Claude"]}, {"at": 12, "seconds": 3, "title": "B"}, {"at": 20, "file": "mine.mov"}]
        self.assertIn("1 of 1 steps", self.run_step(graphics, {"graphics": items}))
        self.assertEqual({k: len(v) for k, v in self.written.items()}, {"graphic-01.mov": 120, "graphic-02.mov": 90})
        self.written.clear()
        self.run_step(graphics, {"graphics": items}, only=2)
        self.assertEqual(list(self.written), ["graphic-02.mov"])
        write_json(self.folder / "cut.json", {"keeps": [[0, 150], [240, 900]]})
        self.assertIn("other diagrams are old", self.run_step(graphics, {"graphics": items}, only=2))
        with self.assertRaisesRegex(EditError, "Run: bin/vae graphics"):
            layers.read(self.folder)
        with self.assertRaisesRegex(EditError, "edit.json has 3"):
            graphics.run("t", only=4)


if __name__ == "__main__":
    unittest.main()

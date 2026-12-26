"""The comments, the way of a correction into the rules, the review page, `look` and `check`."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import wave
from pathlib import Path
from unittest import mock

import numpy as np

from editor import check, comments, cut, learn, look, project, review
from editor.project import EditError, settings, write_json
from editor.resolve import markers

FPS = 30
CLIPS = [{"source": 30, "record": 0, "frames": 60, "layout": "corner", "take": 0},
         {"source": 150, "record": 60, "frames": 90, "layout": "side", "take": 0}]
PLAN = {"fps": FPS, "width": 1920, "height": 1080, "camera": True, "frames": 150, "clips": CLIPS, "chapters": [],
        "graphics": [{"file": "graphic-01.mov", "record": 20, "frames": 30}]}
TAKES = [{"name": "main", "extra": False, "start": 0, "frames": 300, "active": [96, 0, 1728, 1080], "cursor": None}]
WORDS = [{"start": 1.1, "end": 1.6, "word": "So"}, {"start": 1.7, "end": 2.9, "word": "this"}, {"start": 3.4, "end": 3.8, "word": "um"},
         {"start": 5.1, "end": 5.5, "word": "is"}, {"start": 6.0, "end": 7.0, "word": "it."}]
REMOVED = [{"start": 0, "end": 1, "why": "silence"}, {"start": 3.0, "end": 5, "why": "silence"}, {"start": 3.3, "end": 3.9, "why": "filler word"},
           {"start": 8, "end": 10, "why": "first try, said again"}]


class Folder(unittest.TestCase):
    """An edit in a folder of its own, with a stand-in for the preview."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = self.root / "edits" / "t"
        rules = self.root / "rules"
        rules.mkdir()
        (rules / "settings.json").write_text(project.SETTINGS.read_text())
        (rules / "cut.md").write_text("# What stays\n\n- Keep the last take.\n")
        for name, value in (("EDITS", self.root / "edits"), ("SETTINGS", rules / "settings.json")):
            patch = mock.patch.object(project, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        write_json(self.folder / "project.json", {"name": "t", "fps": FPS, "width": 1920, "height": 1080, "frames": 300, "camera": True, "takes": TAKES})
        write_json(self.folder / "cut.json", {"keeps": [[30, 90], [150, 240]], "removed": REMOVED, "threshold_db": -40, "words_lost": []})
        write_json(self.folder / "words.json", {"words": WORDS})
        (self.folder / "media").mkdir()
        with wave.open(str(self.folder / "media" / "voice-raw.wav"), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(48000)
            out.writeframes(b"\0" * 9600)
        self.new_preview()

    def new_preview(self, plan=PLAN):
        write_json(self.folder / "timeline.json", plan)
        (self.folder / "preview.mp4").write_bytes(bytes(range(256)) * 40)

    def rows(self):
        return json.loads((self.folder / "comments.json").read_text())["comments"]


class Places(unittest.TestCase):
    layouts = settings()["layouts"]

    def place(self, record, circle=None, plan=PLAN):
        return comments.place(plan, TAKES, self.layouts, WORDS, record, circle)

    def test_a_comment_knows_its_time_words_and_drawings(self):
        got = self.place(65)
        self.assertEqual((got["edit"], got["edit_frame"], got["recording_second"], got["layout"], got["shows"]), ("0:02", 65, 5.17, "side", []))
        self.assertEqual(got["said"], "um is | it.")
        self.assertEqual(self.place(25)["shows"], ["diagram 1 (graphic-01.mov)"])

    def test_the_end_of_the_edit_is_a_place_too(self):
        self.assertEqual(self.place(150)["edit_frame"], 149)

    def test_a_circle_on_the_screen_becomes_a_box_for_edit_json(self):
        # `side` puts the 1728 x 1080 screen into the box 388, 77, 1494, 934. The circle is the lower right quarter of it.
        circle = [(388 + 747) / 1920, (77 + 467) / 1080, 747 / 1920, 467 / 1080]
        got = self.place(65, circle)
        self.assertEqual(got["circle_on"], "screen")
        for value, wanted in zip(got["screen_box"], (0.5, 0.5, 0.5, 0.5)):
            self.assertAlmostEqual(value, wanted, delta=0.002)

    def test_a_circle_on_the_camera_or_beside_everything(self):
        self.assertEqual(self.place(65, [0.05, 0.4, 0.08, 0.1])["circle_on"], "camera")
        got = self.place(65, [0.0, 0.0, 0.02, 0.02])
        self.assertEqual((got["circle_on"], "screen_box" in got), ("background", False))

    def test_inside_a_zoom_no_box_is_promised(self):
        plan = {**PLAN, "layers": [{"track": "zoom", "file": "zoom-01.mp4", "record": 60, "frames": 30}]}
        got = self.place(65, [0.5, 0.5, 0.1, 0.1], plan)
        self.assertEqual((got["shows"], "screen_box" in got), (["zoom (zoom-01.mp4)"], False))

    def test_a_comment_is_found_again_in_a_new_edit(self):
        row = {"version": 1, "edit_frame": 65, "recording_second": 5.17}
        self.assertEqual(comments.where_now(PLAN, row, 1), 65)
        shorter = {**PLAN, "clips": [CLIPS[1] | {"record": 0}], "frames": 90}
        self.assertEqual(comments.where_now(shorter, row, 2), 5)
        self.assertEqual(comments.where_now(shorter, {**row, "recording_second": 2.0}, 2), 0)      # cut away: the next kept frame
        self.assertEqual(comments.where_now(shorter, {**row, "recording_second": 9.5}, 2), 89)


class Store(Folder):
    def test_a_mistake_inside_leaves_the_file_alone(self):
        with comments.change(self.folder) as rows:
            rows.append({"id": 1})
        with self.assertRaises(EditError):
            with comments.change(self.folder) as rows:
                rows.clear()
                raise EditError("no")
        self.assertEqual(self.rows(), [{"id": 1}])

    def test_many_writers_lose_nothing(self):
        def add(number):
            with comments.change(self.folder) as rows:
                rows.append({"id": number})
        workers = [threading.Thread(target=add, args=(n,)) for n in range(40)]
        [w.start() for w in workers]
        [w.join() for w in workers]
        self.assertEqual(sorted(r["id"] for r in self.rows()), list(range(40)))

    def test_an_old_preview_is_named(self):
        write_json(self.folder / "timeline.json", PLAN)
        with self.assertRaisesRegex(EditError, "bin/vae preview t"):
            comments.ready(self.folder)


class Rules(Folder):
    def test_a_sentence_goes_to_the_end_of_its_file_once(self):
        for _ in range(2):
            self.assertEqual(learn.save({"text": " Keep the\npause. ", "file": "cut.md"}), "rules/cut.md")
        self.assertEqual((self.root / "rules" / "cut.md").read_text(), "# What stays\n\n- Keep the last take.\n- Keep the pause.\n")

    def test_a_number_changes_and_the_rest_keeps_its_look(self):
        before = project.SETTINGS.read_text()
        learn.save({"set": "cut.longest_pause", "to": 0.3})
        learn.save({"set": "layouts.corner.zoom", "to": 0.25})
        after = project.SETTINGS.read_text()
        self.assertEqual((settings()["cut"]["longest_pause"], settings()["layouts"]["corner"]["zoom"]), (0.3, 0.25))
        self.assertEqual(sum(a != b for a, b in zip(before.splitlines(), after.splitlines())), 2)
        self.assertEqual(len(before.splitlines()), len(after.splitlines()))

    def test_wrong_rules_are_refused(self):
        for rule in ({"set": "cut.nope", "to": 1}, {"set": "cut.longest_pause", "to": "short"}, {"set": "fps.x", "to": 1},
                     {"text": "x", "file": "../README.md"}, {"text": " ", "file": "cut.md"}):
            with self.assertRaises(EditError):
                learn.check(rule)


class Page(Folder):
    def setUp(self):
        super().setUp()
        self.films = []
        for target, value in (("editor.comments.probe", lambda p: {"streams": [{"codec_type": "video", "nb_frames": str(json.loads((self.folder / "timeline.json").read_text())["frames"])}]}),
                              ("editor.review.read_audio", lambda p, rate: np.full(rate * 10, 0.5, np.float32)),
                              ("editor.comments.clip", lambda folder, plan, record, name: self.films.append((name, record)))):
            patch = mock.patch(target, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.server = review.serve("t", 0)
        self.session = self.server.RequestHandlerClass.session
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.session.close)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path, data=None, **headers):
        body = json.dumps(data).encode() if data is not None else None
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", body, {"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(request) as answer:
                return answer.status, answer.read(), answer.headers
        except urllib.error.HTTPError as error:
            return error.code, error.read(), error.headers

    def json(self, path, data=None):
        code, body, _ = self.ask(path, data)
        self.assertEqual(code, 200, body)
        return json.loads(body)

    def version(self):
        return str(self.session.newest)

    def test_the_page_gets_words_cuts_and_reasons(self):
        got = self.json("/edit")
        self.assertEqual([w[0] for w in got["words"]], ["So", "this", "um", "is", "it."])
        self.assertEqual([w[3] is None for w in got["words"]], [False, False, True, False, False])
        self.assertAlmostEqual(got["words"][3][3], 2.1)
        self.assertEqual([g["why"] for g in got["gaps"]], [["silence"], ["filler word", "silence"], ["first try, said again"]])
        self.assertEqual({r["kind"]: r["count"] for r in got["summary"]}, {"silence": 1, "filler word": 1, "repeats and mistakes": 1})
        self.assertEqual(len(self.ask("/wave")[1]), 500)

    def test_every_change_is_in_the_file_at_once(self):
        first = self.json("/comment", {"key": "a", "version": self.version(), "frame": 65, "note": "", "circle": [0.5, 0.5, 0.2, 0.2]})
        self.json("/comment", {"key": "a", "note": "Too small"})
        self.json("/comment", {"key": "a", "note": "Too small"})
        row, = self.rows()
        self.assertEqual((first["id"], row["note"], row["recording_second"], row["circle_on"], row["state"]), (1, "Too small", 5.17, "screen", "open"))
        self.json("/comment", {"key": "a", "state": "done"})
        self.json("/comment", {"key": "b", "version": self.version(), "frame": 0, "note": "x"})
        self.assertEqual([(r["id"], r["state"]) for r in self.json("/comments")["comments"]], [(1, "done"), (2, "open")])
        self.json("/comment", {"key": "b", "delete": True})
        self.assertEqual(len(self.rows()), 1)

    def test_a_comment_on_a_preview_that_is_gone_finds_its_place(self):
        self.json("/comment", {"key": "a", "version": "123", "frame": 9999, "second": 5.17, "note": "sent late", "circle": [0.5, 0.5, 0.1, 0.1]})
        row, = self.rows()
        self.assertEqual((row["edit_frame"], row["recording_second"], row["version"], row["circle_on"]), (65, 5.17, self.session.newest, "screen"))
        self.json("/comment", {"key": "a", "circle": None})
        row, = self.rows()
        self.assertEqual((row["circle"], "circle_on" in row, "screen_box" in row, row["edit_frame"]), (None, False, False, 65))

    def test_a_circle_stays_inside_the_picture(self):
        self.assertEqual(review.circle([-0.1, 0.9, 0.3, 0.4]), [0.0, 0.9, 0.2, 0.1])

    def test_a_change_without_a_place_is_refused(self):
        self.assertEqual(self.ask("/comment", {"key": "new", "note": "where?"})[0], 409)
        self.assertEqual(self.ask("/comment", {"key": "new", "version": self.version(), "frame": 1, "state": "maybe"})[0], 409)
        self.assertEqual(self.ask("/comment", {"note": "x"})[0], 400)
        self.assertFalse((self.folder / "comments.json").exists())

    def test_other_websites_are_kept_out(self):
        for headers in ({"Host": "evil.example"}, {"Origin": "http://evil.example"}):
            self.assertEqual(self.ask("/comments", **headers)[0], 403)
            self.assertEqual(self.ask("/comment", {"key": "a", "frame": 1}, **headers)[0], 403)
        self.assertEqual(self.ask("/comment", {"key": "a", "frame": 1}, **{"Content-Type": "text/plain"})[0], 403)
        for path in ("/comments/../project.json", "/project.json", "/comments/1-before.txt", "/../../rules/settings.json"):
            self.assertEqual(self.ask(path)[0], 404)

    def test_the_browser_can_jump_in_the_film(self):
        code, body, headers = self.ask("/preview.mp4", Range="bytes=100-199")
        self.assertEqual((code, len(body), body[0], headers["Content-Range"]), (206, 100, 100, "bytes 100-199/10240"))
        self.assertEqual(self.ask("/preview.mp4", Range="bytes=-40")[1], bytes(range(216, 256)))
        self.assertEqual(self.ask("/preview.mp4", Range="bytes=99999-")[0], 416)
        self.assertEqual(len(self.ask("/preview.mp4")[1]), 10240)

    def test_repair_before_and_after_rule(self):
        self.json("/comment", {"key": "a", "version": self.version(), "frame": 65, "note": "Too fast"})
        with self.assertRaisesRegex(EditError, "still the one"):
            comments.fixed(self.folder, 1, "slower")
        old = self.json("/comments")["version"]
        self.new_preview({**PLAN, "clips": [CLIPS[1] | {"record": 0}], "frames": 90})
        comments.fixed(self.folder, 1, "Slower now.")
        self.assertIn(("1-after", 5), self.films)
        row = self.json("/comments")["comments"][0]
        self.assertEqual((row["state"], row["replies"], round(row["now"], 2)), ("fixed", [{"from": "claude", "text": "Slower now."}], 0.17))
        self.assertNotEqual(self.json("/comments")["version"], old)
        # The page that still shows the old preview can go on: its film and its times are still there.
        self.json("/comment", {"key": "late", "version": old, "frame": 65, "note": "from the old one"})
        self.assertEqual(self.rows()[1]["recording_second"], 5.17)
        # Still wrong: back to open, with the words of the person.
        for _ in range(2):
            self.json("/comment", {"key": "a", "state": "open", "reply": "Still fast"})
        self.assertEqual([r["text"] for r in self.rows()[0]["replies"]], ["Slower now.", "Still fast"])
        # A rule is written only after a yes.
        comments.run("t", rule=["1", "Speak slowly."], into="cut.md")
        self.assertNotIn("slowly", (self.root / "rules" / "cut.md").read_text())
        self.assertEqual(self.json("/rule", {"id": 1, "yes": True, "text": "Keep slow parts slow."}), {"saved": "rules/cut.md"})
        self.assertIn("- Keep slow parts slow.\n", (self.root / "rules" / "cut.md").read_text())
        self.assertEqual(self.ask("/rule", {"id": 1, "yes": True})[0], 409)
        comments.run("t", number=["1", "cut.longest_pause", "0.6"])
        self.json("/rule", {"id": 1, "yes": False})
        self.assertEqual(settings()["cut"]["longest_pause"], 0.45)

    def test_while_claude_builds_the_old_version_stays(self):
        got = self.json("/comments")
        self.assertFalse(got["making"])
        write_json(self.folder / "timeline.json", {**PLAN, "frames": 149})
        self.assertEqual(self.json("/comments") | {"comments": 0}, got | {"making": True, "comments": 0})

    def test_dictation_keeps_the_voice_until_it_is_written_down(self):
        self.json("/comment", {"key": "a", "version": self.version(), "frame": 1, "note": ""})
        with mock.patch.object(review.transcribe, "CONFIG", self.root / "none.json"):
            self.assertEqual(self.ask("/dictate/1", {}, **{"Content-Type": "audio/webm"})[0], 409)
            self.assertEqual(self.ask("/dictate/1", {}, **{"Content-Type": "audio/mp4"})[0], 409)
        # Both are kept, and written down as soon as there is an engine.
        self.assertEqual(sorted(p.name for p in (self.folder / "comments").glob("*voice*")), ["1-voice-1.webm", "1-voice-2.m4a"])
        config = self.root / "transcript.json"
        write_json(config, {"engine": "whisper", "model": "small.en"})
        words = [{"word": w} for w in ("Um,", "make", "it", "bigger.")]
        with mock.patch.object(review.transcribe, "CONFIG", config), mock.patch.object(review.transcribe, "whisper", lambda *_: words):
            self.assertEqual(json.loads(self.ask("/dictate/1", {}, **{"Content-Type": "audio/webm"})[1]), {"text": "Make it bigger."})
            comments.run("t")
        self.assertEqual(self.rows()[0]["note"], "Make it bigger. Make it bigger.")
        self.assertEqual(list((self.folder / "comments").glob("*voice*")), [])

    def test_notes_from_resolve_join_the_list_once(self):
        notes = [{"edit_frame": 65, "note": "Too dark", "where": "ruler"}, {"edit_frame": 3, "note": "", "where": "ruler"}]
        for _ in range(2):
            self.assertEqual(comments.take_in(self.folder, "t v1", notes), 1)
        row, = self.json("/comments")["comments"]
        self.assertEqual((row["note"], row["where"], row["recording_second"], row["state"]), ("Too dark", "Resolve, ruler", 5.17, "open"))
        self.assertEqual(self.films, [("1-before", 65)])

    def test_the_command_reads_the_open_timeline(self):
        timeline = mock.Mock()
        timeline.GetName.return_value = "t v1"
        timeline.GetStartFrame.return_value = 108000
        timeline.GetMarkers.return_value = {65: {"note": "Too dark", "name": "Marker 1", "color": "Blue"}}
        timeline.GetTrackCount.return_value = 0
        resolve = mock.Mock()
        resolve.GetProjectManager().GetCurrentProject().GetCurrentTimeline.return_value = timeline
        self.assertEqual(markers.run("t", resolve), 0)
        self.assertEqual([(r["note"], r["edit_frame"]) for r in self.rows()], [("Too dark", 65)])


class Look(unittest.TestCase):
    def test_a_still_screen_is_found_and_a_mouse_does_not_count(self):
        rng = np.random.default_rng(1)
        moving = [rng.integers(0, 255, (90, 160), np.uint8) for _ in range(10)]
        still = [np.full((90, 160), 90, np.uint8) for _ in range(20)]
        for i, picture in enumerate(still):
            picture[40:43, i * 2:i * 2 + 3] = 255
        self.assertEqual(look.still_stretches([*moving, *still, *moving], 8, start=100), [{"start": 105.0, "end": 115.0}])

    def test_a_screen_that_does_not_change_needs_one_still(self):
        blank, other = np.zeros((90, 160), np.uint8), np.full((90, 160), 200, np.uint8)
        self.assertEqual(look.moments([blank] * 60 + [other] * 20, start=10), [11.0, 41.0])
        self.assertEqual(look.moments([blank]), [0.0])

    def test_a_slow_scroll_is_not_still(self):
        page = np.random.default_rng(2).integers(0, 255, (400, 160), np.uint8)
        self.assertEqual(look.still_stretches([page[i:i + 90] for i in range(40)], 8), [])

    def test_a_sentence_said_again_is_found(self):
        def words(text, start):
            return [{"word": w, "start": start + i * 0.3, "end": start + i * 0.3 + 0.25} for i, w in enumerate(text.split())]
        spoken = [*words("Today I want to show you", 0), *words("Today I want to show you a whole edit.", 4), *words("And now something else entirely.", 9),
                  *words("Today I want to show you", 200)]
        got = look.said_twice(spoken)
        self.assertEqual([(g["first"]["start"], g["again"]["start"]) for g in got], [(0, 4)])
        self.assertEqual(got[0]["again"]["text"], "Today I want to show you a whole edit.")


class Kept(unittest.TestCase):
    def test_a_part_can_stay_whatever_is_in_it(self):
        db = np.full(1000, -65.0)
        db[100:300] = db[600:800] = -20
        words = [{"start": 1, "end": 2.9, "word": "hello"}, {"start": 6, "end": 7.9, "word": "um"}]

        def keeps(*cuts):
            return cut.plan(db, words, list(cuts), settings()["cut"], frames=300, fps=30, fillers=["um"])["keeps"]
        self.assertEqual(keeps(), [[27, 94]])      # the sound ends at 3.0, plus the air after it
        self.assertEqual(keeps({"start": 3, "end": 8, "keep": True, "why": "a pause on purpose"}), [[27, 240]])


class Check(Folder):
    def test_a_pause_on_purpose_is_fine(self):
        edit = {"cuts": [{"start": 5, "end": 8, "keep": True}, {"start": 1, "end": 2}], "system_sound": []}
        self.assertTrue(check.on_purpose(PLAN, edit, 2.2, 4))
        self.assertFalse(check.on_purpose(PLAN, edit, 0.1, 0.9))

    def test_long_pauses(self):
        db = np.full(1000, -65.0)
        db[100:300] = db[450:900] = -20
        self.assertEqual(check.pauses(db, -40, 1.2), [(3.0, 4.5)])

    def test_a_still_screen_with_a_drawing_is_fine(self):
        layouts, quiet = settings()["layouts"], [{"start": 1.0, "end": 8.0}]
        self.assertEqual(check.bare_stretches({**PLAN, "graphics": []}, quiet, layouts, 4), [(0.0, 5.0)])
        self.assertEqual(check.bare_stretches({**PLAN, "graphics": [{"record": 0, "frames": 90}]}, quiet, layouts, 4), [])
        self.assertEqual(check.bare_stretches({**PLAN, "clips": [{**c, "layout": "camera"} for c in CLIPS]}, quiet, layouts, 4), [])

    def test_pass_and_every_kind_of_fail(self):
        write_json(self.folder / "edit.json", {})
        corner = {**PLAN, "clips": [{**c, "layout": settings()["default_layout"]} for c in CLIPS]}
        self.new_preview(corner)
        (self.folder / "media" / "graphic-01.mov").touch()
        loud = np.where(np.arange(5 * cut.RATE) % 2, 0.3, -0.3).astype(np.float32)

        def result(black=(), loudness=-14.2, peak=-1.5, frames=150, sound=loud):
            lines = []
            with (mock.patch.object(check, "measure", lambda film: (list(black), loudness, peak)), mock.patch.object(check, "read_audio", lambda *_: sound),
                  mock.patch.object(check, "probe", lambda film: {"streams": [{"codec_type": "video", "nb_frames": str(frames)}]}),
                  mock.patch("builtins.print", lambda *a: lines.append(" ".join(map(str, a))))):
                code = check.run("t")
            return code, "\n".join(lines)

        self.assertEqual(result()[0], 0, result()[1])
        gap = loud.copy()
        gap[cut.RATE:3 * cut.RATE] = 0
        for change, words in (({"black": [(1.0, 1.5)]}, "black picture"), ({"loudness": -19}, "loudness"), ({"peak": 0.2}, "too loud"),
                              ({"frames": 149}, "149 frames"), ({"sound": gap}, "silence at 0:01")):
            code, text = result(**change)
            self.assertEqual(code, 1)
            self.assertIn(words, text)
        write_json(self.folder / "edit.json", {"layouts": [{"start": 6, "end": 7, "layout": "camera"}]})
        self.assertIn("bin/vae timeline t", result()[1])


if __name__ == "__main__":
    unittest.main()

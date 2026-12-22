from contextlib import closing
from datetime import datetime
from io import BytesIO
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from PIL import Image

import artwork_job, broadcast, covers, daily, demo_data
from sources import CN


class CoverHandoff(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.now = datetime(2026, 12, 23, 7, 55, tzinfo=CN)
        clock = patch.object(artwork_job, "clock", return_value=self.now)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        spec = demo_data.edition(self.now)
        self.day = spec["day"]
        with closing(daily.database(self.state / "ledger.sqlite")) as db, db:
            broadcast.init(db)
            db.execute(
                "INSERT INTO issues VALUES(?,?,'ready',NULL)",
                (self.day, json.dumps({"title": spec["rows"][0]["title"]})),
            )
            db.execute(
                "INSERT INTO brief_inputs VALUES(?,?)", (self.day, json.dumps(spec))
            )
        self.folder = self.state / "issues" / self.day
        self.folder.mkdir(parents=True)
        self.path = self.folder / "cover.jpg"
        self.path.write_bytes(b"original")
        self.job = artwork_job.current(self.state)[1]["job"]
        im = Image.new("RGBA", (768, 768))
        im.paste("red", (60, 60, 700, 700))
        buf = BytesIO()
        im.save(buf, format="PNG")
        self.data = buf.getvalue()

    def install(self):
        return artwork_job.install(self.state, self.job, self.data)

    def test_success_is_idempotent(self):
        try:
            covers.font_path()
        except RuntimeError:
            self.skipTest("needs CJK font")
        self.assertTrue(self.install()["installed"])
        with Image.open(self.path) as im:
            self.assertEqual(im.size, (1504, 640))
        self.assertEqual((self.folder / "fallback.jpg").read_bytes(), b"original")
        self.assertTrue(artwork_job.current(self.state)[1]["installed"])
        with self.assertRaises(ValueError):
            self.install()

    def test_bad_inputs_leave_cover_untouched(self):
        with self.assertRaises(ValueError):
            artwork_job.install(self.state, "wrong", self.data)
        with self.assertRaises((ValueError, OSError)):
            artwork_job.install(self.state, self.job, b"truncated")
        for alpha in (0, 255):
            stream = BytesIO()
            Image.new("RGBA", (768, 768), (255, 255, 255, alpha)).save(stream, "PNG")
            with self.assertRaises(ValueError):
                artwork_job.install(self.state, self.job, stream.getvalue())
        with patch.object(covers, "draw", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.install()
        self.assertEqual(self.path.read_bytes(), b"original")

    def test_closed_or_committed_draft(self):
        for hour, minute in [(7, 39), (8, 15), (8, 30)]:
            self.clock.return_value = self.now.replace(hour=hour, minute=minute)
            with self.assertRaises(ValueError):
                self.install()
        self.clock.return_value = self.now
        with closing(daily.database(self.state / "ledger.sqlite")) as db, db:
            db.execute("UPDATE issues SET status='submitting'")
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.path.read_bytes(), b"original")

    def test_cutoff_during_render(self):
        def finish(plan, path, *, artwork):
            Image.new("RGB", (1504, 640)).save(path)
            self.clock.return_value = self.now.replace(hour=8, minute=15)

        with patch.object(covers, "draw", side_effect=finish):
            with self.assertRaises(ValueError):
                self.install()
        self.assertEqual(self.path.read_bytes(), b"original")
        self.assertFalse((self.folder / "fallback.jpg").exists())

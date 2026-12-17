import unittest, tempfile, sys
from pathlib import Path
from mergegauge import analyze, git, render, inventory
from demo import fixture


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.refs = fixture(self.d)

    def runcheck(self, code):
        return analyze(self.d, "main", self.refs, [sys.executable, "-c", code])

    def test_triple(self):
        r = analyze(self.d, "main", self.refs, [sys.executable, "clearance.py"])
        self.assertEqual([x["state"] for x in r["rows"]], ["pass"] * 7 + ["fail"])
        self.assertEqual(len(r["largest"]), 3)
        self.assertTrue(r["rows"][-1]["minimal"])

    def test_conflict(self):
        git(self.d, "switch", "-c", "other")
        (self.d / "bore").write_text("10400")
        git(self.d, "commit", "-am", "other")
        r = analyze(self.d, "main", ["bore", "other"])
        self.assertEqual(r["rows"][-1]["state"], "conflict")
        self.assertTrue(r["rows"][-1]["minimal"])

    def test_isolation(self):
        (self.d / "pin").write_text("dirty")
        (self.d / "untracked").write_text("local")
        before = git(self.d, "show-ref")
        r = self.runcheck(
            "from pathlib import Path; assert not Path('untracked').exists(); Path('untracked').touch()"
        )
        self.assertTrue(all(x["state"] == "pass" for x in r["rows"]))
        self.assertEqual((self.d / "pin").read_text(), "dirty")
        self.assertEqual((self.d / "untracked").read_text(), "local")
        self.assertEqual(before, git(self.d, "show-ref"))

    def test_baseline(self):
        r = self.runcheck("raise SystemExit(3)")
        self.assertEqual(len(r["rows"]), 1)
        self.assertFalse(r["largest"])

    def test_independent_failures(self):
        r = self.runcheck(
            "from pathlib import Path as P; assert int(P('pin').read_text())==10000 and int(P('coating').read_text())==0"
        )
        self.assertEqual(
            [x["refs"] for x in r["rows"] if x["minimal"]], [["pin"], ["coating"]]
        )

    def test_escaped(self):
        self.assertNotIn("<script>", render(self.runcheck("print('<script>')")))

    def test_worktrees(self):
        git(self.d, "worktree", "add", "auxiliary", "pin")
        self.assertEqual(set(inventory(self.d)), {"main", "pin"})

    def test_limit(self):
        with self.assertRaises(ValueError):
            analyze(self.d, "main", ["bad"] * 7)

    def test_recover(self):
        r = self.runcheck(
            "from pathlib import Path as P; assert int(P('pin').read_text())==10000 or int(P('coating').read_text())>0"
        )
        self.assertEqual(r["largest"], [self.refs])
        self.assertTrue(r["rows"][2]["minimal"])

    def test_keep(self):
        r = analyze(
            self.d,
            "main",
            self.refs,
            [sys.executable, "clearance.py"],
            repeat=2,
            keep=["bore", "pin"],
        )
        self.assertEqual(
            r["plans"], [{"include": ["bore", "pin"], "defer": ["coating"]}]
        )
        self.assertEqual(r["merge_calls"], 7)
        self.assertTrue(all(len(row["trials"]) == 2 for row in r["rows"]))
        self.assertEqual(r["rows"][-1]["evidence"][-1]["files"], ["coating"])

    def test_unstable(self):
        counter = self.d / "count"
        code = f"from pathlib import Path; p=Path({str(counter)!r}); exists=p.exists(); p.touch(); raise SystemExit(int(exists and int(Path('coating').read_text())>0))"
        r = analyze(self.d, "main", ["coating"], [sys.executable, "-c", code], repeat=2)
        self.assertEqual(r["rows"][1]["state"], "fail")
        counter.unlink()
        code = f"from pathlib import Path; p=Path({str(counter)!r}); exists=p.exists(); p.touch(); raise SystemExit(int(exists))"
        r = analyze(self.d, "main", ["coating"], [sys.executable, "-c", code], repeat=2)
        self.assertEqual(r["rows"][0]["state"], "unstable")
        self.assertFalse(r["plans"])
        self.assertFalse(r["exhaustive"])

    def test_impossible(self):
        r = analyze(
            self.d, "main", self.refs, [sys.executable, "clearance.py"], keep=self.refs
        )
        self.assertFalse(r["plans"])

    def test_bad_options(self):
        with self.assertRaises(ValueError):
            analyze(self.d, "main", self.refs, keep=["missing"])
        with self.assertRaises(ValueError):
            analyze(self.d, "main", self.refs, repeat=2)

    def test_block(self):
        git(self.d, "checkout", "-qb", "other")
        (self.d / "bore").write_text("10450")
        git(self.d, "commit", "-qam", "other")
        r = analyze(self.d, "main", ["bore", "other", "pin"])
        self.assertEqual(r["rows"][-1]["state"], "blocked")
        self.assertFalse(r["rows"][-1]["minimal"])
        self.assertEqual(r["merge_calls"], 6)

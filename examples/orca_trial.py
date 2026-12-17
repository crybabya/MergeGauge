"""Inject a known fault into a disposable copy of a pinned Orca checkout."""

from pathlib import Path
import sys, tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mergegauge import git, analyze, save, inventory

rev = "25548a9a00ab7f1e8855979bde2aeeebe60627fe"
source = Path(sys.argv[1]).resolve()
assert git(source, "rev-parse", "HEAD") == rev
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    d = root / "trial"
    git(root, "clone", "--no-hardlinks", "--quiet", str(source), str(d))
    git(d, "switch", "-c", "gauge-base", rev)
    for name, num in [("queue", 0), ("retry", 0)]:
        (d / name).write_text(str(num))
    git(d, "add", "queue", "retry")
    git(d, "commit", "-qm", "Synthetic latency budget")
    field = "src/shared/git/commands/git-command-timeout.ts"
    for name in ["preview", "queue", "retry"]:
        w = root / name
        git(d, "worktree", "add", "-q", "-b", name, str(w), "gauge-base")
        if name == "preview":
            path = w / field
            old = path.read_text()
            assert "GIT_MERGE_PREVIEW_TIMEOUT_MS = 15_000" in old
            path.write_text(
                old.replace(
                    "GIT_MERGE_PREVIEW_TIMEOUT_MS = 15_000",
                    "GIT_MERGE_PREVIEW_TIMEOUT_MS = 18_000",
                )
            )
        else:
            (w / name).write_text("3000")
        git(w, "commit", "-qam", name)
    test = """from pathlib import Path
import re
preview=int(re.search(r'GIT_MERGE_PREVIEW_TIMEOUT_MS = ([0-9_]+)',Path('%s').read_text())[1])
total=preview+int(Path('queue').read_text())+int(Path('retry').read_text())
print('Synthetic latency budget',total,'ms vs 22000 ms limit')
raise SystemExit(int(total>22000))
""" % field

    def fingerprint():
        return (
            git(d, "worktree", "list", "--porcelain"),
            git(d, "show-ref"),
            git(d, "status", "--porcelain"),
            git(d, "count-objects", "-v"),
        )

    before = fingerprint()
    refs = [x for x in inventory(d) if x != "gauge-base"]
    assert len(refs) == 3, refs
    r = analyze(d, "gauge-base", refs, [sys.executable, "-c", test])
    save(r, "orca-output")
    assert before == fingerprint()
    assert [x["state"] for x in r["rows"]] == ["pass"] * 7 + ["fail"]
    assert r["rows"][-1]["minimal"]
    print("Verified refs, worktree list, status and object counts.")

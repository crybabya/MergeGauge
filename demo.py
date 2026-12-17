"""Build a real Git history with three individually valid tolerance changes."""

from pathlib import Path
import sys, tempfile
from mergegauge import git, analyze, save


def fixture(d):
    git(d, "init", "-q", "-b", "main")
    changes = {"bore": (10300, 10260), "pin": (10000, 10040), "coating": (0, 20)}
    for name, (v, _) in changes.items():
        (d / name).write_text(str(v))
    (d / "clearance.py").write_text("""from pathlib import Path
bore,pin,film=[int(Path(x).read_text()) for x in ('bore','pin','coating')]
gap=bore-pin-2*film
print(f'Diametral gap {gap} um. Required minimum 200 um.')
raise SystemExit(int(gap<200))
""")
    git(d, "add", ".")
    git(d, "commit", "-qm", "Baseline")
    for name, (_, value) in changes.items():
        git(d, "checkout", "-qb", name, "main")
        (d / name).write_text(str(value))
        git(d, "commit", "-qam", name)
    git(d, "checkout", "-q", "main")
    return list(changes)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        report = analyze(
            d,
            "main",
            fixture(d),
            [sys.executable, "clearance.py"],
            repeat=2,
            keep=["bore", "pin"],
        )
        save(report, "demo-output")
        assert [r["state"] for r in report["rows"]] == ["pass"] * 7 + ["fail"]
        assert report["rows"][-1]["minimal"]
        # Choose a variant against an explicit design constraint, not an inferred root cause.
        for thickness in [11, 10, 5]:
            branch = f"film-{thickness}"
            git(d, "switch", "-qc", branch, "main")
            (d / "coating").write_text(str(thickness))
            git(d, "commit", "-qam", branch)
            result = analyze(
                d,
                "main",
                ["bore", "pin", branch],
                [sys.executable, "clearance.py"],
                repeat=2,
            )
            assert (result["rows"][-1]["state"] == "pass") == (thickness <= 10)
            print(branch, result["rows"][-1]["detail"])
            if thickness == 5:
                save(result, "demo-output/revised")

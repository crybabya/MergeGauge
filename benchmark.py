"""Run clean six-ref workloads against the current and optionally a previous CLI module."""

import importlib.util, sys, tempfile, time
from pathlib import Path
import mergegauge as current


def compare(module, d, refs):
    count = 0
    original = module.git

    def instrument(root, *args, **kwargs):
        nonlocal count
        if args[0] == "merge-tree":
            count += 1
        return original(root, *args, **kwargs)

    module.git = instrument
    start = time.perf_counter()
    try:
        r = module.analyze(d, "main", refs)
    finally:
        module.git = original
    print(
        module.__name__,
        len(r["rows"]),
        "snapshots",
        count,
        "merges",
        round(time.perf_counter() - start, 3),
        "s",
    )
    return [(x["refs"], x["state"]) for x in r["rows"]]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        g = current.git
        g(d, "init", "-q", "-b", "main")
        g(d, "commit", "-qm", "base", "--allow-empty")
        refs = list("abcdef")
        for x in refs:
            g(d, "switch", "-qc", x, "main")
            (d / x).write_text(x)
            g(d, "add", x)
            g(d, "commit", "-qm", x)
        result = compare(current, d, refs)
        assert len(result) == 64
        if len(sys.argv) > 1:
            spec = importlib.util.spec_from_file_location("previous", sys.argv[1])
            old = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(old)
            assert result == compare(old, d, refs)

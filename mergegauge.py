"""MergeGauge: find failures that emerge only when Git branches meet."""

import argparse, html, itertools, json, os, subprocess, sys, tempfile
from pathlib import Path

ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(
    GIT_TERMINAL_PROMPT="0",
    GIT_NO_LAZY_FETCH="1",
    GIT_CONFIG_NOSYSTEM="1",
    GIT_CONFIG_GLOBAL=os.devnull,
    GIT_AUTHOR_NAME="MergeGauge",
    GIT_COMMITTER_NAME="MergeGauge",
    GIT_AUTHOR_EMAIL="local@example.invalid",
    GIT_COMMITTER_EMAIL="local@example.invalid",
)


def git(root, *args, merge=False):
    p = subprocess.run(
        ["git", "-c", "core.hooksPath=" + os.devnull, "-C", str(root), *args],
        text=True,
        errors="replace",
        capture_output=True,
        env=ENV,
        timeout=120,
    )
    if merge and p.returncode == 1:
        return None, p.stdout.partition("\n")[2][:2000]
    if p.returncode:
        raise RuntimeError(p.stderr[:500] or "Git failed")
    return p.stdout.strip()


def inventory(repo):
    entries = []
    for line in git(repo, "worktree", "list", "--porcelain", "-z").split("\0"):
        if line.startswith("branch refs/heads/"):
            entries.append(line[len("branch refs/heads/") :])
    return entries


def check(tree, cmd, timeout):
    with tempfile.TemporaryFile() as out:
        try:
            p = subprocess.run(
                cmd,
                cwd=tree,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                env=ENV,
            )
        except subprocess.TimeoutExpired:
            return "timeout", "Timed out"
        out.seek(max(0, out.tell() - 1600))
        return ("fail" if p.returncode else "pass"), out.read().decode(
            errors="replace"
        ).strip()


def analyze(repo, base, branches, cmd=None, timeout=60, *, repeat=1, keep=()):
    if not 1 <= len(branches) <= 6:
        raise ValueError("Select 1 to 6 candidate refs (up to 64 snapshots).")
    if not 1 <= repeat <= 5 or (not cmd and repeat != 1):
        raise ValueError("Choose 1–5 trials per snapshot with --run.")
    if not set(keep) <= set(branches):
        raise ValueError("Every --keep must name a candidate.")
    refs = [base, *branches]
    if len(set(refs)) != len(refs):
        raise ValueError("Use distinct refs.")
    oids = {
        r: git(repo, "rev-parse", "--verify", "--end-of-options", r + "^{commit}")
        for r in refs
    }
    if len(set(oids.values())) != len(refs):
        raise ValueError("Two refs point to the same commit.")
    rows = []
    with tempfile.TemporaryDirectory(prefix="mergegauge-") as tmp:
        db = Path(tmp) / "db"
        git(
            tmp,
            "init",
            "-q",
            "--object-format=" + git(repo, "rev-parse", "--show-object-format"),
            str(db),
        )
        objects = git(
            repo, "rev-parse", "--path-format=absolute", "--git-path", "objects"
        )
        if "\n" in objects:
            raise ValueError("Unsupported object path")
        (db / ".git/objects/info/alternates").write_text(objects + "\n")
        shallow = Path(
            git(repo, "rev-parse", "--path-format=absolute", "--git-path", "shallow")
        )
        if shallow.exists():
            (db / ".git/shallow").write_bytes(shallow.read_bytes())
        # Every sorted subset has exactly one prefix one element shorter.
        heads = {(): oids[base]}
        errors = {}
        calls = 0
        for size in range(len(branches) + 1):
            if rows and rows[0]["state"] not in ("pass", "clean"):
                break
            for group in itertools.combinations(branches, size):
                if group:
                    prefix = group[:-1]
                    if prefix in errors:
                        errors[group] = errors[prefix]
                    else:
                        parent = heads[prefix]
                        tip = oids[group[-1]]
                        result = git(
                            db, "merge-tree", "--write-tree", parent, tip, merge=True
                        )
                        calls += 1
                        if isinstance(result, tuple):
                            errors[group] = (group, result[1])
                        else:
                            heads[group] = git(
                                db,
                                "commit-tree",
                                result.splitlines()[0],
                                "-p",
                                parent,
                                "-p",
                                tip,
                                "-m",
                                "MergeGauge trial",
                            )
                attempts = []
                if group in errors:
                    failed, log = errors[group]
                    state = "conflict"
                    if group != failed:
                        state = "blocked"
                        log = (
                            "Earlier merge conflict in "
                            + " + ".join(failed)
                            + "\n"
                            + log
                        )
                elif cmd:
                    for _ in range(repeat):
                        with tempfile.TemporaryDirectory(dir=tmp) as wd:
                            git(
                                db,
                                "--work-tree=" + wd,
                                "read-tree",
                                "--reset",
                                "-u",
                                heads[group],
                            )
                            attempts.append(check(wd, cmd, timeout))
                        (db / ".git/index").unlink(missing_ok=True)
                    states = {a for a, _ in attempts}
                    state = attempts[0][0] if len(states) == 1 else "unstable"
                    log = "\n".join(
                        f"Run {i} · {a}  {msg}"
                        for i, (a, msg) in enumerate(attempts, 1)
                    )
                else:
                    state, log = "clean", ""
                rows.append(
                    dict(
                        refs=list(group),
                        state=state,
                        detail=log,
                        trials=[a for a, _ in attempts],
                    )
                )
        # Compare minimal failures to each adjacent passing snapshot before discarding the database.
        by_group = {tuple(r["refs"]): r for r in rows}
        for group, row in by_group.items():
            row["evidence"] = []
            if row["state"] != "fail" or not all(
                q["state"] == "pass"
                for subset, q in by_group.items()
                if set(subset) < set(group)
            ):
                continue
            for ref in group:
                other = tuple(r for r in group if r != ref)
                diff = git(
                    db,
                    "diff",
                    "--no-ext-diff",
                    "--no-textconv",
                    "--name-only",
                    heads[other],
                    heads[group],
                    "--",
                ).splitlines()
                row["evidence"].append(
                    dict(
                        without=ref,
                        files=diff[:20],
                        total=len(diff),
                        detail=by_group[other]["detail"],
                    )
                )
    success = ("clean", "pass")
    for row in rows:
        subset = set(row["refs"])
        row["minimal"] = (
            bool(subset)
            and row["state"] in ("fail", "conflict")
            and all(q["state"] in success for q in rows if set(q["refs"]) < subset)
        )
    winners = [r["refs"] for r in rows if r["state"] in success]
    eligible = [g for g in winners if set(keep) <= set(g)]
    best = max(map(len, eligible), default=-1)
    plans = [
        dict(include=g, defer=[x for x in branches if x not in g])
        for g in eligible
        if len(g) == best
    ]
    return dict(
        version="0.2.0",
        keep=list(keep),
        plans=plans,
        repeat=repeat,
        merge_calls=calls,
        exhaustive=len(rows) == 2 ** len(branches),
        base=base,
        oids=oids,
        mode="test" if cmd else "merge only",
        rows=rows,
        largest=[x for x in winners if len(x) == max(map(len, winners))],
    )


def display(r):
    return " + ".join(r["refs"]) or "Baseline"


def render(report):
    esc = html.escape
    rows = report["rows"]
    good = ("pass", "clean")
    tested = report["mode"] == "test"
    bad = [r for r in rows if r["minimal"]]
    unknown = sum(r["state"] in ("unstable", "timeout", "blocked") for r in rows)
    plans = report["plans"]

    def names(g):
        return esc(" + ".join(g))

    if rows[0]["state"] not in good:
        title = "Baseline " + rows[0]["state"]
    elif not plans:
        title = "No qualifying release"
    elif not plans[0]["defer"]:
        title = "Full set passed" if tested else "Full set merges cleanly"
    else:
        title = (
            f"Hold back {len(plans[0]['defer'])} of {len(report['oids'])-1} branches"
        )
    if unknown:
        title = "Review inconclusive results"
    options = "".join(
        f"""<article><small>OPTION {i}</small><h3>{names(p['include']) or 'Baseline only'}</h3>
    <div>Defer <b>{names(p['defer']) or 'nothing'}</b></div></article>"""
        for i, p in enumerate(plans, 1)
    )

    def evidence(r):
        return "".join(
            f"""<section><strong>Without {esc(item['without'])} · PASS</strong>
        <pre>{esc(item['detail'])}</pre>Changed paths ({item['total']}, first 20)
        <pre>{esc(chr(10).join(item['files']))}</pre></section>"""
            for item in r["evidence"]
        )

    cards = "".join(
        f"""<details {'open' if r['minimal'] else ''}><summary><b class="{r['state']}">{r['state'].upper()}</b> {esc(display(r))} {' · minimal failure' if r['minimal'] else ''}</summary>
    <pre>{esc(r['detail'] or 'No output')}</pre>{evidence(r)}</details>"""
        for r in sorted(rows, key=lambda r: not r["minimal"])
    )
    return f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
    <title>MergeGauge • Decision report</title><style>
    body{{background:#0e1922;color:#edf5ff;font:16px/1.5 system-ui;margin:auto;max-width:900px;padding:5vw;overflow-wrap:anywhere}}
    header,small,b{{font:600 13px monospace;color:#ffb28b}}header,small,.clean,.pass{{color:#8ae6bf}}
    h1{{letter-spacing:-.04em;font-size:clamp(30px,5vw,50px);margin:15px 0}}h2{{font-size:20px;margin-top:28px}}
    .grid{{display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(210px,1fr))}}
    article,details{{padding:16px;background:#192c3c;border-radius:12px}}details{{margin:7px 0}}article{{border-top:3px solid #8ae6bf}}
    section{{border-left:2px solid #8ae6bf;padding-left:14px;margin:16px 0;font-size:14px}}
    summary{{cursor:pointer}}pre{{white-space:pre-wrap;color:#bed3e6}}b{{display:inline-block;min-width:78px}}p{{color:#bfd0db}}
    </style><header>MERGEGAUGE / 0.2 / {esc(report['mode'].upper())}</header><h1>{esc(title)}</h1>
    <p>Base {esc(report['base'])} · {len(rows)} snapshots · {report['merge_calls']} merge attempts · {sum(len(r['trials']) for r in rows)} test runs<br>
    {len(bad)} minimal failures · {unknown} inconclusive or blocked · Required branches {names(report['keep']) or 'none'}</p>
    <h2>{'Largest observed passing sets' if tested else 'Largest clean merges · tests disabled'}</h2>
    <div class=grid>{options or 'No eligible set. Review the results below.'}</div>
    <p>Only committed changes in the listed order were considered. An excluded branch’s code may also be present in another branch.</p>
    <h2>Evidence by combination</h2><p>Every proper subset of a minimal failure succeeded. Changed paths identify differences, not necessarily causes.</p>{cards}
    <details><summary>Exact Git revisions</summary><pre>{esc(json.dumps(report['oids'],indent=2))}</pre></details></html>"""


def save(report, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.html").write_text(render(report), encoding="utf-8")
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    for row in report["rows"]:
        print(
            row["state"].upper().ljust(9),
            display(row),
            "← minimal" if row["minimal"] else "",
        )
    for plan in report["plans"]:
        print(
            "Include:",
            ", ".join(plan["include"]) or "baseline only",
            "| Defer:",
            ", ".join(plan["defer"]) or "none",
        )
    if not report["plans"]:
        print("No qualifying plan. Inspect baseline and required refs.")
    print(out / "report.html")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", type=Path, default=Path.cwd())
    ap.add_argument("--base", default="main")
    ap.add_argument("--out", default="mergegauge-report")
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument(
        "--keep", action="append", default=[], help="Required candidate, repeatable"
    )
    ap.add_argument(
        "--repeat", type=int, default=1, help="1 to 5 fresh executions per snapshot"
    )
    ap.add_argument("--list", action="store_true", help="show local worktree branches")
    ap.add_argument(
        "--worktrees", action="store_true", help="use all other local worktree branches"
    )
    ap.add_argument("refs", nargs="*")
    ap.add_argument(
        "--run", nargs=argparse.REMAINDER, help="trusted test argv, must be last"
    )
    a = ap.parse_args()
    if a.list:
        print(*inventory(a.repo), sep="\n")
        return 0
    if a.worktrees and a.refs:
        ap.error("Choose explicit refs or --worktrees")
    if a.run == [] or a.timeout < 1:
        ap.error("A command and positive timeout are required for tests")
    refs = [x for x in inventory(a.repo) if x != a.base] if a.worktrees else a.refs
    result = analyze(
        a.repo, a.base, refs, a.run, a.timeout, repeat=a.repeat, keep=a.keep
    )
    save(result, a.out)
    return int(any(x["state"] not in ("clean", "pass") for x in result["rows"]))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print("MergeGauge:", exc, file=sys.stderr)
        sys.exit(2)

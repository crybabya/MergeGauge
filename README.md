# MergeGauge

**Every branch passes. Every pair passes. Why did the release fail?**

MergeGauge tests combinations of changes in parallel coding workflows and shows which sets fail together. Run it beside [Orca](https://github.com/stablyai/orca), Codex or any local Git worktrees. Python standard library and Git only.

[Interactive engineering example](docs/index.html) · [Orca trial](docs/orca.html) · [Sample report](docs/clearance.html)

## What changed in 0.2

* Mark essential branches with repeated `--keep` flags. Get every largest observed passing combination that includes them, plus the exact branches to defer. No branch is changed. An empty plan list means no qualifying result.
* Use `--repeat 2` through `--repeat 5` with --run for fresh executions per snapshot. Mixed exit outcomes are unstable. Timeouts and unstable checks cannot qualify as passing or prove a minimal failure. Identical outcomes do not rule out flaky tests.
* Expand the HTML evidence for each minimal test failure to see which files differ when one branch is removed and what the test printed without it. File lists are capped at 20. Reports may contain private paths and test output.
* Cache Git merge prefixes for the duration of one run. In a six-branch synthetic clean merge test, v0.1 used 192 merge-tree calls and v0.2 used 63 with identical outcomes on 64 snapshots. This counts Git operations only. Run `python3 benchmark.py` or supply a trusted previous mergegauge.py as the first argument to compare both. Test execution still scales exponentially.
* Open [the revised example](docs/revised.html). With bore and pin required, the original design must defer coating. The demo creates actual alternative commits for 11, 10 and 5 µm per side. Their full gaps were 198, 200 and 210 µm. Only this example has a thickness model. General projects receive branch-level plans, not automatic code edits.

## Try it in 30 seconds

Use Python 3.10+ and Git 2.38+ on Linux or macOS. Verified on Linux with Python 3.12 and Git 2.56.1. No package installation.

```sh
python3 demo.py
python3 -m unittest -v
```

Open demo-output/report.html in a browser. Open docs/index.html for a self-contained interactive version of the example.

| Merge | Clearance | Result at ≥200 µm |
|---|---:|---|
| Original design | 300 µm | Pass |
| Bore reduction, pin increase or coating alone | 260 µm | All three pass |
| Any two changes | 220 µm | All three pass |
| All three | 180 µm | Fail |

The demo builds a disposable Git repository with three commits on separate branches. Reducing the bore by 40 µm, increasing the pin by 40 µm and adding 20 µm of coating on each side consume 120 µm together. Git reports no text conflict. The engineering constraint catches it. These are synthetic design changes, not physical test results.

## Use in a project

Run from your project. Point MG to the downloaded script outside the working tree. Commit changes you want included. Verify the branch names before testing.

```sh
MG=/absolute/path/to/mergegauge.py
python3 "$MG" --list
python3 "$MG" --base main feature-a feature-b feature-c
python3 "$MG" --base main --keep feature-a --repeat 2 feature-a feature-b feature-c --run python3 -m unittest discover -s tests
python3 "$MG" --base main --worktrees --timeout 90 --run python3 -m unittest discover -s tests
```

The first command lists checked-out local branches. The second checks merge conflicts only. The third protects feature-a and runs tests twice. The last executes a trusted command for the baseline and every clean combination of other named worktrees. Use explicit refs instead of --worktrees to control order and membership. Detached heads are omitted from discovery but their hashes can be given explicitly. Place --run last. No shell expansion is performed by the tool.

Read mergegauge-report/report.html or report.json. Use --out to choose a fresh directory. Later runs overwrite those two report files. A conflict blocks later extensions of the same ordered prefix. Other subsets still run. Exit 0 means all requested checks passed, 1 means a conflict, timeout or failing check, and 2 means a usage or execution error. A broken baseline stops the run. CI treats even a failing subset later repaired by another branch as a finding.

## Orca integration

For any trusted local project managed by Orca, keep the script available at a stable path and add a tab to the project's orca.yaml. Merge with existing defaultTabs. Review any startup command before approving it.

```yaml
defaultTabs:
  - title: Agent
  - title: MergeGauge
    command: python3 /absolute/path/to/mergegauge.py --list
```

For contributors to Orca itself, integration/orca.patch installs the script and adds a discovery tab to **Orca's own development repository**. It does not change the distributed Electron UI. From a clean checkout of stablyai/orca at 25548a9a00ab7f1e8855979bde2aeeebe60627fe, run the following with the absolute patch path.

```sh
git apply --check /path/to/integration/orca.patch
git apply /path/to/integration/orca.patch
python3 config/scripts/mergegauge.py --list
```

The tab lists candidates only. Run tests explicitly in a trusted environment. Orca remains the property of its contributors. See docs/ORCA-LICENSE for original configuration context. This project is independent and unaffiliated.

## How it works

1. Resolve refs once to exact commits. Keep only committed content.
2. Create a temporary Git database that reads existing objects via Git alternates. Build virtual merges in input order with merge-tree and commit-tree. No checkout, stash or branch reset in the source repository.
3. For --run, materialize each clean result into a fresh directory and run the selected check. No dependencies from ignored files or node_modules are copied.
4. Enumerate all subsets, including supersets of failed combinations. Label a failure minimal only when **all proper subsets** succeeded. Return all largest passing sets. A plan minimizes the number of deferred candidate refs among observed successful outcomes subject to required refs. If any subset is uncertain, a better solution may exist. A minimal set is evidence of interaction under the chosen check, not proof of a particular root cause.

## Boundaries and trust

- Maximum six refs, 64 snapshots. One merge order only. A single fixed order cannot represent every release. Dependent branches can contain each other's changes. Repeat flaky tests independently.
- The working directory is temporary, **not a sandbox**. Only use trusted repositories and commands. Test programs can access the host, network, inherited non-Git environment and other files. Use a disposable isolated runner without secrets for external code. The timeout applies to each direct test process and may leave descendants. Reports include branch names, hashes and up to 1,600 trailing bytes of test output. Review before sharing.
- Use local complete history and self-contained checks. Tests requiring Git metadata, submodules, LFS, system configuration or installed dependencies may need a separate build step. An empty test suite can return success. Check that the test command actually exercises your invariant.
- The measurements below establish behavior on fixtures. There is no comparative claim about other tools, production performance or real-world detection rates.

## Reproduce the Orca trial

Run `python3 examples/orca_trial.py /path/to/pinned/orca` with a clean local copy at the commit above and several GB free. The script copies the repository. It changes the real preview timeout constant on one temporary branch and adds two synthetic latency costs on independent branches. A deliberately chosen 22,000 ms budget passes seven snapshots and fails at 24,000 ms for all three. These are arithmetic test inputs, not measured Orca latency or a discovered defect. The script verifies Git refs, object counts, status and worktree list on the disposable trial repository. The desktop app is not required or exercised.

## Publishing your copy

The ZIP contains the repository contents including hidden workflows. After extraction, review the MIT license, workflow and examples. Create an empty GitHub repository under your account, then run these commands in the extracted directory with your own remote.

```sh
git init -b main
git add .
git commit -m "Release MergeGauge 0.2.0"
git remote add origin https://github.com/YOUR-ACCOUNT/mergegauge.git
git push -u origin main
```

Optional GitHub Pages source: main branch, /docs folder. The demo works without a backend. The included workflow runs on pushes and pull requests. It has been supplied for GitHub and has not been run on hosted runners yet.

MIT · Maintainer release 0.2.0

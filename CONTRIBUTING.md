# Contributing and releases

Contributions are welcome, whether that's a bug report, a bug fix, a new feature, or a documentation
improvement. `main` is the only source of releases. Every change lands there through a reviewed,
squash-merged PR. There are no release branches: a fix for a released version ships as the next version.

## Opening a PR

1. If you don't have write access to this repository, fork it and open the PR from your fork; maintainers
   can push a branch directly and skip forking. Long-lived branches aren't needed either way — a PR is
   expected to be reviewed and merged (or closed) in a reasonable time.
2. Run `uv run ruff check .` and `uv run pytest` locally, then open a PR against `main`. CI (lint, unit
   tests, the Docker integration suite, and a packaging check) must pass before merge.
3. Add exactly one type label: `breaking`, `feature`, `fix`, or `internal`.
   Also add `behavior` if the PR changes prompts, scoring, or anything else that moves results.
   The `PR labels` check enforces the type label, and requires `behavior` when `prompts/`, `rewards.py`, or `orchestrator.py` change.
   (If you can't add labels yourself, a maintainer will add the right one during review.)
4. A code owner reviews the PR (see `.github/CODEOWNERS`) and merges it once CI is green and the label
   requirements above are met.

To try a branch before it's merged:

```bash
uv add "harbor-fairness-agent @ git+ssh://git@github.com/JetBrains/fairness-agent.git@my-branch"
```

That's fine for experiments. A consumer's `main` should only pin released versions (see the README's
"Installing a release" section), not a branch install.

## Versions

The version comes from the git tag through `hatch-vcs`; nobody edits it by hand.
A checkout on tag `v0.2.0` builds `0.2.0`; anything else builds a dev version such as
`0.2.1.dev3+g1a2b3c4`, which is a label only and doesn't identify the code exactly.

SemVer, and under 0.x breaking and behavior changes bump the minor version, everything else the patch.
The public contract is:

1. The import path `harbor_fairness_agent.fairness_agent:FairnessAgent` and its kwargs.
2. The supported inner-agent kinds.
3. The artifact layout and the JSON shapes of `summary.json`, `analysis.json`, and `usage.json`.

## Cutting a release

Maintainers only. If `main` has unreleased changes they release every Monday; a team that needs
its change sooner asks in its PR.

```bash
git switch main && git pull
git tag -a v0.2.0 -m "v0.2.0"
git push origin v0.2.0
```

Push the tag from git; don't use "Draft a new release" in the GitHub UI. The UI creates the release itself,
and the pipeline's `github-release` job then finds it already published.

`release.yml` then runs, each job after the previous one passes:

1. `checks`: the full CI.
2. `build`: fails unless the tag is `vX.Y.Z` (or `vX.Y.ZrcN`), the commit is on `main`, and `dist/`
   holds exactly one wheel and one sdist with the tag's version. Writes `SHA256SUMS`.
3. `github-release`: creates the immutable GitHub Release with generated notes, the wheel, the sdist, and
   `SHA256SUMS`.

A release candidate tag (`v0.3.0rc1`) runs jobs 1–2 and skips the GitHub Release. Use one to try the pipeline
before the real tag.

If a job fails:

- `build` or earlier: nothing was published. Fix it on `main` and tag the next patch (tags can't be moved).
- `github-release` for a transient reason: use "Re-run failed jobs". Reruns reuse the build artifacts, so
  the files are byte-identical.
- A version turns out broken after its GitHub Release is out: delete the release and its tag, say so if
  anyone may already depend on it, fix it on `main`, and tag the next patch.

## Distribution

Releases are published only as GitHub Release assets (wheel, sdist, `SHA256SUMS`) on the
[Releases page](https://github.com/JetBrains/fairness-agent/releases). There is no separate package
index: consumers either install the wheel directly from a release asset URL, or pin the sdist/wheel as a
direct URL dependency in their own `pyproject.toml` (see the README's "Installing a release" section).

Runtime dependencies must resolve from PyPI alone: a published wheel keeps only `Requires-Dist`, not
`[tool.uv.sources]`. CI's `package` job installs the built wheel into an empty venv from PyPI to check this.

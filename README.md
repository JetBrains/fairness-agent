# Harbor Fairness Agent

[![JetBrains Research](https://jb.gg/badges/research.svg)](https://www.jetbrains.com/research/)

A Harbor agent that wraps a coding agent in a feedback loop with a hint agent, producing a **fairness** signal: was the task just difficult, ambiguous or had unfair tests?
It works as follows:

1. Run a coding agent (e.g. Claude Code) on this task and try to complete it
2. Run the tests. If passing, stop
3. If failing, spin up another “hint agent” to analyze the failure, and produce a very minimal hint
4. Give the coding agent this hint and try again
5. Repeat

```
       ┌──────────────┐    attempt    ┌──────────┐
   ┌──▶│ coding agent │──────────────▶│ test.sh  │
   │   └──────────────┘               └────┬─────┘
   │                                pass ◀─┴─▶ fail
   │                                 │          │
   │                                done        ▼
   │   hint                             ┌──────────────┐
   └────────────────────────────────────│  hint agent  │
                                        └──────────────┘
```
## Setup

Requires Python 3.14 or later and Harbor 0.25 or 0.26. The development lock pins Harbor
0.26 for reproducible tests.

1. Clone the project
2. Run `uv sync` (installs the dev tools too: pytest and the ruff linter)

Before opening a PR, lint and test:

```bash
uv run ruff check .          # lint; add --fix to apply the automatic fixes
uv run pytest                # unit tests; add -m integration for the Docker suite
```

Editors with a ruff integration (PyCharm, VS Code) pick up the same settings from `pyproject.toml`.

LLM traffic goes through whatever OpenAI/Anthropic-compatible proxy or endpoint you configure (see
[Usage](#usage)): the provider's own API directly, or a self-hosted proxy such as
[LiteLLM](https://github.com/BerriAI/litellm) if you want a single gateway in front of multiple
providers/models. Set the matching API key in the host environment and pass it to the agent container with
`--ae`, as in the examples below.

## Installing a release

Releases are published as [GitHub Releases](https://github.com/JetBrains/fairness-agent/releases),
each with a wheel, an sdist, release notes, and a `SHA256SUMS` file. There is no separate package index.

1. **Pick a version** from the [Releases page](https://github.com/JetBrains/fairness-agent/releases)
   and note the wheel or sdist asset URL.

2. **Add it as a direct URL dependency:**

   ```bash
   uv add "https://github.com/JetBrains/fairness-agent/releases/download/v0.2.0/harbor_fairness_agent-0.2.0-py3-none-any.whl"
   ```

   Harbor comes with it as a dependency, so `uv run harbor run -a harbor_fairness_agent.fairness_agent:FairnessAgent ...`
   works as in [Usage](#usage). To upgrade, change the URL to the asset from the new version.

3. **Verify the download** against `SHA256SUMS` from the same release if your environment requires it:

   ```bash
   sha256sum --check SHA256SUMS
   ```

Release candidates (`0.3.0rc1`) only exercise the build pipeline and get no GitHub Release.
See [CONTRIBUTING.md](CONTRIBUTING.md) for how releases are cut.

## Usage

`FairnessAgent` is a regular Harbor agent, selected with `-a <import path>`. Currently, we support the
following inner agents:
- Claude Code (`inner_agent_kind=harbor.claude_code`)
- Codex (`inner_agent_kind=harbor.codex`)

Pass `--disable-verification`: the loop runs `tests/test.sh` itself, and the outer verifier would run the same
tests once more after the last iteration. Scale `--timeout-multiplier` with `max_iterations`, since every
iteration is a full coding-agent turn.

### Claude (local)

```bash
uv run harbor run \
  -p tests/fixtures/example-task \
  -a harbor_fairness_agent.fairness_agent:FairnessAgent \
  --ak inner_agent_kind=harbor.claude_code \
  --ak max_iterations=3 \
  --ae ANTHROPIC_BASE_URL="$ANTHROPIC_BASE_URL" \
  --ae ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" \
  --disable-verification \
  --timeout-multiplier 6
```

`ANTHROPIC_BASE_URL` defaults to `https://api.anthropic.com` if unset; point it at your own LiteLLM
instance (or any other Anthropic-API-compatible proxy) instead if you route LLM traffic through one.

### Codex (local)

```bash
uv run harbor run \
  -p tests/fixtures/example-task \
  -a harbor_fairness_agent.fairness_agent:FairnessAgent \
  -m openai/gpt-5.2-codex \
  --ak inner_agent_kind=harbor.codex \
  --ak max_iterations=3 \
  --ak version=0.121.0 \
  --ae OPENAI_BASE_URL="$OPENAI_BASE_URL" \
  --ae OPENAI_API_KEY="$OPENAI_API_KEY" \
  --disable-verification \
  --timeout-multiplier 6
```

`version=0.121.0` pins a known-working Codex CLI release; newer versions haven't been validated against
this agent yet, so check that pin before bumping it.

`OPENAI_BASE_URL` defaults to `https://api.openai.com/v1` if unset; point it at your own LiteLLM instance
(or any other OpenAI-API-compatible proxy) instead if you route LLM traffic through one.

Web tools are disabled by default for both supported inner agents. Pass `--ak disable_web_tools=false` to
enable them.

By default a passing attempt gets no analysis. Pass `--ak analyze_passing_attempt=first` to also analyze a
task that passes on the first attempt, or `--ak analyze_passing_attempt=any` to analyze whichever attempt
passes (also one that needed hints). The default is `never`.

Tasks with `network_mode = "allowlist"` block every host they do not name, including any LLM proxy you use.
Add `--allow-agent-host <your-proxy-host>` to such runs.

### Details
Every hint iteration produces the following "fairness analysis":

1. **Problem diagnosis:** What went wrong? Why did the agents implementation not pass the tests?
2. **Hint:** A small hint that was provided to the coding agent.
3. **Instruction analysis:** An analysis of whether the instruction was reasonable given the tests. This gives an explanation as to whether the problem was that the agent made a mistake or the task was unfair.
4. **Classification:** Whether this hint had to be given because of an agent mistake or because of an unfair task.

With `analyze_passing_attempt` set, a passing attempt gets an analysis too. It has no hint. Its problem
diagnosis explains why the tests pass and starts with `WEAK TESTS:` or `TESTS OK:`, depending on whether a
wrong or trivial implementation would pass as well. Its classification is `fair_task`, `unfair_task` (the
tests check unstated behavior and the attempt passed by a lucky guess or thanks to a hint) or `unsure`.

### Artifacts

Each run lands under `./jobs/<job-name>/` (override with `--jobs-dir`). The per-iteration artifacts live a few levels deeper:

```
jobs/<job-name>/<task>__<trial-id>/artifacts/iterations/
  summary.json          # final pass/fail, iteration count, all analyses
  0/                    # one directory per iteration (0, 1, 2, ...)
    diff.patch          # coding agent's git diff at end of this iteration
    test-stdout.txt     # stdout from test.sh
    test-stderr.txt     # stderr from test.sh
    exit-code.txt       # test.sh exit status; canonical rewards determine pass
    hint.md             # rendered hint
    analysis.json       # structured "fairness analysis" in json format.
  1/
    ...
```

`hint.md` and `analysis.json` are only present for failing iterations (the passing iteration has no hint to
produce), unless `analyze_passing_attempt` asks for an analysis of the passing one.

### Diagnostic scope

This loop is diagnostic. It restores repository state and removes uploaded tests before solver
continuation, but solver and hint still share a sandbox. Independent scope and full-package
reviews must use fresh environments and conversations. A passing diagnostic is not a fairness
certification.

Repository cleanup preserves ignored files, including dependencies preinstalled in `.venv` or
`node_modules`. Tracked and non-ignored untracked solver changes are restored after each attempt.
Ignored files remain in place; the loop does not restore their contents if a test changes them.
Each `diff.patch` includes tracked changes and non-ignored new files. Capture uses a temporary
Git index and leaves the solver's index unchanged.

The loop clears stale reward files and reads canonical rewards with JSON precedence. An empty,
malformed, missing, boolean, or nonfinite reward is invalid. A solver passes only when `test.sh`
exits zero and all reward values equal one. A valid zero reward is a completed failure, not a
missing-evidence error. `all-usage.json` and the outer `AgentContext` include hint usage; incomplete
totals remain unknown. The existing per-attempt usage records remain coding-only.

### Contact

Open a [GitHub issue](https://github.com/JetBrains/fairness-agent/issues) with questions, bug
reports, or feature requests.

## License

[MIT](LICENSE)

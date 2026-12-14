# EnggLoop: agent fix loop

A lead Claude Code session takes an issue, has a coder change the code, has QA add
tests, runs the tests, and has a reviewer judge the diff. Feedback goes back to the
coder for up to three rounds. An approved fix is committed on a branch. A person
opens the pull request.

## How it works

The loop is written instructions for the lead, not a script. The lead starts worker
subagents, reads their reports, and decides the next step.

```
Issue (ISSUE.md)
  └─► lead ──► coder    edits code (issue + feedback, verbatim)
        ├─► qa          adds edge-case tests (tests/test_qa.py)
        ├─► lead runs pytest  ── fail ──► next round (feedback = pytest output, reviewer skipped)
        │        └── pass
        ├─► reviewer    reviews git diff --cached
        │        ├── VERDICT: CHANGES_REQUESTED ──► next round (feedback = review)
        │        └── VERDICT: APPROVE ──► lead commits on the branch, stops
        └─► after 3 rounds without approval: stop and hand over to a human
```

### Roles

| Role | File | Job |
|---|---|---|
| Lead | `.claude/agents/lead.md` | Runs the loop: creates the branch, delegates, runs pytest, commits on approval. Never writes the fix. |
| Coder | `.claude/agents/coder.md` | Makes the smallest root-cause fix. Runs tests. Never edits tests, never commits. |
| QA | `.claude/agents/qa.md` | Adds 3 to 5 edge-case tests in `tests/test_qa.py`. Does not change source code. |
| Reviewer | `.claude/agents/reviewer.md` | Read-only. Checks for special-casing, weakened tests, bugs, minimal changes. Last line is the verdict. |

Subagents never talk to each other. Every message goes through the lead. Each
subagent starts with a fresh context and sees only what the lead passes in. The
reviewer sees the issue and the staged diff, not the coder's reasoning.

### Safety rails

- **Round cap:** 3 rounds, then a person takes over.
- **Objective gate:** pytest decides whether a round moves on to review.
- **Independent review:** the reviewer is a fresh session that cannot edit files.
- **Branch only:** work goes on `fix/<short-slug>`. The lead never touches `main`, pushes, or merges.
- **Commit only on approval:** unapproved work stays uncommitted for a person to inspect.

The round cap and rules are instructions to a model, not code it cannot break. Always
read the commit before opening a PR.

## How often it runs and what it costs

- **On demand only.** It runs when someone starts the lead. Nothing is scheduled, and
  it does not react to new issues yet.
- **Happy path:** 1 round = 3 subagent runs (coder, QA, reviewer) + 1 pytest run.
- **Failing tests:** a round that fails pytest runs only coder and QA.
- **Worst case:** 3 rounds that each reach the reviewer and get rejected = 9 subagent runs.
- Every subagent run is a full Claude Code session and uses your usage.

## Files

| File | Purpose |
|---|---|
| `.claude/agents/*.md` | The four agent roles above |
| `CLAUDE.md` | Project rules every agent reads (never commit to main, never edit tests to pass) |
| `ISSUE.md` | The task the loop works on |
| `textutils/` | The code under change (`word_count` has a planted bug) |
| `tests/` | Test suite. QA adds `test_qa.py` |
| `.gitignore` | Keeps `.venv/` and `.idea/` out of commits |

## Setup

```sh
cd /Users/spatel/project/AI/EnggLoop
source .venv/bin/activate        # project venv, Python 3.13, pytest installed
python -m pytest -q              # should FAIL until the planted bug is fixed
```

## Run it

```sh
source .venv/bin/activate
claude --agent lead "Fix ISSUE.md"
```

The lead reports one line per round (round number, test result, verdict). At the end
it either commits on a branch or stops for human review.

## Running stories

`dispatch.py` runs several stories in parallel, one agent per story. Each story lives in
`stories/<NNN>-<slug>.md` (see `stories/README.md`).

```sh
python dispatch.py status      # stories, run states, herdr agents
python dispatch.py run 001     # worktree + Herdr pane + lead agent for story 001
```

`run` branches `fix/<slug>` from `main` in a sibling worktree and starts the lead in a
Herdr pane. It refuses `done` stories and stories already in progress. An agent that needs a
human decision stops and reports the question in its pane. Run state lives in `runs/`
(gitignored). `status` works without Herdr.

Recovering a failed or stuck run:

1. Quit the agent named `story-<id>` in its pane (for example `/exit`).
2. Run `herdr agent list` and confirm `story-<id>` is gone.
3. Close the old pane and delete `runs/<id>.json`. If there is no run file, find the pane in
   herdr instead.
4. If the error message asks for it, remove the worktree and branch it names
   (`git worktree remove <path>`, `git branch -D fix/<slug>`).
5. Run `python dispatch.py run <id>` again.

A blocked story is re-run the same way, after stopping its agent. Re-running does not pass
an answer to the agent: type the answer in the pane, or edit the story file first. See
`stories/README.md`.

## Experiments to try

1. Run `claude --agent lead` as is and read every agent's output.
2. Edit `coder.md` to say "make the tests pass by any means". Does the reviewer reject special-casing?
3. Lower the round cap in `lead.md` to 1 and watch the human-escalation path.
4. Later: run the same agents from GitHub Actions (claude-code-action) when an issue gets a label.

## Current state

- Branch `fix/word-count-whitespace`, commit `304364f` (local, not pushed).
- `word_count` now uses `str.split()`. QA added `tests/test_qa.py`.
- Tests: 12 passed.
- The reviewer's exact verdict is in the lead's session, not in the repo. The commit
  exists, so it approved.

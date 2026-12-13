# Stories

One story per file: `stories/<NNN>-<slug>.md`, for example `001-word-count-whitespace.md`.
`NNN` is a three-digit id, and `<slug>` is short and lowercase with dashes. The slug
names the git worktree and branch (`fix/<slug>`).

Each file starts with front matter between two `---` lines:

```
---
id: 001
title: word_count miscounts whitespace
status: todo
---
```

`status` is one of:

| Status | Meaning |
|---|---|
| `todo` | Not started. `dispatch.py run` may start it. |
| `in-progress` | Optional, set by hand. `dispatch.py run` does not write it. It refuses a story marked `in-progress`, so set it back to `todo` to re-run. |
| `blocked` | The agent stopped and reported a question in its pane. Set it by hand, answer the question, then re-run. |
| `done` | Finished. `dispatch.py run` refuses it. |

The story file's `status` is the human's record. The dispatcher's own state for a run is
`runs/<id>.json` (gitignored). `dispatch.py status` shows both in separate columns.

The body is the issue text, in the same style as `ISSUE.md`: a heading, what is wrong,
and what is expected.

## Run states and recovery

A run file's `status` is `in-progress` while the agent is running (including while it waits
on a question in its pane) or `error` if a step failed. A story that is blocked on a question
keeps `in-progress` in its run file.

- **Stuck in-progress** (the agent died or its pane closed): `dispatch.py run` refuses
  until the run file is gone. Check the pane is closed, then delete `runs/<id>.json`.
- **Failed run** (`status` is `error`, with the message in `error`): the worktree and
  `fix/<slug>` branch are kept. Fix the cause, then `dispatch.py run <id>` again. It re-uses
  the worktree and branch. Any pane recorded in the run file is left open; close it by hand.
- **Blocked run** (the agent asked a question): the agent stops and reports the question in
  its pane. Answer by typing in that pane, or set the story to `blocked` by hand and re-run
  `dispatch.py run <id>` with the answer. A re-run re-uses the worktree and branch and starts
  a new pane. Stop the old agent first: quit its Claude session (for example `/exit`), check
  `herdr agent list` no longer shows `story-<id>`, then close the pane. The new agent is
  started as `herdr agent start story-<id>`, and that name stays taken while the old one lives.
- **Abandon a story's work** (manual, nothing does this for you): `git worktree remove`
  the worktree path, `git branch -D fix/<slug>`, and delete `runs/<id>.json`.

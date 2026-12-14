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
| `blocked` | The agent stopped and reported a question in its pane. Set it by hand, answer in the pane or edit the story, then re-run. |
| `done` | Finished. `dispatch.py run` refuses it. |

The story file's `status` is the human's record. The dispatcher's own state for a run is
`runs/<id>.json` (gitignored). `dispatch.py status` shows both in separate columns.

The body is the issue text, in the same style as `ISSUE.md`: a heading, what is wrong,
and what is expected.

## Run states and recovery

A run file's `status` is `in-progress` while the agent is running (including while it waits
on a question in its pane) or `error` if a step failed. A story that is blocked on a question
keeps `in-progress` in its run file.

- **Recover a stuck or failed run** (the agent died, its pane closed, or `status` is `error`):
  1. Stop the agent named `story-<id>`: quit it in its pane (for example `/exit`).
  2. Run `herdr agent list` and confirm `story-<id>` is gone.
  3. Close the old pane. If there is no `runs/<id>.json`, find the pane in herdr instead.
  4. Delete `runs/<id>.json`.
  5. If the error message says the worktree or branch exists, run the `git worktree remove`
     and `git branch -D` commands it gives.
  6. Run `dispatch.py run <id>` again.

  Without a run file, `dispatch.py run` refuses while the worktree or `fix/<slug>` branch
  still exists, and it names the commands to remove them.
- **Blocked run** (the agent asked a question): the agent stops and reports the question in
  its pane. Re-running does not pass an answer to the agent. Either type the answer in that
  pane, or edit the story file, then re-run `dispatch.py run <id>`. Before re-running, stop
  the old agent as in the steps above, so `story-<id>` is free. A re-run re-uses the
  worktree and branch and starts a new pane.
- **Abandon a story's work** (manual, nothing does this for you): `git worktree remove`
  the worktree path, `git branch -D fix/<slug>`, and delete `runs/<id>.json`.

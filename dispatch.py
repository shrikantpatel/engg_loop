#!/usr/bin/env python3
"""Run user stories through the lead agent loop, one git worktree and Herdr pane each.

    python dispatch.py status      show stories, run states, herdr agents
    python dispatch.py run <id>    start the lead agent for one story in its own pane

Stdlib only. See README.md ("Running stories") and stories/README.md.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
TIMEOUT_SECONDS = 120
FRONT_KEY = re.compile(r"^([a-z_]+):\s*(.*?)\s*$")
# Ids name runs/<id>.json and slugs name the branch and worktree path, so keep them plain.
STORY_ID = re.compile(r"[0-9]+")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]*")


class DispatchError(Exception):
    """A step failed; the message says which command and why."""


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def norm_id(value: str) -> str:
    """Compare story ids without leading zeros, so '1' and '001' match."""
    return str(value).strip().lstrip("0") or "0"


def parse_front_matter(text: str) -> dict[str, str]:
    """Return the `key: value` lines between two `---` fences, or {} if there are none."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    meta: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return meta
        match = FRONT_KEY.match(line)
        if match:
            meta[match.group(1)] = match.group(2)
    return {}  # no closing fence


def load_stories(stories_dir: Path) -> list[dict]:
    """Read every stories/<NNN>-<slug>.md file (README.md excluded), sorted by name."""
    stories = []
    if not stories_dir.is_dir():
        return stories
    for path in sorted(stories_dir.glob("*.md")):
        if path.name == "README.md":
            continue
        meta = parse_front_matter(path.read_text(encoding="utf-8"))
        prefix, _, slug = path.stem.partition("-")
        story_id = meta.get("id") or prefix
        slug = slug or path.stem
        if not STORY_ID.fullmatch(story_id) or not SLUG.fullmatch(slug):
            print(f"warning: skipping {path.name}: id must be digits and the slug "
                  "lowercase letters, digits and dashes", file=sys.stderr)
            continue
        stories.append({
            "id": story_id,
            "title": meta.get("title", ""),
            "status": (meta.get("status") or "todo").lower(),
            "slug": slug,
            "file": path.name,
            "path": path,
        })
    return stories


def find_story(story_id: str, stories_dir: Path) -> dict:
    for story in load_stories(stories_dir):
        if norm_id(story["id"]) == norm_id(story_id):
            return story
    raise DispatchError(f"no story with id {story_id} in {stories_dir}")


def run_path(repo: Path, story_id: str) -> Path:
    return repo / "runs" / f"{story_id}.json"


def read_run(repo: Path, story_id: str) -> dict | None:
    path = run_path(repo, story_id)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DispatchError(f"corrupt run file {path}: {exc}") from exc


def write_run(repo: Path, story_id: str, state: dict) -> None:
    path = run_path(repo, story_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def check_runnable(story: dict, run: dict | None) -> str | None:
    """Return a reason the story must not start, or None if it may run."""
    if story["status"] == "done":
        return f"story {story['id']} is done"
    if story["status"] == "in-progress":
        return f"story {story['id']} is already in-progress"
    # A blocked story has stopped on a question, so its run file may still say in-progress.
    if run and run.get("status") == "in-progress" and story["status"] != "blocked":
        return f"a run for story {story['id']} is already in-progress (pane {run.get('pane')})"
    return None


def _exec(cmd: list[str], cwd: Path | None = None) -> str:
    """Run a command, return stdout, raise DispatchError with stderr on any failure."""
    shown = " ".join(cmd)
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT_SECONDS
        )
    except subprocess.TimeoutExpired as exc:
        raise DispatchError(f"`{shown}` timed out after {TIMEOUT_SECONDS}s") from exc
    except OSError as exc:
        raise DispatchError(f"could not run `{cmd[0]}`: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise DispatchError(f"`{cmd[0]} {' '.join(cmd[1:3])}` failed (exit {proc.returncode}): {detail}")
    return proc.stdout


def build_prompt(repo: Path, story: dict, worktree: Path) -> str:
    lead = repo / ".claude" / "agents" / "lead.md"
    issue = story["path"]
    return (
        f"Act as the TECH LEAD described in {lead} (read it first; it is not in this worktree). "
        f"The issue file is {issue} (in the main repo). "
        f"Work only in this worktree: {worktree}. Do not edit files outside it. "
        "If you need a human decision, stop and say exactly what you need in your final "
        "message; the human will read it in the Herdr pane."
    )


def _branch_exists(repo: Path, branch: str) -> bool:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
            cwd=repo, capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return False  # git cannot be checked; `git worktree add` will report the real error
    return proc.returncode == 0


def _fail(repo: Path, story_id: str, state: dict, message: str,
          agent_started: bool = False) -> DispatchError:
    """Record an error in the run file and return the error to raise. Never raises itself."""
    if agent_started:
        message += (f" (agent {state['agent']} may still be running; quit it in its pane, "
                    f"then confirm with `herdr agent list` that {state['agent']} is gone "
                    "before re-running)")
    if state.get("pane"):
        message += f" (pane {state['pane']} was left open; close it by hand)"
    state.update(status="error", error=message, updated=now_iso())
    try:
        write_run(repo, story_id, state)
    except Exception as exc:  # the run file is lost; tell the user where to recover by hand
        print(f"warning: could not write {run_path(repo, story_id)}: {exc}", file=sys.stderr)
        pane = f"pane {state['pane']}, " if state.get("pane") else ""
        print(f"recover by hand: {pane}run file {run_path(repo, story_id)}, "
              f"worktree {state['worktree']}, branch {state['branch']}", file=sys.stderr)
    return DispatchError(message)


def _leftover_error(story_id: str, worktree: Path, branch: str, repo: Path,
                    cause: str | None = None) -> DispatchError:
    """Name only the leftovers that still exist, and the commands that remove them."""
    worktree_exists = worktree.exists()
    branch_exists = _branch_exists(repo, branch)
    found = []
    steps = []
    if worktree_exists:
        found.append(f"worktree {worktree}")
        steps.append(f"`git worktree remove {worktree}`")
    if branch_exists:
        found.append(f"branch {branch}")
        steps.append(f"`git branch -D {branch}`")
    message = f"no run file for story {story_id}, but {' and '.join(found)} already exists. "
    if worktree_exists:  # only a worktree can have an agent working in it
        message += ("Delete the old pane first if there is one, and stop agent "
                    f"story-{story_id} (check with `herdr agent list`). ")
    message += f"Then remove the leftovers by hand: {' and '.join(steps)}. Then re-run."
    if cause:
        message += f" git said: {cause}"
    return DispatchError(message)


def run_story(story_id: str, repo: Path = REPO) -> dict:
    """Create the worktree and pane, start the agent, and record runs/<id>.json."""
    story = find_story(story_id, repo / "stories")
    run = read_run(repo, story["id"])
    reason = check_runnable(story, run)
    if reason:
        raise DispatchError(reason)
    if shutil.which("herdr") is None:
        raise DispatchError("herdr is not on PATH; cannot start an agent pane")

    slug = story["slug"]
    branch = f"fix/{slug}"
    worktree = repo.parent / f"{repo.name}-worktrees" / slug
    agent = f"story-{story['id']}"
    state: dict = {
        "id": story["id"], "status": "error", "pane": None, "agent": agent,
        "worktree": str(worktree), "branch": branch, "updated": now_iso(),
    }
    # Re-use the worktree and branch only if the run file points at this worktree and both
    # still exist. Otherwise `git worktree add -b` creates them.
    reuse = (bool(run) and run.get("worktree") == str(worktree) and worktree.is_dir()
             and _branch_exists(repo, branch))
    if not reuse:
        # Without a run file, leftovers from an earlier run would make `worktree add` fail.
        if run is None and worktree.exists():
            raise _leftover_error(story["id"], worktree, branch, repo)
        try:
            _exec(["git", "worktree", "add", str(worktree), "-b", branch, "main"], cwd=repo)
        except DispatchError as exc:
            if run is None and _branch_exists(repo, branch):
                raise _leftover_error(story["id"], worktree, branch, repo,
                                      cause=str(exc)) from exc
            raise
    # From here the worktree exists, so every failure must still leave a run file behind.
    try:
        out = _exec(["herdr", "pane", "split", "--current", "--direction", "right",
                     "--cwd", str(worktree), "--no-focus"])
    except Exception as exc:
        raise _fail(repo, story["id"], state, str(exc)) from exc
    # Shape confirmed with `herdr --skill`: the new pane is at .result.pane.pane_id.
    try:
        pane = json.loads(out)["result"]["pane"]["pane_id"]
    except (ValueError, KeyError, TypeError) as exc:
        raise _fail(repo, story["id"], state,
                    f"could not read pane id from herdr output ({exc}); "
                    "`herdr pane split` may have opened a pane, so check herdr for it") from exc
    state["pane"] = pane
    try:
        _exec(["herdr", "agent", "start", agent, "--kind", "claude", "--pane", pane])
    except Exception as exc:
        # A timed-out start may still have launched the agent, so tell the user to check.
        raise _fail(repo, story["id"], state,
                    f"{exc} (if herdr timed out, {agent} may have started anyway; check "
                    "`herdr agent list` before re-running)") from exc
    try:  # the agent is running from here on, so later failures must say so
        _exec(["herdr", "agent", "prompt", agent, build_prompt(repo, story, worktree)])
    except Exception as exc:
        raise _fail(repo, story["id"], state, str(exc), agent_started=True) from exc

    state.update(status="in-progress", updated=now_iso())
    try:
        write_run(repo, story["id"], state)
    except Exception as exc:
        raise _fail(repo, story["id"], state,
                    f"agent {agent} started, but the run file could not be written: {exc}",
                    agent_started=True) from exc
    try:  # a notification is a convenience; the run has already started
        _exec(["herdr", "notification", "show", f"Story {story['id']} started",
               "--body", f"{story['title'] or story['file']} (pane {pane})"])
    except DispatchError as exc:
        print(f"warning: notification not sent: {exc}", file=sys.stderr)
    return state


def cmd_status(repo: Path = REPO) -> None:
    stories = load_stories(repo / "stories")
    print(f"{'ID':<6}{'STATUS':<14}{'RUN':<14}TITLE")
    for story in stories:
        run = read_run(repo, story["id"])
        run_status = run.get("status", "-") if run else "-"
        print(f"{story['id']:<6}{story['status']:<14}{run_status:<14}{story['title']}")
    if not stories:
        print("(no stories in stories/)")

    print("\nHerdr agents:")
    if shutil.which("herdr") is None:
        print("  herdr not on PATH; skipped")
        return
    try:
        proc = subprocess.run(["herdr", "agent", "list"], capture_output=True,
                              text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"  herdr agent list failed: {exc}")
        return
    if proc.returncode != 0:
        print(f"  herdr agent list failed (exit {proc.returncode}): {proc.stderr.strip()}")
    else:
        print(proc.stdout.rstrip())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dispatch.py", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="show stories, run states, herdr agents")
    run_parser = sub.add_parser("run", help="start the lead agent for one story")
    run_parser.add_argument("id", help="story id, e.g. 001")
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            cmd_status()
        else:
            state = run_story(args.id)
            print(f"story {state['id']} in-progress: pane {state['pane']}, "
                  f"agent {state['agent']}, worktree {state['worktree']}")
    except DispatchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

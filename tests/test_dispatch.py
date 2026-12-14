import json
import subprocess

import pytest

import dispatch


def write_story(stories_dir, name, status, title="A story"):
    stories_dir.mkdir(parents=True, exist_ok=True)
    (stories_dir / name).write_text(
        f"---\nid: {name.split('-')[0]}\ntitle: {title}\nstatus: {status}\n---\n\n# Body\n",
        encoding="utf-8",
    )


def make_repo(tmp_path):
    repo = tmp_path / "EnggLoop"
    repo.mkdir()
    return repo


def completed(args, stdout="", returncode=0, stderr=""):
    return subprocess.CompletedProcess(args, returncode, stdout=stdout, stderr=stderr)


def test_parse_front_matter_reads_keys_between_fences():
    text = "---\nid: 002\ntitle: Fix things\nstatus: blocked\n---\n\nbody: not front matter\n"
    assert dispatch.parse_front_matter(text) == {
        "id": "002", "title": "Fix things", "status": "blocked",
    }


def test_parse_front_matter_without_fences_is_empty():
    assert dispatch.parse_front_matter("# Just a heading\nstatus: done\n") == {}


def test_load_stories_skips_readme_and_reads_status(tmp_path):
    stories = tmp_path / "stories"
    write_story(stories, "001-first.md", "done", title="First")
    write_story(stories, "002-second-one.md", "todo", title="Second")
    (stories / "README.md").write_text("# not a story\n", encoding="utf-8")

    loaded = dispatch.load_stories(stories)

    assert [(s["id"], s["status"], s["slug"], s["title"]) for s in loaded] == [
        ("001", "done", "first", "First"),
        ("002", "todo", "second-one", "Second"),
    ]


def test_find_story_matches_ids_with_or_without_leading_zeros(tmp_path):
    stories = tmp_path / "stories"
    write_story(stories, "001-first.md", "todo")

    assert dispatch.find_story("1", stories)["file"] == "001-first.md"
    assert dispatch.find_story("001", stories)["file"] == "001-first.md"
    with pytest.raises(dispatch.DispatchError):
        dispatch.find_story("009", stories)


def test_check_runnable_rules():
    todo = {"id": "001", "status": "todo"}
    assert dispatch.check_runnable(todo, None) is None
    assert dispatch.check_runnable({"id": "001", "status": "done"}, None)
    assert dispatch.check_runnable({"id": "001", "status": "in-progress"}, None)
    running = {"status": "in-progress", "pane": "p1"}
    assert dispatch.check_runnable(todo, running)
    # A blocked story has paused on a question, so a re-run is allowed.
    assert dispatch.check_runnable({"id": "001", "status": "blocked"}, running) is None


def test_run_story_builds_worktree_pane_and_agent_commands(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "001-word-count-whitespace.md", "todo")
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if cmd[:3] == ["herdr", "pane", "split"]:
            return completed(cmd, stdout=json.dumps({"result": {"pane": {"pane_id": "p9"}}}))
        return completed(cmd)

    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)

    state = dispatch.run_story("001", repo=repo)

    worktree = tmp_path / "EnggLoop-worktrees" / "word-count-whitespace"
    cmds = [c for c, _ in calls]
    assert cmds[0] == [
        "git", "worktree", "add", str(worktree), "-b", "fix/word-count-whitespace", "main",
    ]
    assert calls[0][1]["cwd"] == repo
    assert cmds[1] == [
        "herdr", "pane", "split", "--current", "--direction", "right",
        "--cwd", str(worktree), "--no-focus",
    ]
    assert cmds[2] == ["herdr", "agent", "start", "story-001", "--kind", "claude", "--pane", "p9"]
    assert cmds[3][:4] == ["herdr", "agent", "prompt", "story-001"]
    prompt = cmds[3][4]
    assert str(repo / "stories" / "001-word-count-whitespace.md") in prompt
    assert str(repo / ".claude" / "agents" / "lead.md") in prompt
    assert str(worktree) in prompt
    assert "TECH LEAD" in prompt
    assert cmds[4][:4] == ["herdr", "notification", "show", "Story 001 started"]

    assert state["status"] == "in-progress"
    assert state["pane"] == "p9"
    saved = json.loads((repo / "runs" / "001.json").read_text(encoding="utf-8"))
    assert saved["status"] == "in-progress"
    assert saved["branch"] == "fix/word-count-whitespace"
    assert saved["worktree"] == str(worktree)
    assert saved["agent"] == "story-001"
    assert saved["pane"] == "p9"
    assert saved["updated"]


def test_run_story_refuses_done_story(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "001-done.md", "done")
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(
        dispatch.subprocess, "run",
        lambda *a, **k: pytest.fail("no command should run for a done story"),
    )
    with pytest.raises(dispatch.DispatchError, match="done"):
        dispatch.run_story("001", repo=repo)


def test_run_story_refuses_when_run_already_in_progress(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "001-busy.md", "todo")
    (repo / "runs").mkdir()
    (repo / "runs" / "001.json").write_text(
        json.dumps({"id": "001", "status": "in-progress", "pane": "p1"}), encoding="utf-8"
    )
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(
        dispatch.subprocess, "run",
        lambda *a, **k: pytest.fail("no command should run for a busy story"),
    )
    with pytest.raises(dispatch.DispatchError, match="already in-progress"):
        dispatch.run_story("001", repo=repo)


def test_run_story_error_is_recorded_in_run_file(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "002-broken.md", "todo")

    def fake_run(cmd, **kwargs):
        if cmd[:3] == ["herdr", "pane", "split"]:
            return completed(cmd, returncode=1, stderr="not inside a herdr pane")
        return completed(cmd)

    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)

    with pytest.raises(dispatch.DispatchError, match="not inside a herdr pane"):
        dispatch.run_story("002", repo=repo)

    saved = json.loads((repo / "runs" / "002.json").read_text(encoding="utf-8"))
    assert saved["status"] == "error"
    assert "not inside a herdr pane" in saved["error"]


def test_status_works_without_herdr(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "001-first.md", "done", title="First")
    write_story(repo / "stories", "002-second.md", "todo", title="Second")
    (repo / "runs").mkdir()
    (repo / "runs" / "002.json").write_text(
        json.dumps({"id": "002", "status": "in-progress"}), encoding="utf-8"
    )
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: None)
    monkeypatch.setattr(
        dispatch.subprocess, "run",
        lambda *a, **k: pytest.fail("herdr must not be called when it is absent"),
    )

    dispatch.cmd_status(repo)

    out = capsys.readouterr().out
    assert "done" in out and "in-progress" in out
    assert "herdr not on PATH" in out


def _herdr_fake(calls, pane_id="p5", fail_on=None):
    """A subprocess.run stand-in: records every command and fakes herdr's pane split reply."""
    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if fail_on and cmd[:len(fail_on)] == fail_on:
            return completed(cmd, returncode=1, stderr="boom")
        if cmd[:3] == ["herdr", "pane", "split"]:
            return completed(cmd, stdout=json.dumps({"result": {"pane": {"pane_id": pane_id}}}))
        return completed(cmd)
    return fake_run


def test_run_story_rerun_blocked_reuses_worktree_and_branch(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "001-word-count-whitespace.md", "blocked")
    worktree = tmp_path / "EnggLoop-worktrees" / "word-count-whitespace"
    worktree.mkdir(parents=True)
    (repo / "runs").mkdir()
    (repo / "runs" / "001.json").write_text(json.dumps({
        "id": "001", "status": "in-progress", "pane": "p1", "agent": "story-001",
        "worktree": str(worktree), "branch": "fix/word-count-whitespace",
    }), encoding="utf-8")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", _herdr_fake(calls, pane_id="p7"))

    state = dispatch.run_story("001", repo=repo)

    assert not any(cmd[:3] == ["git", "worktree", "add"] for cmd in calls)
    assert ["herdr", "pane", "split", "--current", "--direction", "right",
            "--cwd", str(worktree), "--no-focus"] in calls
    assert state["status"] == "in-progress"
    assert state["pane"] == "p7"
    saved = json.loads((repo / "runs" / "001.json").read_text(encoding="utf-8"))
    assert saved["status"] == "in-progress" and saved["pane"] == "p7"


def test_run_story_retry_after_error_reuses_existing_worktree(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "003-retry.md", "todo")
    worktree = tmp_path / "EnggLoop-worktrees" / "retry"
    worktree.mkdir(parents=True)
    (repo / "runs").mkdir()
    (repo / "runs" / "003.json").write_text(json.dumps({
        "id": "003", "status": "error", "pane": None, "agent": "story-003",
        "worktree": str(worktree), "branch": "fix/retry", "error": "earlier failure",
    }), encoding="utf-8")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", _herdr_fake(calls))

    state = dispatch.run_story("003", repo=repo)

    assert not any(cmd[:3] == ["git", "worktree", "add"] for cmd in calls)
    assert state["status"] == "in-progress"
    assert "error" not in state


def test_run_story_adds_worktree_when_no_previous_worktree_exists(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "004-fresh.md", "blocked")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", _herdr_fake(calls))

    dispatch.run_story("004", repo=repo)

    assert calls[0][:3] == ["git", "worktree", "add"]


def test_run_story_failed_agent_start_records_pane_and_error(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "005-agent.md", "todo")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(
        dispatch.subprocess, "run",
        _herdr_fake(calls, pane_id="p8", fail_on=["herdr", "agent", "start"]),
    )

    with pytest.raises(dispatch.DispatchError, match="p8 was left open"):
        dispatch.run_story("005", repo=repo)

    saved = json.loads((repo / "runs" / "005.json").read_text(encoding="utf-8"))
    assert saved["status"] == "error"
    assert saved["pane"] == "p8"
    assert "p8 was left open" in saved["error"]


def test_load_stories_skips_ids_and_slugs_that_are_not_plain(tmp_path, capsys):
    stories = tmp_path / "stories"
    write_story(stories, "001-good-one.md", "todo")
    (stories / "002-Bad_Slug.md").write_text("---\nid: 002\n---\n", encoding="utf-8")
    (stories / "003-..-escape.md").write_text("---\nid: 003\n---\n", encoding="utf-8")
    (stories / "004-ok.md").write_text("---\nid: ../x\nstatus: todo\n---\n", encoding="utf-8")

    loaded = dispatch.load_stories(stories)

    assert [s["file"] for s in loaded] == ["001-good-one.md"]
    err = capsys.readouterr().err
    assert "002-Bad_Slug.md" in err
    assert "004-ok.md" in err


def _worktree_add_calls(calls):
    return [cmd for cmd in calls if cmd[:3] == ["git", "worktree", "add"]]


def test_run_story_run_file_with_other_worktree_path_adds_worktree(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "006-moved.md", "blocked")
    elsewhere = tmp_path / "somewhere-else"
    elsewhere.mkdir()
    (repo / "runs").mkdir()
    (repo / "runs" / "006.json").write_text(json.dumps({
        "id": "006", "status": "error", "pane": None, "agent": "story-006",
        "worktree": str(elsewhere), "branch": "fix/moved", "error": "earlier",
    }), encoding="utf-8")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", _herdr_fake(calls))

    dispatch.run_story("006", repo=repo)

    adds = _worktree_add_calls(calls)
    assert len(adds) == 1
    assert adds[0][3] == str(tmp_path / "EnggLoop-worktrees" / "moved")


def test_run_story_matching_run_file_but_missing_dir_adds_worktree(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "007-gone.md", "blocked")
    worktree = tmp_path / "EnggLoop-worktrees" / "gone"  # never created
    (repo / "runs").mkdir()
    (repo / "runs" / "007.json").write_text(json.dumps({
        "id": "007", "status": "error", "pane": None, "agent": "story-007",
        "worktree": str(worktree), "branch": "fix/gone", "error": "earlier",
    }), encoding="utf-8")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", _herdr_fake(calls))

    dispatch.run_story("007", repo=repo)

    assert len(_worktree_add_calls(calls)) == 1


def test_run_story_matching_run_and_dir_but_no_branch_adds_worktree(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "008-nobranch.md", "blocked")
    worktree = tmp_path / "EnggLoop-worktrees" / "nobranch"
    worktree.mkdir(parents=True)
    (repo / "runs").mkdir()
    (repo / "runs" / "008.json").write_text(json.dumps({
        "id": "008", "status": "error", "pane": None, "agent": "story-008",
        "worktree": str(worktree), "branch": "fix/nobranch", "error": "earlier",
    }), encoding="utf-8")
    calls = []

    def fake_run(cmd, **kwargs):
        if cmd[:2] == ["git", "rev-parse"]:
            return completed(cmd, returncode=1)
        return _herdr_fake(calls)(cmd, **kwargs)

    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)

    dispatch.run_story("008", repo=repo)

    assert len(_worktree_add_calls(calls)) == 1


def test_run_story_error_write_failure_still_reports_paths(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "009-disk.md", "todo")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(
        dispatch.subprocess, "run",
        _herdr_fake(calls, fail_on=["herdr", "agent", "start"]),
    )
    real_write = dispatch.write_run

    def failing_write(repo_arg, story_id, state):
        raise OSError("disk full")

    monkeypatch.setattr(dispatch, "write_run", failing_write)

    with pytest.raises(dispatch.DispatchError, match="boom"):
        dispatch.run_story("009", repo=repo)

    monkeypatch.setattr(dispatch, "write_run", real_write)
    err = capsys.readouterr().err
    assert "disk full" in err
    assert str(repo / "runs" / "009.json") in err
    assert str(tmp_path / "EnggLoop-worktrees" / "disk") in err


def test_run_story_success_write_failure_is_recorded_as_error(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "010-late.md", "todo")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", _herdr_fake(calls, pane_id="p10"))
    real_write = dispatch.write_run
    writes = []

    def write_once_then_fail(repo_arg, story_id, state):
        writes.append(state["status"])
        if state["status"] == "in-progress":
            raise OSError("read-only file system")
        real_write(repo_arg, story_id, state)

    monkeypatch.setattr(dispatch, "write_run", write_once_then_fail)

    with pytest.raises(dispatch.DispatchError, match="run file could not be written"):
        dispatch.run_story("010", repo=repo)

    assert writes == ["in-progress", "error"]
    saved = json.loads((repo / "runs" / "010.json").read_text(encoding="utf-8"))
    assert saved["status"] == "error"
    assert "p10 was left open" in saved["error"]


def test_run_story_unreadable_pane_output_says_pane_may_be_open(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "011-badjson.md", "todo")

    def fake_run(cmd, **kwargs):
        if cmd[:3] == ["herdr", "pane", "split"]:
            return completed(cmd, stdout="not json")
        return completed(cmd)

    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)

    with pytest.raises(dispatch.DispatchError, match="may have opened a pane"):
        dispatch.run_story("011", repo=repo)

    saved = json.loads((repo / "runs" / "011.json").read_text(encoding="utf-8"))
    assert saved["status"] == "error"
    assert "may have opened a pane" in saved["error"]


def test_story_id_and_slug_reject_trailing_newline():
    assert dispatch.STORY_ID.fullmatch("001\n") is None
    assert dispatch.SLUG.fullmatch("word-count\n") is None
    assert dispatch.STORY_ID.fullmatch("001")
    assert dispatch.SLUG.fullmatch("word-count")


def test_run_story_without_run_file_refuses_leftover_worktree(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "012-leftover.md", "blocked")
    worktree = tmp_path / "EnggLoop-worktrees" / "leftover"
    worktree.mkdir(parents=True)
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", _herdr_fake(calls))

    with pytest.raises(dispatch.DispatchError) as info:
        dispatch.run_story("012", repo=repo)

    message = str(info.value)
    assert f"git worktree remove {worktree}" in message
    assert "git branch -D fix/leftover" in message
    assert "Delete the old pane first" in message
    assert not _worktree_add_calls(calls)


def test_run_story_without_run_file_refuses_leftover_branch(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "013-branchonly.md", "todo")
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[:3] == ["git", "worktree", "add"]:  # git refuses: the branch is taken
            return completed(cmd, returncode=128, stderr="a branch named 'fix/branchonly' exists")
        return _herdr_fake(calls)(cmd, **kwargs)

    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)

    with pytest.raises(dispatch.DispatchError, match="git branch -D fix/branchonly"):
        dispatch.run_story("013", repo=repo)

    assert ["git", "rev-parse", "--verify", "--quiet", "refs/heads/fix/branchonly"] in calls
    assert not any(cmd[:3] == ["herdr", "pane", "split"] for cmd in calls)


def test_run_story_failed_prompt_after_agent_start_says_agent_may_run(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "014-prompt.md", "todo")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(
        dispatch.subprocess, "run",
        _herdr_fake(calls, pane_id="p14", fail_on=["herdr", "agent", "prompt"]),
    )

    with pytest.raises(dispatch.DispatchError) as info:
        dispatch.run_story("014", repo=repo)

    assert "story-014" in str(info.value)
    assert "may still be running" in str(info.value)
    saved = json.loads((repo / "runs" / "014.json").read_text(encoding="utf-8"))
    assert saved["status"] == "error"
    assert "story-014" in saved["error"] and "may still be running" in saved["error"]


def test_run_story_failed_agent_start_does_not_claim_agent_running(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "015-start.md", "todo")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(
        dispatch.subprocess, "run",
        _herdr_fake(calls, fail_on=["herdr", "agent", "start"]),
    )

    with pytest.raises(dispatch.DispatchError) as info:
        dispatch.run_story("015", repo=repo)

    assert "may still be running" not in str(info.value)


def test_run_story_error_write_failure_reports_pane_and_paths(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "016-panes.md", "todo")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(
        dispatch.subprocess, "run",
        _herdr_fake(calls, pane_id="p16", fail_on=["herdr", "agent", "start"]),
    )

    def failing_write(repo_arg, story_id, state):
        raise OSError("disk full")

    monkeypatch.setattr(dispatch, "write_run", failing_write)

    with pytest.raises(dispatch.DispatchError):
        dispatch.run_story("016", repo=repo)

    err = capsys.readouterr().err
    assert "pane p16" in err
    assert str(repo / "runs" / "016.json") in err
    assert str(tmp_path / "EnggLoop-worktrees" / "panes") in err


def test_leftover_branch_only_message_omits_worktree_remove(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "018-branchonly.md", "todo")
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[:3] == ["git", "worktree", "add"]:
            return completed(cmd, returncode=128, stderr="a branch named 'fix/branchonly' exists")
        return _herdr_fake(calls)(cmd, **kwargs)

    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)

    with pytest.raises(dispatch.DispatchError) as info:
        dispatch.run_story("018", repo=repo)

    message = str(info.value)
    assert "git worktree remove" not in message
    assert "git branch -D fix/branchonly" in message
    assert "herdr agent list" not in message
    assert "a branch named 'fix/branchonly' exists" in message


def test_leftover_error_keeps_original_git_error_when_branch_exists_for_other_reason(
        tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "019-main.md", "todo")
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[:3] == ["git", "worktree", "add"]:
            return completed(cmd, returncode=128, stderr="fatal: invalid reference: main")
        return _herdr_fake(calls)(cmd, **kwargs)

    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)

    with pytest.raises(dispatch.DispatchError) as info:
        dispatch.run_story("019", repo=repo)

    assert "fatal: invalid reference: main" in str(info.value)
    assert isinstance(info.value.__cause__, dispatch.DispatchError)
    assert not any(cmd[:3] == ["herdr", "pane", "split"] for cmd in calls)


def test_run_story_failed_run_file_write_after_prompt_says_agent_may_run(
        tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "020-writefail.md", "todo")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(dispatch.subprocess, "run", _herdr_fake(calls, pane_id="p20"))
    real_write = dispatch.write_run

    def fail_in_progress_write(repo_arg, story_id, state):
        if state["status"] == "in-progress":
            raise OSError("read-only file system")
        real_write(repo_arg, story_id, state)

    monkeypatch.setattr(dispatch, "write_run", fail_in_progress_write)

    with pytest.raises(dispatch.DispatchError) as info:
        dispatch.run_story("020", repo=repo)

    message = str(info.value)
    assert "run file could not be written" in message
    assert "story-020 may still be running" in message
    assert any(cmd[:3] == ["herdr", "agent", "prompt"] for cmd in calls)
    saved = json.loads((repo / "runs" / "020.json").read_text(encoding="utf-8"))
    assert "story-020 may still be running" in saved["error"]


def test_run_story_failed_agent_start_mentions_possible_timeout_start(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    write_story(repo / "stories", "021-timeout.md", "todo")
    calls = []
    monkeypatch.setattr(dispatch.shutil, "which", lambda name: "/usr/bin/herdr")
    monkeypatch.setattr(
        dispatch.subprocess, "run",
        _herdr_fake(calls, fail_on=["herdr", "agent", "start"]),
    )

    with pytest.raises(dispatch.DispatchError) as info:
        dispatch.run_story("021", repo=repo)

    assert "herdr agent list" in str(info.value)
    assert "may have started anyway" in str(info.value)
    assert "may still be running" not in str(info.value)

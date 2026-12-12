"""Runs the coder -> QA -> reviewer loop. The loop logic is plain Python;
each agent is a separate, fresh `claude -p` (headless) call.

Run it from the activated venv so `python` (and pytest) are the project's:
    source .venv/bin/activate && python orchestrator.py
"""
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).parent
MAX_ROUNDS = 3  # hard cap: after this, stop and hand over to a human
BRANCH = "fix/issue-1"

# Permissions per role. Headless `claude -p` denies any tool not listed here.
TOOLS = {
    "coder": "Read,Edit,Write,Grep,Glob,Bash(python -m pytest:*)",
    "qa": "Read,Grep,Glob,Write,Bash(python -m pytest:*)",
    "reviewer": "Read,Grep,Glob,Bash(git diff:*),Bash(git status:*)",
}


def sh(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)


def role_text(role: str) -> str:
    text = (ROOT / ".claude" / "agents" / f"{role}.md").read_text()
    return re.sub(r"^---.*?---\s*", "", text, flags=re.S)  # drop frontmatter


def run_agent(role: str, task: str) -> str:
    prompt = f"{role_text(role)}\n\n--- TASK ---\n{task}"
    print(f"\n>>> {role.upper()} working...")
    result = sh(["claude", "-p", prompt, "--allowedTools", TOOLS[role]])
    if result.returncode != 0:
        sys.exit(f"{role} failed:\n{result.stderr}")
    print(result.stdout)
    return result.stdout


def run_tests() -> tuple[bool, str]:
    r = sh([sys.executable, "-m", "pytest", "-q"])
    return r.returncode == 0, r.stdout + r.stderr


def is_approved(review: str) -> bool:
    """The reviewer must end with VERDICT on its last non-empty line."""
    lines = [line.strip() for line in review.splitlines() if line.strip()]
    return bool(lines) and lines[-1] == "VERDICT: APPROVE"


def main() -> None:
    issue = (ROOT / "ISSUE.md").read_text()

    branch = sh(["git", "checkout", "-b", BRANCH])
    if branch.returncode != 0:
        sys.exit(f"Could not create branch {BRANCH} (already exists?):\n{branch.stderr}")

    feedback = ""
    for round_no in range(1, MAX_ROUNDS + 1):
        print(f"\n===== ROUND {round_no}/{MAX_ROUNDS} =====")

        # 1. Coder (gets the issue plus any feedback from the last round)
        task = f"ISSUE:\n{issue}"
        if feedback:
            task += f"\n\nFEEDBACK TO ADDRESS:\n{feedback}"
        run_agent("coder", task)

        # 2. QA tries to break it (adds edge-case tests)
        run_agent("qa", f"ISSUE:\n{issue}")

        # 3. Objective check: tests decide, not opinions
        passed, output = run_tests()
        if not passed:
            print("Tests FAILED, sending back to coder.")
            feedback = f"The test suite fails:\n{output}"
            continue

        # 4. Reviewer sees the staged diff in a fresh context
        sh(["git", "add", "-A"])
        review = run_agent(
            "reviewer",
            f"ISSUE:\n{issue}\n\nReview the staged changes with `git diff --cached`.",
        )
        if is_approved(review):
            commit = sh(["git", "commit", "-m", "Fix issue #1: word_count whitespace handling"])
            if commit.returncode != 0:
                sys.exit(f"Approved, but commit failed:\n{commit.stderr}")
            print(f"\nAPPROVED in round {round_no}. Committed on {BRANCH}.")
            print("Next (you, the human): review the commit, then push and open a PR.")
            return

        print("Reviewer requested changes, sending back to coder.")
        feedback = f"Reviewer feedback:\n{review}"

    print(f"\nNot approved after {MAX_ROUNDS} rounds. Stopping for human review.")
    print("Inspect with: git diff --cached")


if __name__ == "__main__":
    main()

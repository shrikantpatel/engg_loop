# Agent Loop Lab

A tiny project to practice a coder -> QA -> reviewer loop with Claude Code.

## Setup
    git init && git add -A && git commit -m "Initial commit" && git branch -M main
    python -m venv .venv && source .venv/bin/activate
    pip install pytest
    python -m pytest -q          # should FAIL (planted bug in word_count)

## Run the loop
    python orchestrator.py

## How the loop works
    coder -> qa -> run tests -+-> fail -> back to coder (with test output)
                              +-> pass -> reviewer
                                           +-> CHANGES_REQUESTED -> back to coder (with feedback)
                                           +-> APPROVE -> commit on branch -> YOU open the PR
    Hard stop after MAX_ROUNDS (3) so it can never loop forever.

## Experiments to try
1. Run it as is and read every agent's output.
2. Edit coder.md to say "make the tests pass by any means" and see whether the
   reviewer catches special-casing. (Does the reviewer actually reject it?)
3. Set MAX_ROUNDS = 1 and watch the human-escalation path.
4. Later: move this into GitHub Actions, triggered when an issue gets a label.

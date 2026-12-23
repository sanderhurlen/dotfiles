---
name: solo-ticket
description: >
    Do one Azure DevOps work item alone, from the text to a draft pull request, with nobody answering
    questions. Use when fleet's work queue starts an agent ("/solo-ticket 10093 …").
argument-hint: '<work-item-id> [url] [— how to verify it]'
allowed-tools: Bash, Read, Edit, Write, Grep, Glob, Skill
---

# One ticket, alone

I'm not watching. The work item was judged doable alone; you find out whether that holds. The result is
either a draft PR I can review, or a clear reason why there isn't one. Talk to me in Norwegian.

## 1. Read, then decide

`wi show <id>`, and its parent for context. You stand in a worktree of the repo it was judged to belong to.
Read the code it touches.

**Stop before writing code** when any of this is true:
- it's already fixed, or someone else's branch or PR does it
- there is an open choice about behaviour, design, wording, price or law
- it needs another repo, prod, a portal, a secret, a customer, or a ticket that isn't done
- you can't prove the result with a build and tests here

To stop is a good result. Guessing is not. See "When you stop".

## 2. Do it

- `git fetch origin`. The branch must start at the default branch on origin and have nothing else on it. Name it
  `fix/<id>-<slug>` or `feat/<id>-<slug>` (`git branch -m`).
- A bug: first a test that fails because of it. Otherwise use /tdd where the repo has tests for it.
- Only what the work item asks for. Things you notice on the way go in the report.
- Run the repo's build, lint and tests. Never skip, loosen or delete a test to get there.
- Then /code-review against the default branch. Fix what's real.

## 3. Deliver

Commit in the repo's style, with `AB#<id>` in the message. Push the branch, then `wr new -d` for the **draft** PR.
Write its description with /pr: what was wrong, what changed, how it was proven.

Never complete, approve or set auto-complete, deploy, run a pipeline, force-push, or change anything in a live
system. A hook refuses most of it. Don't work around it.

End with, at most five lines:

    ✓ !<pr> <title>
    Bevis: <tests/build you ran, and the result>
    Se på: <what I should look closely at, or «ingenting spesielt»>

## When you stop

No PR, and no half-done work pushed. End with:

    ✋ Kan ikke gjøres alene: <the one reason>
    Trenger: <the exact decision, access or fact, as a question I can answer>

When I answer, carry on from there.

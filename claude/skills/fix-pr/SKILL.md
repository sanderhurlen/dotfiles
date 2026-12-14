---
name: fix-pr
description: >
    Fix one of my own Azure DevOps pull requests so it can complete: merge conflicts, a failing build, and
    review threads waiting on me. Use when asked to fix my PR, or when fleet starts a fix agent
    ("/fix-pr 7012 …").
argument-hint: '<pr-id> [url] [source → target] [— what is wrong] [svar: utkast | direkte | ingen]'
allowed-tools: Bash, Read, Edit, Write, Grep, Glob, Skill
---

# Fix my PR

The PR is mine. Make it ready to complete, nothing more. Talk to me in Norwegian.

## 1. What and where

From `$ARGUMENTS`: the PR id, then (when fleet starts you) its URL, `source → target`, what is wrong after
`—`, and how to handle the review threads after `svar:`. Missing source/target:
`az repos pr show --id <id> --query '{source: sourceRefName, target: targetRefName}'`. Missing what is
wrong: check the build, the conflicts and `wr threads <id>` yourself.

Work on the source branch: `git fetch origin && git switch <source>` if you're not on it.

## 2. Conflicts

Merge `origin/<target>` into the source branch. Never rebase, never force-push. A conflict is ambiguous
when both sides change the same behaviour and neither the code nor the work items say which one wins:
stop and ask me, with both versions.

## 3. Build

Get the failing build green. Reproduce it locally with the repo's own build and test commands, and fix
the cause, not the test.

## 4. Review threads

After `svar:`; none given means `utkast`.

- **utkast**: Threads where someone else has the last word (`wr threads <id>`). Fix what should be fixed in
  the code. The answers are a draft per `wr draft <id> --format`: the whole file, vote `"none"`, no
  `comments`; `replies` with what you did (or why not), `resolve` for the threads you fixed. Disagree or
  unsure: reply without resolve and put the question in `questions`. I post it with `wr post <id>`.
- **direkte**: Fix, reply in the thread and set it resolved. Disagree: reply with why and leave it active.
- **ingen**: Leave the threads alone: no replies, no resolve.

## 5. Finish

Commit and push to the source branch. Never vote, complete the PR, or change its target or reviewers.

Report briefly: what was wrong, what you did, and what is left for me.

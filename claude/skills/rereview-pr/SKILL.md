---
name: rereview-pr
description: >
    A new round on an Azure DevOps PR I have already reviewed, after the author pushed: check whether my
    threads are fixed or answered, and write a new draft. Use when fleet starts a re-review agent
    ("/rereview-pr 6966 …") or I ask for a new round on a PR.
argument-hint: '<pr-id> [«title» av <author>] [url] [source → target] [sist <commit> → nå <commit>]'
allowed-tools: Bash, Read, Grep, Glob, Skill
---

# New round on a PR

I posted a review; the author has pushed since. Find out what changed and whether my threads are
settled, and write a new draft. Talk to me in Norwegian.

## 1. Check out

From `$ARGUMENTS`: the PR id, and (when fleet starts you) title, author, URL, `source → target` and the
commit I reviewed (`sist`) and the head now (`nå`). Missing: `az repos pr show --id <id>`, and the commit
in the last line of the PR's review log (`wr draft <id>` says where).

You stand in a new worktree: `git fetch origin <source> <target>` and `git checkout --detach origin/<source>`.

## 2. What changed

`git diff <sist>..origin/<source>`. If `<sist>` no longer exists (force-push), diff against
`origin/<target>` instead and say so. The threads: `wr threads <id>`.

## 3. Weigh my threads

For each of my active threads: is it fixed in the code, or answered well enough? Then look for new
findings, only in what changed.

## 4. Draft

A new draft per `wr draft <id> --format`, keeping `goal` from the previous one: `resolve` for the threads
that are settled, `replies` where the answer doesn't hold, `comments` only for new findings, and a vote
from what is left.

Report briefly here. Don't post, don't vote, don't push: I post with `wr post <id>`.

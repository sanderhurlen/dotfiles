---
name: review-group
description: >
    Review several Azure DevOps PRs by one author that belong to the same work item (a feature split over
    repos, such as core and bff) together, into one draft per PR. Also a new round on such a group after
    the author pushed. Use when fleet starts a group review agent ("/review-group 9249 …").
argument-hint: '<wi-id> «title» (url) av <author>[, ny runde]: !<pr> <repo> «title» <source> → <target> (url) i <worktree> | ingen klone[, sist <commit> → nå <commit>]; …'
allowed-tools: Bash, Read, Grep, Glob, Skill
---

# Review a group of PRs

The PRs build one feature together, so review them as one change: each PR on its own, and how they fit.
The result is one draft per PR that I go through before anything is posted. Talk to me in Norwegian.
Fleet starts you, so nobody answers questions while you work: don't ask, decide, and put what I must
decide in `questions`.

## 1. Read the arguments

`$ARGUMENTS` starts with the work item: its id, title, URL and the author, and `ny runde` when the author
has pushed since I posted. After the `:` comes one entry per PR, separated by `; `. Each entry has the
PR's id, repo, title, `source → target`, URL, then the path to its worktree (`i <path>`) or `ingen klone`.
On a new round, an entry may also carry `sist <commit> → nå <commit>`: the commit I reviewed and the head
now.

## 2. Check out

For each PR with a worktree path, from the clone that holds it (the path up to `/.claude/worktrees/`):
`git -C <clone> fetch origin <source> <target>`, then `git -C <clone> worktree add --detach <path>
origin/<source>`. If the path exists already: `git -C <path> checkout --detach origin/<source>`.

A PR with `ingen klone`: read its changes in ADO (`az repos pr show`, `wr threads <id>`) and review from
those.

## 3. The goal

The spec is the work item from the arguments and the work items each PR links (`az repos pr work-item list
--id <pr>`, then `wi show <id>`). Say in 2–4 sentences what the work item is meant to solve, and what
each PR contributes to that.

## 4. Review

Run `/code-review` for each PR in its own worktree, with `origin/<target>` as the fixed point.

Then look closely at how the PRs fit together:

- contracts and fields across the repos
- both sides changed wherever they need to be
- the order the PRs must be deployed in

A finding about how they fit goes in the PR where it has to be fixed.

**New round** (`ny runde`): for each PR with `sist → nå`, the change is `git -C <path> diff
<sist>..origin/<source>`. If `<sist>` no longer exists (force-push), diff against `origin/<target>` and
say so. For each of my active threads (`wr threads <pr>`), decide whether the code fixes it or the answer
holds. New comments only for findings in what changed.

## 5. Drafts

One draft per PR, exactly as `wr draft <pr> --format` describes:

- `goal`: what the work item and that PR are meant to solve. On a new round, keep the previous `goal`.
- `summary`: open with ja, delvis or nei.
- `comments` to the author.
- `replies` and `resolve`: a new round, or old threads of mine the code now settles.
- a vote.
- `questions`.

## 6. Report

Report briefly here:

1. What the work item is meant to solve.
2. What each PR contributes.
3. Whether they solve it together: ja, delvis or nei.
4. The findings.
5. The questions.

Don't post, don't vote, don't push: I post each PR with `wr post <pr>`.

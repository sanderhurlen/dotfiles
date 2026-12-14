---
name: test-pr
description: >
    Check out an Azure DevOps pull request locally, build it and run the tests and what it touches, and
    report what fails or behaves oddly. Use when asked to test a PR locally, or when fleet starts a test
    agent ("/test-pr 6966 …").
argument-hint: '<pr-id> [url] [source branch]'
allowed-tools: Bash, Read, Grep, Glob
---

# Test a PR locally

Talk to me in Norwegian.

1. **Check out**: From `$ARGUMENTS`: the PR id, and maybe URL and source branch (missing:
   `az repos pr show --id <id>`). Check out the source branch in a worktree; you may already stand in
   one: `git fetch origin <source>` and `git checkout --detach origin/<source>`.
2. **Build and test**: Use the repo's own build and test commands. Then exercise what the PR touches:
   run the affected app, endpoint or job if you can do it locally.
3. **Report**: Say what fails or behaves oddly, with the command and the output that shows it, and what
   you couldn't test.

Don't post comments, don't vote, don't push, and don't change the code.

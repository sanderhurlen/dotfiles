---
name: explain-pr
description: >
    Explain an Azure DevOps pull request to me without touching it: what changes and why, what to look at
    closely, and the risk. Use when asked to explain a PR, or when fleet starts an explain agent
    ("/explain-pr 6966 …").
argument-hint: '<pr-id> [«title» av <author>] [url]'
allowed-tools: Bash, Read, Grep, Glob
---

# Explain a PR

Read only. Talk to me in Norwegian.

1. **The PR**: From `$ARGUMENTS`: the PR id, and maybe title, author and URL. Read the description and the
   work items it links (`az repos pr work-item list --id <id>`, then `wi show <wi>` for each).
2. **The changes**: In a local clone of the repo, `git fetch origin <source> <target>` and
   `git diff origin/<target>...origin/<source>`. No clone: read the changes in ADO
   (`az repos pr show --id <id>` and the PR's iterations).
3. **Explain**: Give me what changes and why, what I should look at closely, and the risk: behaviour that
   changes, contracts across repos, migrations, what isn't tested.

Never post comments, vote, push or change anything.

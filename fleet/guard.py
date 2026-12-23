#!/usr/bin/env python3
"""fleet/guard.py — PreToolUse hook (Bash) for the agents fleet's work queue starts (bin/fleet gives it with
--settings). They run without permission prompts and without me watching, so this refuses what they must
leave to me: force-push and pushing the default branch, completing/approving PRs, running pipelines, deploying,
and changing anything in Azure. Exit 2 blocks the call and gives Claude the reason.

It catches mistakes, not intent: a script the agent writes itself is not looked into. No sandbox."""

import json
import os
import re
import shlex
import sys

DEFAULT = {"main", "master", "develop"}
READ = re.compile(r"(show|list|query|version|help|exists|download|logs?|tail|(show|list|get|check)-.+)$")
AZ_OK = (("repos", "pr", "create"), ("account", "set"), ("devops", "configure"), ("bicep", "build"), ("bicep", "lint"))
PREFIX = {"sudo", "command", "env", "nohup", "time", "exec", "xargs", "then", "do", "else", "!", "{"}
OPS = set(";&|()\n")


def commands(text):
    """The simple commands in a shell line, each as its words. $(…) and `…` count as commands of their own."""
    text = re.sub(r"\\\n", " ", text)
    text = text.replace("$(", " ; ").replace("`", " ; ").replace("\n", " ; ")
    lex = shlex.shlex(text, posix=True, punctuation_chars=";&|()")
    lex.whitespace_split, lex.commenters = True, ""
    out, cur = [], []
    try:
        for w in lex:
            if w and set(w) <= OPS:
                out.append(cur)
                cur = []
            else:
                cur.append(w)
    except ValueError:  # an unclosed quote (heredoc, say): plain words are close enough
        return [strip(p.split()) for p in re.split(r"[;&|()]+", text)]
    return [strip(c) for c in out + [cur]]


def strip(words):
    """Without what stands before the command: VAR=x, sudo, env …"""
    while words and (words[0] in PREFIX or re.match(r"\w+=", words[0])):
        words = words[1:]
    return words


def refuse(words, branch=lambda: ""):
    """Why the command is left to me, or ""."""
    if not words:
        return ""
    cmd, args = os.path.basename(words[0]), words[1:]
    if cmd in ("bash", "sh", "zsh", "eval"):
        inner = args[args.index("-c") + 1:][:1] if "-c" in args else [" ".join(args)] if cmd == "eval" else []
        return next((r for t in inner for c in commands(t) if (r := refuse(c, branch))), "")
    if cmd == "git":
        while args and args[0].startswith("-"):  # git -C dir push
            args = args[2:] if args[0] in ("-C", "-c") else args[1:]
        if args[:1] != ["push"]:
            return ""
        flags, rest = [a for a in args[1:] if a.startswith("-")], [a for a in args[1:] if not a.startswith("-")]
        if any(f.startswith("--force") or re.match(r"-[a-zA-Z]*f", f) or f == "--mirror" for f in flags) \
                or any(r.startswith("+") for r in rest[1:]):
            return "force-push"
        to = [r.split(":")[-1].removeprefix("refs/heads/") for r in rest[1:]]
        to = [branch() if t in ("", "HEAD") else t for t in to or [branch()]]
        if "--all" in flags or DEFAULT & set(to):
            return "push til default-branchen"
        if "--delete" in flags or "-d" in flags or any(r.startswith(":") for r in rest[1:]):
            return "sletting av brancher på remote"
    pos = [a for a in args if not a.startswith("-")]
    if cmd == "wr" and pos[:1] and pos[0] in ("complete", "abandon", "post"):
        return f"wr {pos[0]}"
    if cmd == "fleet" and pos:
        return "fleet"
    if cmd == "wp" and pos[:1] and pos[0] in ("run", "approve", "retry", "upkeep"):
        return f"wp {pos[0]}"
    if cmd == "az":
        n = next((i for i, a in enumerate(args) if a.startswith("-")), len(args))
        path = tuple(args[:n])
        if path[:1] == ("rest",):
            m = next((args[i + 1] for i, a in enumerate(args[:-1]) if a in ("--method", "-m")), "get")
            m = next((a.split("=", 1)[1] for a in args if a.startswith("--method=")), m)
            return "" if m.lower() == "get" else f"az rest {m}"
        if path[:2] == ("devops", "invoke"):
            m = next((args[i + 1] for i, a in enumerate(args[:-1]) if a == "--http-method"), "get")
            return "" if m.lower() == "get" else f"az devops invoke {m}"
        if path[:2] == ("repos", "pr") and "--auto-complete" in args:
            return "auto-complete"
        if not path or path[0] == "boards" or any(path[:len(ok)] == ok for ok in AZ_OK) \
                or any(READ.match(p) for p in path[1:]):
            return ""
        return "az " + " ".join(path[:4])
    if cmd in ("azd", "func") and pos[:1] and pos[0] in ("up", "deploy", "provision", "down", "azure"):
        return f"{cmd} {pos[0]}"
    if cmd in ("terraform", "tofu", "pulumi") and pos[:1] and pos[0] in ("apply", "destroy", "import", "up"):
        return f"{cmd} {pos[0]}"
    return ""


def main():
    try:
        e = json.load(sys.stdin)
        text = e["tool_input"]["command"]
    except (ValueError, KeyError, TypeError):
        return 0

    def branch():
        import subprocess
        return subprocess.run(["git", "-C", e.get("cwd") or ".", "branch", "--show-current"],
                              capture_output=True, text=True).stdout.strip()
    for c in commands(text):
        if why := refuse(c, branch):
            print(f"Stoppet av fleet/guard.py: {why}. Du jobber alene fra arbeidskøen, og dette gjør Sander selv. "
                  f"Ikke finn en vei rundt. Kan saken ikke gjøres ferdig uten, stopp og si hvorfor.", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

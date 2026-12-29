"""Where my merged PRs are on their way to production, for fleet's solar tab. Only reads.

A pull request is out when a run on its target branch that has its merge commit finished the deploy to prod — its
own run, or a later one: most of them go out with a later one. Until then it stands under the run that carries it
furthest: one waiting for approval (nearest prod, then newest), else one at work, else how the newest one ended.
Works on any pipeline whose stages say what they do and where: «Deploy to Staging», «Publish to Production» …"""

import concurrent.futures
import datetime
import re
import urllib.parse

from .when import ts

DAYS = 14   # merged longer ago than this isn't followed
RUNS = 100  # newest runs read per repo
DOES = re.compile(r"\b(deploy|publish|upload|release|promote)", re.I)
NOT = re.compile(r"preview|what-?if|validate|drift", re.I)
ENVS = (("prod", re.compile(r"\b(prod|live\b)", re.I)), ("staging", re.compile(r"\b(stag|to test\d*\b|qa\b|uat\b)", re.I)),
        ("dev", re.compile(r"\bdev", re.I)))
RANK = {None: 0, "dev": 1, "staging": 2, "prod": 3}
INFRA = re.compile(r"\binfra", re.I)
BAD = ("failed",)


def env(stage):
    """The environment a stage deploys to, or None."""
    if not DOES.search(stage) or NOT.search(stage):
        return None
    return next((e for e, rx in ENVS if rx.search(stage)), None)


class Run:
    """One pipeline run on a branch, read from its timeline."""
    def __init__(self, raw, records, org, project):
        self.id, self.commit, self.project = raw["id"], raw.get("sourceVersion") or "", project
        self.raw, self.records = raw, records
        self.pipeline, self.status, self.result = raw["definition"]["name"], raw.get("status"), raw.get("result")
        self.at = ts(raw.get("finishTime") or raw.get("startTime") or raw.get("queueTime"))
        self.url = f"{org}/{urllib.parse.quote(project)}/_build/results?buildId={self.id}"
        by_id = {r["id"]: r for r in records}
        stages = sorted((r for r in records if r["type"] == "Stage"), key=lambda r: r.get("order") or 0)
        self.stages = [(r["name"], env(r["name"]), r.get("result") if r.get("state") == "completed" else r.get("state"))
                       for r in stages]
        # an infra stage alone doesn't bring the app anywhere, unless infra is all this pipeline deploys
        own = [s for s in self.stages if s[1] and not INFRA.search(s[0])] or [s for s in self.stages if s[1]]
        self.deploys = bool(own)
        self.done = {e for e in RANK if e and (st := [s for _, x, s in own if x == e])
                     and any(s in ("succeeded", "succeededWithIssues") for s in st)
                     and all(s in ("succeeded", "succeededWithIssues", "skipped") for s in st)}
        ends = [ts(r["finishTime"]) for r in stages if env(r["name"]) == "prod" and r.get("finishTime")
                and r.get("result") in ("succeeded", "succeededWithIssues")]
        self.prod_at = max(ends, default=self.at) if "prod" in self.done else None  # when it was in prod
        self.failed = [n for n, _, s in self.stages if s in BAD]
        self.active = [n for n, _, s in self.stages if s == "inProgress"]
        self.waiting, self.since = [], None  # stages waiting for approval, and since when
        self.approvals = {}  # {stage waiting: [approval ids]}: the checkpoint record's id is the approval's
        for r in records:
            if r["type"] == "Checkpoint.Approval" and r.get("state") != "completed" and self.status != "completed":
                st = by_id.get((by_id.get(r.get("parentId")) or {}).get("parentId"))
                if st:
                    self.waiting.append(st["name"])
                    self.approvals.setdefault(st["name"], []).append(r["id"])
        self.denied = any(r["type"] == "Checkpoint.Approval" and r.get("state") == "completed"
                          and r.get("result") != "succeeded" for r in records)  # said no to, or left until it expired
        if self.waiting:
            self.since = max((ts(r["finishTime"]) for r in stages if r.get("finishTime")), default=self.at)

    @property
    def reached(self):
        """The environment nearest prod it deployed to."""
        return max(self.done, key=RANK.get, default=None)

    @property
    def next(self):
        """The environment nearest prod that waits for approval."""
        return max((env(n) for n in self.waiting), key=RANK.get, default=None)

    @property
    def idle(self):
        """Finished without deploying anything or failing: a scheduled or cancelled run that says nothing."""
        return self.status == "completed" and not self.done and not self.failed


class Shipped:
    """A merged pull request of mine that isn't in prod."""
    def __init__(self, raw, org):
        self.id, self.title = raw["pullRequestId"], raw.get("title") or ""
        self.repo, self.project = raw["repository"]["name"], raw["repository"]["project"]["name"]
        self.commit = (raw.get("lastMergeCommit") or {}).get("commitId") or ""
        self.merged = ts(raw["closedDate"])
        self.key = f"solar-pr-{self.id}"
        self.url = f"{org}/{urllib.parse.quote(self.project)}/_git/{urllib.parse.quote(self.repo)}/pullrequest/{self.id}"


class Batch:
    """The pull requests that one run carries, and how it stands: waiting | running | failed | stopped | none."""
    def __init__(self, run, state, prs, reached=None):
        self.run, self.state, self.prs, self.reached = run, state, prs, reached
        self.repo, self.project = prs[0].repo, prs[0].project
        self.id = run.id if run else prs[0].id
        self.key = f"solar-{state}-{self.repo}-{self.id}"
        self.url = run.url if run else prs[0].url

    @property
    def moving(self):
        """On its way out, as opposed to stopped short of prod."""
        return self.state in ("waiting", "running", "none")


def carrier(runs):
    """(run, state, reached) for a commit, from the runs that have it, newest first; None when it's in prod."""
    if any("prod" in r.done for r in runs):
        return None
    reached = max((r.reached for r in runs), key=RANK.get, default=None)
    waiting = [r for r in runs if r.waiting]
    if waiting:
        return max(waiting, key=lambda r: (RANK[r.next], r.id)), "waiting", reached
    if live := [r for r in runs if r.status != "completed"]:
        return live[0], "running", reached
    if not runs:
        return None, "none", reached
    last = next((r for r in runs if not r.idle), runs[0])
    return last, "failed" if last.failed else "stopped", reached


class Solar:
    """Reads from ADO and remembers what can't change: finished runs' timelines, and which commit has which."""
    def __init__(self, rest, org, me):
        self.rest, self.org, self.me = rest, org, me
        self.timelines, self.has = {}, {}
        self.shipped, self.found = [], []  # [(Shipped, the run that took it to prod)]: of the last read, and of the one at work

    def timeline(self, project, raw):
        key = (raw["id"], raw.get("finishTime"))  # a stage run again gives a finished run a new end
        if raw.get("status") == "completed" and key in self.timelines:
            return self.timelines[key]
        recs = (self.rest(f"build/builds/{raw['id']}/timeline", project=project) or {}).get("records") or []
        if raw.get("status") == "completed":
            self.timelines[key] = recs
        return recs

    def contains(self, project, repo_id, commit, run):
        """Whether the run was built from a commit that has this one."""
        if commit == run.commit:
            return True
        key = (commit, run.commit)
        if key not in self.has:
            q = urllib.parse.urlencode({"baseVersion": commit, "baseVersionType": "commit", "targetVersion": run.commit,
                                        "targetVersionType": "commit", "$top": 1})
            d = self.rest(f"git/repositories/{repo_id}/diffs/commits?{q}", project=project)
            self.has[key] = d.get("behindCount") == 0
        return self.has[key]

    def lane(self, project, repo_id, ref, prs, pool):
        """The batches of one repo's branch; [] when nothing deploys from it."""
        q = urllib.parse.urlencode({"repositoryId": repo_id, "repositoryType": "TfsGit", "branchName": ref,
                                    "$top": RUNS, "queryOrder": "queueTimeDescending"})
        raws = self.rest(f"build/builds?{q}", project=project)["value"]
        first = min(p.merged for p in prs)
        # one older run per pipeline too: it says whether anything deploys from here before the first run is queued
        old, use = set(), []
        for b in raws:
            if ts(b["queueTime"]) >= first - datetime.timedelta(minutes=5):
                use.append(b)
            elif b["definition"]["id"] not in old:
                old.add(b["definition"]["id"])
                use.append(b)
        runs = [Run(b, recs, self.org, project) for b, recs in
                zip(use, pool.map(lambda b: self.timeline(project, b), use))]
        # a run whose build failed or that was just queued may not show its stages yet: go by its pipeline
        ids = {r.raw["definition"]["id"] for r in runs if r.deploys}
        runs = sorted((r for r in runs if r.raw["definition"]["id"] in ids), key=lambda r: -r.id)
        if not runs:
            return []
        found = {}
        for p in prs:
            on = [r for r in runs if ts(r.raw["queueTime"]) >= p.merged - datetime.timedelta(minutes=5)]
            # oldest first: the run that took it out, most often its own
            out = next((r for r in reversed(on) if "prod" in r.done and self.contains(project, repo_id, p.commit, r)), None)
            if out:
                self.found.append((p, out))
                continue  # as most are: no need to ask about the other runs
            has = list(pool.map(lambda r: self.contains(project, repo_id, p.commit, r), on))
            c = carrier([r for r, h in zip(on, has) if h])
            if c:
                run, state, reached = c
                found.setdefault((run.id if run else None, state), (run, state, [], []))[2].append(p)
                found[run.id if run else None, state][3].append(reached)
        return [Batch(run, state, ps, min(rs, key=RANK.get)) for run, state, ps, rs in found.values()]

    def read(self):
        """(batches, errors): by repo, what's furthest first. One repo that can't be read doesn't stop the others."""
        since = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=DAYS)
        q = urllib.parse.urlencode({"searchCriteria.creatorId": self.me, "searchCriteria.status": "completed",
                                    "searchCriteria.queryTimeRangeType": "closed",
                                    "searchCriteria.minTime": since.strftime("%Y-%m-%dT%H:%M:%SZ"), "$top": 200})
        lanes, self.found = {}, []
        for raw in self.rest(f"git/pullrequests?{q}")["value"]:
            p = Shipped(raw, self.org)
            if p.commit and p.merged >= since:
                lanes.setdefault((p.project, raw["repository"]["id"], raw["targetRefName"]), []).append(p)
        out, errors = [], []
        with concurrent.futures.ThreadPoolExecutor(8) as pool, concurrent.futures.ThreadPoolExecutor(4) as outer:
            jobs = {outer.submit(self.lane, *k, ps, pool): ps for k, ps in lanes.items()}
            for job, ps in jobs.items():
                try:
                    out += job.result()
                except (RuntimeError, OSError, KeyError, ValueError) as e:
                    errors.append(f"{ps[0].repo}: {e}")
        self.shipped = self.found
        for b in out:
            b.prs.sort(key=lambda p: -p.id)
        order = ("failed", "waiting", "running", "none", "stopped")
        return sorted(out, key=lambda b: (b.repo.lower(), order.index(b.state), -b.id)), errors

"""How what's in production is doing, for fleet's doctor tab: Azure alerts, errors that aren't normal, my last deploys and
certificates about to expire. Only reads: Resource Graph and Application Insights, with az's login.

An error counts when it differs from the service's own last week: a kind not seen then, or many times its usual rate.
The steady ones are left out — a number that is always there teaches me to not look."""

import concurrent.futures
import datetime
import fnmatch
import re
import time
import urllib.parse

from .net import request
from .tracker import sh
from .when import ts

ARM, INSIGHTS = "https://management.azure.com", "https://api.applicationinsights.io"
PORTAL = "https://portal.azure.com/"
WEEK = datetime.timedelta(days=7)
DAY = datetime.timedelta(days=1)
NEW = 3          # an error not seen the week before counts from this many
SPIKE = 5        # one that was there counts from this many …
TIMES = 4        # … and this many times its usual rate
CERT_DAYS = 30   # a certificate this close to its end is shown
SETTLE = datetime.timedelta(minutes=30)  # a deploy younger than this and without errors is still being watched
NOT_PROD = re.compile(r"staging|\bdev\b|\btest\b", re.I)

ALERTS = """alertsmanagementresources | where type =~ 'microsoft.alertsmanagement/alerts'
| extend e = properties.essentials
| where e.monitorCondition =~ 'Fired' and e.alertState !~ 'Closed' and todatetime(e.startDateTime) > ago(14d)
| project id, rule = tostring(e.alertRule), sev = tostring(e.severity), at = tostring(e.startDateTime),
  target = tostring(e.targetResourceName), rg = tostring(e.targetResourceGroup)"""
# rules whose alerts never resolve by themselves: each stays Fired for good, so only today's say anything
STATELESS = """resources | where type in~ ('microsoft.insights/scheduledqueryrules', 'microsoft.insights/metricalerts')
| where properties.autoMitigate == false | project id"""
COMPONENTS = """resources | where type =~ 'microsoft.insights/components' and resourceGroup endswith '-prod'
| project id, name, app = tostring(properties.AppId)"""
CERTS = """resources | where type in~ ('microsoft.web/certificates', 'microsoft.app/managedenvironments/certificates')
| where resourceGroup contains 'prod' | project id, name, rg = resourceGroup, ends = tostring(properties.expirationDate)"""

ERRORS = """let since = datetime({since}); union
(exceptions | where timestamp > since - 7d
 | summarize n = sumif(itemCount, timestamp >= since), prior = sumif(itemCount, timestamp < since), seenAt = max(timestamp)
   by role = tolower(cloud_RoleName), what = problemId | extend fault = 'exception', total = 0, totalPrior = 0),
(requests | where timestamp > since - 7d
 | summarize n = sumif(itemCount, timestamp >= since and toint(resultCode) >= 500),
   prior = sumif(itemCount, timestamp < since and toint(resultCode) >= 500), seenAt = maxif(timestamp, toint(resultCode) >= 500),
   total = sumif(itemCount, timestamp >= since), totalPrior = sumif(itemCount, timestamp < since)
   by role = tolower(cloud_RoleName) | extend fault = '5xx', what = '')
| where n > 0 | project fault, role, what, n, prior, seenAt, total, totalPrior"""


def now():
    return datetime.datetime.now(datetime.timezone.utc)


class Azure:
    """Tokens from az, one per resource, and the two queries the tab needs."""
    def __init__(self):
        self.tokens = {}

    def token(self, resource):
        tok, ends = self.tokens.get(resource, (None, 0))
        if time.time() > ends - 300:
            out = sh("az", "account", "get-access-token", "--resource", resource, "--query", "[accessToken, expires_on]",
                     "-o", "tsv").split()
            if len(out) != 2:
                raise RuntimeError("ikke logget inn i Azure (`az login`)")
            tok, ends = self.tokens[resource] = out[0], int(out[1])
        return tok

    def post(self, resource, path, body):
        return request(resource + path, body, "POST", {"Authorization": f"Bearer {self.token(resource)}",
                                                       "Content-Type": "application/json"}, retry=True)  # both only read

    def graph(self, query):
        return self.post(ARM, "/providers/Microsoft.ResourceGraph/resources?api-version=2022-10-01",
                         {"query": query, "options": {"resultFormat": "objectArray", "$top": 1000}})["data"]

    def insights(self, app, query):
        """The rows as dicts. No timespan is sent, so the query's own time filter is the only one."""
        t = self.post(INSIGHTS, f"/v1/apps/{app}/query", {"query": query})["tables"][0]
        names = [c["name"] for c in t["columns"]]
        return [dict(zip(names, r)) for r in t["rows"]]


class Alert:
    """An alert rule that's firing: its newest alert, and how many there are."""
    def __init__(self, raws):
        a = max(raws, key=lambda a: a["at"])
        self.id, self.n, self.at = a["id"], len(raws), ts(a["at"])
        self.rule, self.target = a["rule"].rsplit("/", 1)[-1], a.get("target") or ""
        self.sev = int(re.sub(r"\D", "", a["sev"]) or 4)
        self.key = f"doctor-alert-{a['rule'].lower()}"
        self.mark = f"{self.key}@{a['at']}"  # one that fires again is news
        self.url = f"{PORTAL}#blade/Microsoft_Azure_Monitoring/AlertDetailsTemplateBlade/alertId/{urllib.parse.quote(self.id, safe='')}"


class Fault:
    """An error of one service that isn't normal for it."""
    def __init__(self, comp, row, since):
        self.component, self.kind, self.what = comp["name"].lower(), row["fault"], " ".join((row["what"] or "").split())[:200]
        self.role, self.n, self.last, self.since = row["role"] or "", int(row["n"]), ts(row["seenAt"]), since
        self.new, self.total = not row["prior"], int(row["total"])
        self.usual = usual(row, since)
        self.key = f"doctor-{self.kind}-{self.component}/{self.role}-{self.what}"
        self.mark = self.key
        self.url = f"{PORTAL}#@/resource{comp['id']}/failures"

    @property
    def service(self):
        return self.role or f"nettleser ({re.sub(r'^appinsight-', '', self.component)})"


class Cert:
    def __init__(self, raw):
        self.name, self.ends = raw["name"], ts(raw["ends"])
        self.key = self.mark = f"doctor-cert-{raw['id'].lower()}"
        self.url = f"{PORTAL}#@/resource{raw['id']}"

    @property
    def days(self):
        return (self.ends - now()).days


class Deploy:
    """A run that took PRs of mine to prod: what is wrong in its services since. faults None: no service is known for the repo,
    or it couldn't be read (error)."""
    def __init__(self, run, prs, faults, error=""):
        self.run, self.prs, self.faults, self.error, self.at = run, prs, faults, error, run.prod_at
        self.repo, self.url = prs[0].repo, run.url
        self.key = self.mark = f"doctor-deploy-{run.id}"

    @property
    def state(self):
        return "unknown" if self.faults is None else "bad" if self.faults else \
            "watching" if now() - self.at < SETTLE else "ok"


def usual(row, since):
    """How many there would be in the window at last week's pace: for 5xx by the traffic, else by the time."""
    if row["fault"] == "5xx":
        return row["prior"] / row["totalPrior"] * row["total"] if row["totalPrior"] else 0
    return row["prior"] * ((now() - since) / WEEK)


def odd(row, since):
    """Whether a row of ERRORS is worth showing."""
    if not row["prior"]:
        return row["n"] >= NEW
    return row["n"] >= SPIKE and row["n"] >= TIMES * usual(row, since)


class Doctor:
    """apps: {repo: ["component/role", …]}, * allowed, from fleet's config: which services a repo deploys."""
    def __init__(self, apps, azure=None):
        self.az, self.apps = azure or Azure(), {r.lower(): [p.lower() for p in ps] for r, ps in apps.items()}
        self.comps = []

    def covers(self, repo, component, role):
        return any(fnmatch.fnmatchcase(f"{component}/{role}".lower(), p) for p in self.apps.get(repo.lower(), ()))

    def repo_of(self, fault):
        return next((r for r in self.apps if self.covers(r, fault.component, fault.role)), None)

    def alerts(self):
        silent = {r["id"].lower() for r in self.az.graph(STATELESS)}
        rules = {}
        for a in self.az.graph(ALERTS):
            rule = a["rule"].lower()
            if "prod" not in (a.get("rg") or "").lower() + rule or NOT_PROD.search(f"{rule.rsplit('/', 1)[-1]} {a.get('target')}"):
                continue
            if rule in silent and now() - ts(a["at"]) > DAY:
                continue
            rules.setdefault(rule, []).append(a)
        return sorted((Alert(xs) for xs in rules.values()), key=lambda a: (a.sev, -a.at.timestamp()))

    def faults(self, comp, since):
        rows = self.az.insights(comp["app"], ERRORS.replace("{since}", since.strftime("%Y-%m-%dT%H:%M:%SZ")))
        return sorted((Fault(comp, r, since) for r in rows if not NOT_PROD.search(r["role"] or "") and odd(r, since)),
                      key=lambda f: (f.service, f.kind != "5xx", -f.n))

    def certs(self):
        return sorted((c for c in (Cert(r) for r in self.az.graph(CERTS) if r.get("ends")) if c.days < CERT_DAYS), key=lambda c: c.ends)

    def deploy(self, run, prs):
        comps = [c for c in self.comps if any(fnmatch.fnmatchcase(c["name"].lower(), p.split("/")[0])
                                              for p in self.apps.get(prs[0].repo.lower(), ()))]
        if not comps:
            return Deploy(run, prs, None)
        try:
            return Deploy(run, prs, [f for c in comps for f in self.faults(c, run.prod_at) if self.covers(prs[0].repo, f.component, f.role)])
        except (RuntimeError, OSError, KeyError, ValueError) as e:
            return Deploy(run, prs, None, str(e))

    def read(self, shipped=()):
        """(alerts, faults, deploys, certs, errors). shipped: Solar.shipped. What can't be read is an error, the rest stands."""
        errors, runs = [], {}

        def got(what, job, default=()):
            try:
                return job.result()
            except (RuntimeError, OSError, KeyError, ValueError) as e:
                errors.append(f"{what}: {e}")
                return list(default)
        self.az.token(ARM), self.az.token(INSIGHTS)  # once, not by every thread; not logged in stops here
        for p, run in shipped:
            if run.prod_at and now() - run.prod_at < DAY:
                runs.setdefault(run.id, (run, []))[1].append(p)
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            alerts, certs, comps = pool.submit(self.alerts), pool.submit(self.certs), pool.submit(self.az.graph, COMPONENTS)
            self.comps = got("App Insights", comps, self.comps)
            since = now() - DAY
            faults = [(c["name"], pool.submit(self.faults, c, since)) for c in self.comps if not NOT_PROD.search(c["name"])]
            deploys = [pool.submit(self.deploy, *r) for r in runs.values()]
            return (got("alerts", alerts), [f for name, j in faults for f in got(name, j)],
                    sorted((j.result() for j in deploys), key=lambda d: -d.at.timestamp()), got("sertifikater", certs), errors)

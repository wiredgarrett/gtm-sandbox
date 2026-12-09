"""The 24-week GTM AI Builder roadmap, as data.

Source of truth for what counts as progress: five phases, the tasks inside them and the
gate that closes each phase. Edit this file (not the database) when the plan changes;
`gtm sync` then reconciles the task list without touching logged history.

Week numbers are 1-based and match the roadmap document. A task with week=None is
undated ("do it whenever") and never blocks a gate on its own unless listed in `gate.tasks`.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Task:
    key: str                 # stable id used on the command line
    title: str
    week: int | None = None  # roadmap week this belongs to
    phase: int = 0           # filled in from the enclosing Phase
    xp: int = 10             # XP for completing it
    evidence: str = ""       # what "done" has to look like, shown by `gtm next`


@dataclass(frozen=True)
class Gate:
    key: str
    phase: int
    title: str               # the roadmap's own gate wording
    xp_first_try: int = 100
    xp_retry: int = 60       # passed on a later attempt
    tasks: tuple[str, ...] = ()   # tasks that must be done before the gate can pass


@dataclass(frozen=True)
class Phase:
    number: int
    slug: str
    title: str               # also the rank name you get when you pass its gate
    weeks: tuple[int, int]
    summary: str
    gates: tuple[Gate, ...] = field(default_factory=tuple)


PHASES: tuple[Phase, ...] = (
    Phase(
        number=1, slug="setup", title="Setup", weeks=(1, 1),
        summary="Free Salesforce org, tools installed, one repo, capped API budget, baseline minutes logged.",
        gates=(Gate("gate-setup", 1, "Log in to the org, run `sf org list`, push a commit.",
                    tasks=("org", "trailhead", "tools", "repo", "local-model", "vault")),),
    ),
    Phase(
        number=2, slug="admin", title="Salesforce Admin", weeks=(2, 6),
        summary="Build Lakeshore Audio: data model, security, Flow automation, reports, one Agentforce action.",
        gates=(Gate("gate-admin", 2, "Someone else can follow the dealer model; you can explain profiles vs permission sets and Flow vs code.",
                    tasks=("w2-model", "w3-security", "w4-flow", "w5-reports", "w6-agentforce")),),
    ),
    Phase(
        number=3, slug="code", title="Salesforce From Code", weeks=(7, 10),
        summary="Drive the org from Python: OAuth + SOQL, synthetic data at scale, reads and writes, CDC events.",
        gates=(Gate("gate-code", 3, "One script loads ~1,650 records, updates them, reacts to a stage change, logs everything, no secrets in code.",
                    tasks=("w7-auth", "w8-synthetic", "w9-crud", "w10-events")),),
    ),
    Phase(
        number=4, slug="data", title="Data and SQL", weeks=(11, 14),
        summary="Nightly sync into DuckDB, fifteen hand-written queries checked against Salesforce reports, dbt, Streamlit.",
        gates=(Gate("gate-data", 4, "Your SQL matches the Salesforce reports record for record and you can explain every join.",
                    tasks=("w11-sync", "w12-queries", "w13-dbt", "w14-dashboard")),),
    ),
    Phase(
        number=5, slug="ai", title="AI Builds With Evals", weeks=(15, 20),
        summary="Lead router, call-to-CRM pipeline, pre-call brief agent with a graded test set, guardrails, MCP.",
        gates=(Gate("gate-ai", 5, "The brief agent clears your threshold on its test set and all three builds run end to end on sandbox data.",
                    tasks=("w15-router", "w16-callcrm", "w17-brief", "w19-guardrails", "w20-audit")),),
    ),
    Phase(
        number=6, slug="operate", title="Operate, Show, Apply", weeks=(21, 24),
        summary="Cost and reliability dashboard, demo videos, portfolio site with case studies, applications out.",
        gates=(Gate("gate-operate", 6, "Two builds live on your site with a case study, a video and one number; applications are out.",
                    tasks=("w21-cost", "w22-videos", "w23-site", "w24-apply")),),
    ),
)

# Tasks that sit outside the weekly rhythm but still count.
EXTRA_TASKS: tuple[Task, ...] = (
    Task("baseline-minutes", "Start the two-week log of meeting-prep and note-entry minutes", week=1, xp=15,
         evidence="Two weeks of logged minutes; this is the brief agent's baseline."),
    Task("case-studies-2", "Write up two tools you've already shipped as case studies", week=1, xp=40,
         evidence="Six-field case study for each: baseline, value type, confidence, out of scope, measurement, cost."),
    Task("dx-mcp", "Try the Salesforce DX MCP server from Claude Code and check its work by hand", week=None, xp=20),
    Task("clay", "Optional: rebuild dealer matching as a Clay enrichment waterfall", week=None, xp=30),
    Task("agentforce-exam", "Optional: Agentforce Specialist exam", week=None, xp=150),
)

TASKS: tuple[Task, ...] = (
    # Phase 1 - setup
    Task("org", "Sign up for a free Salesforce Developer Edition org", week=1, xp=15,
         evidence="Org URL and username recorded; log in at least monthly or it gets deleted after 45 days."),
    Task("trailhead", "Link a free Trailhead account to the org", week=1, xp=10),
    Task("tools", "Install sf CLI, Node.js LTS, Python, DuckDB and Git on the Mac mini", week=1, xp=15),
    Task("repo", "Create one GitHub repo, gtm-sandbox, with a folder per build and an hours log", week=1, xp=15),
    Task("local-model", "Serve Qwen through LM Studio behind one small wrapper so swapping models is config", week=1, xp=20),
    Task("vault", "Add the roadmap to the Obsidian vault so it sits with other project tracking", week=1, xp=5),

    # Phase 2 - admin
    Task("w2-model", "Week 2: data model (Dealer/End Customer record types, custom objects, lookup vs master-detail)", week=2, xp=20),
    Task("w3-security", "Week 3: permission sets for three personas, roles and sharing rules, tested as each user", week=3, xp=25),
    Task("w4-flow", "Week 4: lead routing flow, deal registration screen flow, discount approval, validation rules", week=4, xp=25),
    Task("w5-reports", "Week 5: pipeline by stage/tier/territory and one dashboard per persona", week=5, xp=20),
    Task("w6-agentforce", "Week 6: build one Agentforce action (summarize an account)", week=6, xp=25),

    # Phase 3 - code
    Task("w7-auth", "Week 7: OAuth via External Client App plus ten hand-written SOQL queries", week=7, xp=25),
    Task("w8-synthetic", "Week 8: generate ~1,650 records with local Qwen and load them with the Bulk API", week=8, xp=30),
    Task("w9-crud", "Week 9: create/update/upsert through REST with external IDs, error handling, logged writes, no secrets", week=9, xp=30),
    Task("w10-events", "Week 10: Change Data Capture subscriber in Python plus one Apex trigger with a test class", week=10, xp=30),

    # Phase 4 - data
    Task("w11-sync", "Week 11: nightly Salesforce to DuckDB sync keeping raw tables and a change log", week=11, xp=25),
    Task("w12-queries", "Week 12: fifteen queries by hand including two leak queries, each checked against a report", week=12, xp=35),
    Task("w13-dbt", "Week 13: dbt staging and mart models with null/duplicate/relationship tests", week=13, xp=25),
    Task("w14-dashboard", "Week 14: Streamlit territory heatmap plus exact-then-fuzzy dealer matching with a match rate", week=14, xp=30),

    # Phase 5 - ai
    Task("w15-router", "Week 15: lead router, rules first and an LLM only for ambiguous leads, reason logged to Salesforce", week=15, xp=35),
    Task("w16-callcrm", "Week 16: transcript to validated JSON (summary, next steps, risk flags) written to the opportunity", week=16, xp=35),
    Task("w17-brief", "Weeks 17-18: pre-call brief agent with a graded 25-case test set written before tuning", week=17, xp=60,
         evidence="Test set exists before tuning; deterministic checks over model self-grading; rerun after every prompt change."),
    Task("w17-pilot", "Weeks 17-18: two-week pilot with one person in sales, public information only", week=17, xp=50,
         evidence="One before-and-after number recorded."),
    Task("w19-guardrails", "Week 19: strip personal data, prove prompt injection is ignored, least-privilege API user", week=19, xp=35),
    Task("w19-mcp", "Week 19: Hosted MCP Servers plus a small read-only MCP server of your own over the warehouse", week=19, xp=30),
    Task("w20-audit", "Week 20: agent audit - where it failed, what became deterministic, what still needs a human", week=20, xp=30),

    # Phase 6 - operate
    Task("w21-cost", "Week 21: dashboard of tokens, cost, speed and usage per run; alerting and prompt rollback", week=21, xp=30),
    Task("w22-videos", "Week 22: two-minute video per build plus a replay demo from one logged run", week=22, xp=35),
    Task("w23-site", "Week 23: portfolio site with system map and six-field case studies", week=23, xp=45),
    Task("w24-apply", "Week 24: one resume line per build with its number and a practiced 45-minute walkthrough", week=24, xp=40),
)

# From the code gate onward the roadmap asks for one application or outreach message a week.
OUTREACH_START_WEEK = 10
OUTREACH_XP = 30

ALL_TASKS: dict[str, Task] = {t.key: t for t in (*TASKS, *EXTRA_TASKS)}
for _phase in PHASES:
    for _gate in _phase.gates:
        for _key in _gate.tasks:
            ALL_TASKS[_key].phase  # noqa: B018 - phase is set on the frozen dataclass below

# Freeze phases with task.phase populated from the enclosing phase.
_PHASE_OF_TASK = {t.key: p.number for p in PHASES for t in TASKS if t.week and p.weeks[0] <= t.week <= p.weeks[1]}


def _with_phase(task: Task) -> Task:
    return Task(task.key, task.title, task.week, _PHASE_OF_TASK.get(task.key, 0), task.xp, task.evidence)


TASKS = tuple(_with_phase(t) for t in TASKS)
EXTRA_TASKS = tuple(_with_phase(t) for t in EXTRA_TASKS)
ALL_TASKS = {t.key: t for t in (*TASKS, *EXTRA_TASKS)}

PHASE_BY_NUMBER = {p.number: p for p in PHASES}
GATE_BY_KEY = {g.key: g for p in PHASES for g in p.gates}


def phase_for_week(week: int) -> Phase | None:
    for phase in PHASES:
        if phase.weeks[0] <= week <= phase.weeks[1]:
            return phase
    return None


def tasks_for_phase(number: int) -> tuple[Task, ...]:
    return tuple(t for t in TASKS if t.phase == number)


def total_xp_available() -> int:
    """XP if every task is done and every gate passed first try."""
    task_xp = sum(t.xp for t in ALL_TASKS.values()) + OUTREACH_XP * 15
    gate_xp = sum(g.xp_first_try for p in PHASES for g in p.gates)
    return task_xp + gate_xp

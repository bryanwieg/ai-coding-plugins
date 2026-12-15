import re
from pathlib import Path

import pytest

from pd.cli import audit as audit_cli
from pd.render import assess as assess_render, audit as audit_render, stats as stats_render

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "skills" / "plan-in-phases" / "model-selection.md"
DRIVER = ROOT / "pd" / "rules" / "driver.py"


def test_model_selection_leaves_the_loop_to_the_driver():
    text = " ".join(GUIDE.read_text().split())
    session_loop = ["the implementer runs", "re-scores at", "At dispatch, re-score",
                    "retry it with `route --down", "rerun it with `route --up",
                    "**Stop and report:**", "stop and report, with the cause", "review pending"]
    assert [p for p in session_loop if p in text] == []
    named = set(re.findall(r"`([a-z]+-[a-z-]+)`", text)) & {"models-stale", "revise-capped", "builder-stopped"}
    halts = set(re.findall(r'"([a-z]+-[a-z-]+)"', DRIVER.read_text()))
    assert named == {"models-stale", "revise-capped", "builder-stopped"} <= halts


def test_levels_are_stage_kinds():
    history = {"structured-planning-notes.md", "structured-implementation-notes.md"}
    guides = [p for d in ("plan-in-phases", "implement-in-phases")
              for p in (ROOT / "skills" / d).glob("*.md") if p.name not in history]
    phrases = ["interfaces phase", "kind of phase", "skeleton-to-cutover"]
    hits = [(p.name, ph) for p in guides for ph in phrases
            if ph in " ".join(p.read_text().lower().split())]
    assert hits == []
    plan_dir = ROOT / "skills" / "plan-in-phases"
    retired = ["plan-guide.md", "phase-guide.md", "stage-kinds.md", "test-planning.md", "plan-reviewer.md",
               "phase-kinds.md"]
    assert [n for n in retired if (plan_dir / n).exists()] == []
    assert all((plan_dir / f"{n}.md").exists() for n in PLANNING)


PLANNING = ["layer-plan", "layer-outline", "layer-brief", "architecture-reviewer", "outline-reviewer"]


def test_coding_direction_only_for_builders():
    skills = ROOT / "skills"
    builder = " ".join((skills / "implement-in-phases" / "stage-builder.md").read_text().split())
    section = builder.split("## Build within the measured limits", 1)[1].split("## ", 1)[0]
    rules = ["standard library", "installed dependency", "abstraction, wrapper, option or config",
             "fewest changed lines", "at its root", "error handling", "`shortcut: <the limit>, <when to upgrade>`",
             "validation, data-loss handling, security or accessibility", "Comment only the why",
             "fallbacks or retries", "once where they enter", "immutable internals",
             "| 25 |", "| 3 |", "| 10 |", "| 5 |", "| 500 |", "Collapse scope", "registered helper",
             "Do not stop for it"]
    assert [r for r in ["Helpers:", "Definitions:", "Headroom:", "Previous attempt measured"]
            if r not in builder] == []
    assert [r for r in rules if r not in section] == []
    measured = builder.split("## Write it the way the phase review measures it", 1)[1].split("## ", 1)[0]
    kinds = ["split", "dense", "boundary", "pattern", "existing", "candidate", "duplicate", "residue"]
    assert [k for k in kinds if f"`{k}`" not in measured] == []
    report = builder.split("## Report", 1)[1].split("## ", 1)[0]
    assert [r for r in ["no closing lines", "no choices for the user"] if r not in report] == []
    assert "Reuse:" not in report
    others = [skills / "implement-in-phases" / n for n in ("phase-reviewer.md", "revise-guide.md",
                                                           "code-reviewer.md", "reuse-reviewer.md")] + \
             [skills / "plan-in-phases" / f"{n}.md" for n in PLANNING]
    coding = ["within the measured limits", "shortcut:", "standard library", "abstraction",
              "comment only", "minimum readable code", "immutable", "error handling"]
    hits = [(p.name, c) for p in others for c in coding if c in " ".join(p.read_text().lower().split())]
    assert hits == []


BANNED = re.compile(r"\b(simpl(e|er|est|y|if\w*)|complex(ity)?|complicated|hard(er)?|eas(y|ier|ily)|small(er|est)?"
                    r"|clean(er|ly)?|elegan(t|ce)|trivial(ly)?|straightforward|obvious(ly)?|large|clear(ly)?|nearby"
                    r"|plain(ly)?|readable|minimal|minor|major|big|difficult|reasonable|appropriate|proper|concise"
                    r"|sufficient)\b", re.IGNORECASE)


def test_no_undefined_judgment_words():
    allowed = {"small", "Clean"}
    guides = [p for p in (ROOT / "skills").glob("*/*.md") if not p.name.startswith("structured-")]
    # Only one-line backtick spans are exempt, so fenced blocks are checked as text.
    span = re.compile(r"`([^`\n]*)`")
    outside = [(p.name, m.group(0)) for p in guides for m in BANNED.finditer(span.sub("", p.read_text()))]
    quoted = [(p.name, m.group(1)) for p in guides for m in span.finditer(p.read_text())
              if BANNED.fullmatch(m.group(1)) and m.group(1) not in allowed]
    assert outside + quoted == []


def test_practice_reviewer_guides():
    guides = ROOT / "skills" / "implement-in-phases"
    kinds = {"code-reviewer.md": ["limit", "growth", "split", "dense", "boundary", "pattern", "lint"],
             "reuse-reviewer.md": ["orphan", "unreferenced", "residue", "duplicate", "forbidden", "candidate",
                                   "existing"]}
    shared = ["better alternative", "lowers at least one measured value, raises none past its limit",
              "| level low on code the phase added | `note` |", "`mismeasured`", "the line that shows the count",
              "the value the alternative reaches"]
    for name, names in kinds.items():
        raw = (guides / name).read_text()
        text = " ".join(raw.split())
        assert [k for k in names if f"| `{k}` |" not in text] == []
        assert [p for p in shared if p not in text] == []
        assert BANNED.findall(re.sub(r"`[^`]*`", "", raw)) == []
    structure = " ".join((guides / "code-reviewer.md").read_text().split())
    assert "in the same file first, then in the same directory" in structure
    assert "The driver runs round 2 itself, without a model" in structure
    assert "review-structure-r2" not in structure
    reuse = " ".join((guides / "reuse-reviewer.md").read_text().split())
    assert "Check each builder's Reuse line against the pack's Definitions" in reuse
    assert "Report only findings with `size` `local`" in reuse


def test_reviser_practice_rules():
    raw = (ROOT / "skills" / "implement-in-phases" / "revise-guide.md").read_text()
    section = raw.split("## A practice problem", 1)[1].split("\n## ", 1)[0]
    text = " ".join(section.split())
    terms = ["`practice: stage NN.n`", "more than 5 inputs", "two behaviours in one brief",
             "over a limit at base", "one or two calls away", "Never write `allow`",
             "escalate with the cause", "report `unchanged`", "leaves behaviour unchanged"]
    assert [t for t in terms if t not in text] == []
    assert BANNED.findall(re.sub(r"`[^`]*`", "", section)) == []


def test_reviewer_stance():
    phase = " ".join((ROOT / "skills" / "implement-in-phases" / "phase-reviewer.md").read_text().split())
    plan_dir = ROOT / "skills" / "plan-in-phases"
    architecture, outline = (" ".join((plan_dir / n).read_text().split())
                             for n in ("architecture-reviewer.md", "outline-reviewer.md"))
    stance = ["can be improved", "better alternative", "Do not argue that"]
    assert [(n, s) for n, g in (("phase", phase), ("architecture", architecture), ("outline", outline)) for s in stance if s not in g] == []
    removed = ["a structure you would have chosen differently", "does not need to be perfect",
               "code nothing calls, an option or wrapper", "plainly needs"]
    assert [r for r in removed if r in phase + architecture + outline] == []
    assert "(collapsing it into its caller)" in phase

def test_driver_command_not_redirected():
    skill = (ROOT / "skills" / "implement-in-phases" / "SKILL.md").read_text()
    blocks = re.findall(r"```\n(.*?)```", skill, re.DOTALL)
    commands = [b.strip() for b in blocks if "run-phase.py" in b]
    assert commands == ["python3 <plugin>/scripts/run-phase.py <phase dir>"]
    assert not re.search(r"[|]|>|\btee\b|2>&1", commands[0].replace("<plugin>", "").replace("<phase dir>", ""))


def headings(path):
    return {re.sub(r"^#+\s*(\d+\.\s*)?", "", line).strip() for line in path.read_text().splitlines() if line.startswith("#")}


def test_model_guide_split():
    skills = ROOT / "skills"
    routing, codex = {"Route each stage", "Limits", "Model calls"}, {"Builders in another tool", "Codex availability", "The routing rule"}
    assert not (routing | codex) & headings(GUIDE)
    assert routing <= headings(skills / "implement-in-phases" / "build-guide.md")
    assert codex <= headings(skills / "plan-in-phases" / "codex.md")
    link = r"\[[^\]]*\]\(((?!https?:)[^)#\s]+\.md)(?:#[^)\s]*)?\)"
    placeholders = {"01-<name>/phase.md", "../models.md"}
    missing, unknown = [], []
    for page in skills.rglob("*.md"):
        text = " ".join(page.read_text().split())
        targets = [t for t in re.findall(link, text) if page.name != "phase-file-template.md" or t not in placeholders]
        missing += [(page.name, t) for t in targets if not (page.parent / t).exists()]
        quoted = re.findall(r'"([^"]+)" in ' + link, text) + \
            [(s, t) for t, s in re.findall(link + r' (?:says \()?"([^"]+)"', text)] + \
            [(s, t) for t, s in re.findall(link + r'[^"\[]*?\(see "([^"]+)" there\)', text)]
        unknown += [(page.name, s, t) for s, t in quoted
                    if (page.parent / t).exists() and s not in headings(page.parent / t)]
    assert missing == [] and unknown == []


def test_guides_ask_for_handoff():
    guides = ROOT / "skills" / "implement-in-phases"
    texts = {n: " ".join((guides / n).read_text().split())
             for n in ("stage-builder.md", "revise-guide.md", "phase-reviewer.md")}
    assert all("`handoff`: at most 50 lines" in texts[n] and "`**Handoff**`" not in texts[n]
               for n in ("stage-builder.md", "revise-guide.md"))
    reviewer = texts["phase-reviewer.md"]
    assert "`handoff`: at most 50 lines" in reviewer and "`**Handoff**`" not in reviewer
    assert "pruned summary" in reviewer
    assert "not checked facts" in reviewer


def test_guides_ask_for_process_line():
    guides = ROOT / "skills" / "implement-in-phases"
    texts = {n: " ".join((guides / n).read_text().split())
             for n in ("stage-builder.md", "revise-guide.md", "phase-reviewer.md")}
    assert all("`process`: one sentence" in texts[n] and "or null for none" in texts[n]
               and "`Process:" not in texts[n] and "`Result:" not in texts[n]
               for n in ("stage-builder.md", "revise-guide.md"))
    assert "`reason.paths`" in texts["stage-builder.md"] and "outside <path>" not in texts["stage-builder.md"]
    reviewer = texts["phase-reviewer.md"]
    structure = " ".join((guides / "code-reviewer.md").read_text().split())
    for text in (reviewer, structure):
        assert all(f"- `{field}`" in text for field in ("findings", "verdict", "handoff", "process")), text
        assert "`process`: one sentence" in text and "or null for none" in text
        assert not any(x in text.split("## Report")[1] for x in ("`Process:", "`Verdict:", "`**Handoff**`"))
    assert "Review file to write" not in reviewer and "Review file to write: `<plan>" not in structure


def test_assess_skill():
    skill = (ROOT / "skills" / "assess-delivery" / "SKILL.md").read_text()
    text = " ".join(skill.split())
    assert re.search(r"^---\nname: assess-delivery\n", skill)
    assert "scripts/assess-run.py" in text and (ROOT / "scripts" / "assess-run.py").exists()
    assert "--fable-rates" in text and "relearns the Fable rates only" in text and "--observed" not in text
    assert "${XDG_CONFIG_HOME:-~/.config}/phased-delivery/assessments/<repo>/<plan>-<YYYY-MM-DD>.md" in text
    readings = ("Effectiveness", "Efficiency", "Time", "Failures", "Agent concerns", "Revisions", "Improvements")
    assert all(f"### {h}" in text for h in readings)
    assert "never commits the assessment" in text
    implement = " ".join((ROOT / "skills" / "implement-in-phases" / "SKILL.md").read_text().split())
    after_last = implement[implement.index("After the last phase is committed"):]
    assert "assess-delivery" in after_last


class TermsMissing(AssertionError):
    """A guide's body lacks its key terms; its stage has not written it yet."""


def test_report_keywords():
    skills = ROOT / "skills"
    assess, implement, audit = (" ".join((skills / d / "SKILL.md").read_text().split())
                                for d in ("assess-delivery", "implement-in-phases", "audit-practice"))
    sections = re.search(r"Read every section: ([^.]+)\.", assess).group(1).split(", ")
    columns = set(re.findall(r"`([A-Z][A-Za-z /]*)`", assess + implement))
    audit_sections = re.findall(r"`## ([^`]+)`", audit)
    assert "Work by model" in sections and "Clean" in columns
    report = "scripts/run-plan.py <plan dir> --spec <spec> --report >> work-report.md"
    assert "Planning calls" in sections and report in implement
    assert set(sections) <= set(assess_render.SECTIONS)
    assert columns <= set(stats_render.COLUMNS)
    assert set(audit_sections) <= set(audit_render.SECTIONS)
    assert audit_cli.parse_args(["--repo", ".", "--no-lint"]).no_lint
    missing = [t for t in ("linters", "--no-lint") if t not in audit]
    if audit_sections != ["Not measured", "Helper candidates"] or missing:
        raise TermsMissing(audit_sections, missing)


def test_out_of_reach_is_routed():
    guides = ROOT / "skills" / "implement-in-phases"
    rule = ("whose change renames a contract or makes a change the brief rules out gets action `plan-gap` "
            "instead, with that reason in its `evidence`: no fix inside the stage can resolve it. One whose "
            "change only needs files outside its stage's files keeps `fix` or `remove`, with those paths in "
            "`fix_paths`: the driver moves it to the stage that owns them all, or sends it to the reviser.")
    texts = {n: " ".join((guides / n).read_text().split())
             for n in ("code-reviewer.md", "reuse-reviewer.md", "phase-reviewer.md")}
    assert [n for n, t in texts.items() if rule not in t] == []


def test_revisions_name_callers():
    skill = (ROOT / "skills" / "implement-in-phases" / "SKILL.md").read_text()
    row = next(line for line in skill.splitlines() if line.startswith("| `plan-gap` |"))
    assert "search every caller of that behaviour and name each in the revised brief" in row


def test_measure_rules_in_guides():
    """The builder's limits table holds the measure's limits, and the builder and the structure reviewer name every
    rule the measure applies to new code, so a gate finding is never news to either."""
    from pd import measure
    skills = ROOT / "skills" / "implement-in-phases"
    builder = " ".join((skills / "stage-builder.md").read_text().split())
    reviewer = " ".join((skills / "code-reviewer.md").read_text().split())
    rows = dict(re.findall(r"\| ([A-Z][^|]+?) \| (\d+) \|", builder))
    assert sorted(int(v) for v in rows.values()) == sorted(measure.LIMITS.values())
    rules = measure.DENSE_RULES + measure.SPLIT_RULES
    assert [(r, g) for r in rules for g, text in (("builder", builder), ("reviewer", reviewer))
            if f"`{r}`" not in text] == []
    assert f"at most {measure.SPLIT_PARAMS - 1} parameters" in builder
    assert f"at most {measure.SPLIT_PARAMS - 1} parameters" in reviewer


DELETED = ["load.py", "measure.py", "duplicates.py", "forbidden.py", "go_counts.py", "python_items.py",
           "pack_sections.py", "plan_render.py", "practice_settings.py", "claude-build.sh", "claude-stream.py",
           "fetch-model-report.py", "fetch-frontiercode.py", "routing-table.py", "fable_week.py",
           "routing-table.json"]
CODEX_SCRIPTS = ("codex-build.sh", "codex-usage.py")


def script_problems(page):
    """The scripts and deleted names the page names, and its Codex-script paragraphs without a deprecation."""
    text = page.read_text()
    missing = [n for n in re.findall(r"scripts/([\w.-]+\.(?:py|sh|json))", text) if not (ROOT / "scripts" / n).exists()]
    gone = [n for n in DELETED if re.search(r"(?<![\w.-])" + re.escape(n) + r"(?![\w-])", text)]
    unmarked = [para.split("\n")[0] for para in re.split(r"\n\s*\n", text)
                if any(c in para for c in CODEX_SCRIPTS) and "deprecated" not in para and "codex.md" not in para]
    return missing, gone, unmarked


def test_named_scripts_exist():
    codex_page = ROOT / "skills" / "plan-in-phases" / "codex.md"  # its own opening paragraph marks it deprecated
    found = {str(p.relative_to(ROOT)): script_problems(p) for p in (ROOT / "skills").rglob("*.md") if p != codex_page}
    assert {n: f for n, f in found.items() if any(f)} == {}


def test_readme_names_existing_scripts():
    assert not any(script_problems(ROOT.parents[1] / "README.md"))


def unwritten(*terms):
    return pytest.param(*terms, marks=pytest.mark.xfail(raises=TermsMissing, strict=True))


def test_guides_describe_linters():
    skills = ROOT / "skills"
    wanted = {"plan-in-phases/SKILL.md": ["`linters`", "`files`", "`command`", "`level`"],
              "implement-in-phases/code-reviewer.md": ["| `lint` |"]}
    texts = {name: " ".join((skills / name).read_text().split()) for name in wanted}
    missing = [(name, t) for name, terms in wanted.items() for t in terms if t not in texts[name]]
    if missing:
        raise TermsMissing(missing)


def test_guides_describe_session_steps():
    """O8: both SKILL.md files name the items step, the same-tier retry and the fix fork."""
    terms = ["draft step", "items step", "same tier", "build's model and effort", "forks the build"]
    texts = {name: " ".join((ROOT / "skills" / name / "SKILL.md").read_text().lower().split())
             for name in ("plan-in-phases", "implement-in-phases")}
    missing = [(name, t) for name, text in texts.items() for t in terms if t not in text]
    if missing:
        raise TermsMissing(missing)


# each planning layer has its own depth of research: signatures, units, then lines
RESEARCH = "Research for this layer"
PLAN_INPUTS = ["Layer", "Plan folder", "Spec", "Design", "Conventions", "Size", "Problems", "Findings"]
OUTLINE_INPUTS = ["Layer", "Phase", "Plan folder", "Spec", "Design", "Conventions", "Size", "Problems", "Findings"]
PLANNING_TERMS = [
    ("layer-plan", ["Your layer", "Inputs", RESEARCH, "What to settle", "Known failures", "Output"], PLAN_INPUTS,
     ["jumping to code", "interfaces first", "pattern", "stops at the signature"]),
    ("layer-outline", ["Your layer", "Inputs", RESEARCH, "What to settle", "Known failures", "Output"], OUTLINE_INPUTS,
     ["jumping to code", "splitting one behaviour", "padding uses", "to the unit"]),
    ("layer-brief", ["Your layer", "Inputs", RESEARCH, "What to settle", "Known failures", "Output"],
     ["Layer", "Phase", "Stage", "Plan folder", "Stage file", "Conventions", "Items", "Plan-check problems"],
     ["ignoring the needs lines", "padding uses", "item_answers", "to the line"]),
    ("architecture-reviewer", ["Scope", "Inputs", "Finding types", "Output"],
     ["Layer", "Plan folder", "Spec", "Design", "Conventions", "Self-hosted", "Problems"],
     ["whole module in one stage", "pattern", "Self-hosted format changes"]),
    ("outline-reviewer", ["Scope", "Inputs", "Finding types", "Output"],
     ["Layer", "Phase", "Plan folder", "Spec", "Design", "Conventions", "Problems"], ["padding uses", "split candidate"]),
]


@pytest.mark.parametrize("name, sections, inputs, terms", PLANNING_TERMS)
def test_planning_guides_terms(name, sections, inputs, terms):
    path = ROOT / "skills" / "plan-in-phases" / f"{name}.md"
    text = path.read_text()
    assert [h for h in re.findall(r"^## (.+)$", text, re.MULTILINE)] == sections
    listed = re.findall(r"^- ([\w-]+(?: [\w-]+)?):", text.split("## Inputs")[1].split("\n## ")[0], re.MULTILINE)
    assert listed == inputs
    missing = [t for t in terms if t not in " ".join(text.split())]
    if missing:
        raise TermsMissing(missing)


def test_guides_describe_items():
    def read(name):
        return " ".join((ROOT / "skills" / "plan-in-phases" / name).read_text().split())
    brief, outline, selection, reviewer = (read(n) for n in
                                           ("layer-brief.md", "layer-outline.md", "model-selection.md", "outline-reviewer.md"))
    assert brief.index("- Stage file:") < brief.index("- Items:") < brief.index("- Plan-check problems:")
    assert "`item_answers`. The driver copies" in brief
    for verdict in ("covered_by_check", "`kept`", "in_checks", "pattern found", "fact dropped", "`keep`"):
        assert verdict in brief
    assert "affected" not in brief and "plan-gap" not in brief
    assert "Never answer `split`" in brief and "once, by its `id`" in brief and "unknown `id`" in brief
    assert "`answers`" not in brief
    for name, text in (("outline", outline), ("selection", selection), ("brief", brief)):
        assert "fact-unanswered" not in text and "`kept` entry" not in text, name
    assert "`answers`" in outline and "`split`" in outline and "`answers`" in selection
    assert "Kept facts" not in reviewer and "kept-wrong" not in reviewer and "no fact is left out" in reviewer


def test_guides_name_fix_test_paths():
    def read(name):
        return " ".join((ROOT / "skills" / "implement-in-phases" / name).read_text().split())
    builder, reviewer, guide = (read(n) for n in ("stage-builder.md", "phase-reviewer.md", "build-guide.md"))
    assert "test files outside the stage's files that your findings name in `file` or `fix_paths`" in builder
    assert "in an existing test file" not in builder
    assert "a finding whose fix repairs an existing test names that test file there" in reviewer
    assert "one `--fix-test PATH` per test path its findings name" in guide
    assert "reopened stage's rebuild are recorded with no test paths" in guide
    assert all("--fix-tests" not in text for text in (builder, reviewer, guide))

def test_skills_name_the_planning_halts():
    plan = " ".join((ROOT / "skills" / "plan-in-phases" / "SKILL.md").read_text().split())
    build = " ".join((ROOT / "skills" / "implement-in-phases" / "SKILL.md").read_text().split())
    assert [t for t in ("run-plan.py", "questions.json", "`questions`", "`plan-failed`", "`outline-failed`", "plan_pair",
                        "outline_pair", "--size", "--allow-fable", "--report") if t not in plan] == []
    guide = " ".join((ROOT / "skills" / "implement-in-phases" / "build-guide.md").read_text().split())
    assert [t for t in ("`brief-failed`", "`brief-questions`", "written at prepare") if t not in build] == []
    assert [t for t in ("`brief-failed`", "`brief-questions`", "outline stages") if t not in guide] == []


def test_planning_guides_state_shape_limits():
    from pd.rules.plan_checks import SHAPE_MAX
    for name in ("layer-plan.md", "layer-outline.md"):
        text = " ".join((ROOT / "skills" / "plan-in-phases" / name).read_text().split())
        m = re.search(r"A `shape` is at most (.+?); plan-check counts them", text)
        assert m, name
        parts = re.split(r"(\d+)(?: characters)? for an? ", m.group(1))[1:]
        stated = {k: int(n) for n, kinds in zip(parts[::2], parts[1::2])
                  for k in re.split(r", | or ", re.sub(r",? and $|, $", "", kinds))}
        assert stated == SHAPE_MAX, name


def test_outline_guide_says_shows_is_copied():
    # plan-check finds a shows text only as one run of the cited lines' words
    text = " ".join((ROOT / "skills" / "plan-in-phases" / "layer-outline.md").read_text().split())
    assert "a `shows` is one run of words copied exactly from the cited lines" in text

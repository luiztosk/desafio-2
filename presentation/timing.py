#!/usr/bin/env python3
"""Spoken-time estimator for the pt-BR presentation script.

Method
------
The script is parsed by ``## `` section headings. The ``#`` title block
before the first ``##`` heading and every heading line itself are excluded.
For each section, spoken words are counted over the section body (the lines
after the heading) as whitespace ``\\S+`` tokens, after stripping markdown
emphasis markers (``**``), backticks, and a leading ``- `` bullet marker
per line. Bracketed cue lines count (conservative: cues cost pause time).

Estimated seconds per section = ``round(words * 60 / wpm)``.

Budgets are mapped by section head-token: the title text before any ``(``,
lowercased and stripped. Timed headings carry a leading time-range prefix
(e.g. ``0:20-1:20 · Problema (1 min)``); that prefix is dropped first, so
the head-token is the name segment. A remaining ``·`` truncates the head
for non-timed headings. Mapping: contains "problema" -> 60s, "solucao"
(accented "solução") -> 120s, "resultado" -> 180s, "perguntas" -> 60s,
"titulo" (accented "título") -> 20s. The head-before-paren rule matters:
"Mutação (reserva - perguntas de confiança)" style reserves get no budget
because the parenthetical is discarded. All other sections (reserves and
"Nunca dizer") have no per-section budget and print as off-clock ("—").

The main clock is Titulo + Problema + Solucao + Resultado versus 360s.
The Perguntas section is reported separately against its 60s budget, as is
a grand total over all sections (informational only).

Exit code is 1 when the main-clock total exceeds 360s or any budgeted
section exceeds its budget; ``--no-fail`` always exits 0. Stdlib only,
deterministic, no network.
"""

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

WORD_RE = re.compile(r"\S+")
MAIN_CLOCK_BUDGET_SECONDS = 360
SECTION_BUDGETS = (
    ("problema", 60),
    ("solução", 120),
    ("resultado", 180),
    ("perguntas", 60),
    ("título", 20),
)
MAIN_CLOCK_HEADS = ("título", "problema", "solução", "resultado")


@dataclass(frozen=True)
class Section:
    title: str
    body: str


@dataclass(frozen=True)
class SectionTiming:
    title: str
    words: int
    est_seconds: int
    budget_seconds: int | None
    is_main_clock: bool
    is_perguntas: bool

    @property
    def over_budget(self) -> bool:
        return self.budget_seconds is not None and self.est_seconds > self.budget_seconds


@dataclass(frozen=True)
class CheckResult:
    main_total_seconds: int
    perguntas_seconds: int
    grand_total_seconds: int
    exit_code: int
    timings: list = field(default_factory=list)


def count_words(body: str) -> int:
    """Count spoken ``\\S+`` tokens in a section body."""
    total = 0
    for raw_line in body.splitlines():
        line = raw_line.lstrip()
        if line.startswith("- "):
            line = line[2:]
        line = line.replace("**", "").replace("`", "")
        total += len(WORD_RE.findall(line))
    return total


def parse_sections(text: str) -> list[Section]:
    """Split script text into sections by ``## `` headings."""
    sections: list[Section] = []
    title: str | None = None
    body_lines: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if title is not None:
                sections.append(Section(title=title, body="\n".join(body_lines)))
            title = line[3:].strip()
            body_lines = []
        elif title is not None:
            body_lines.append(line)
    if title is not None:
        sections.append(Section(title=title, body="\n".join(body_lines)))
    return sections


def head_token(title: str) -> str:
    """Return the budget-matching head for a section title."""
    head = title.split("(", 1)[0].strip().lower()
    if "·" in head:
        before, _, after = head.partition("·")
        if any(ch.isdigit() for ch in before):
            head = after.strip()
        else:
            head = before.strip()
    return head


def budget_for_head(head: str) -> int | None:
    for needle, seconds in SECTION_BUDGETS:
        if needle in head:
            return seconds
    return None


def estimate(sections: list[Section], wpm: int) -> list[SectionTiming]:
    timings: list[SectionTiming] = []
    for section in sections:
        head = head_token(section.title)
        words = count_words(section.body)
        timings.append(
            SectionTiming(
                title=section.title,
                words=words,
                est_seconds=round(words * 60 / wpm),
                budget_seconds=budget_for_head(head),
                is_main_clock=any(name in head for name in MAIN_CLOCK_HEADS),
                is_perguntas="perguntas" in head,
            )
        )
    return timings


def check(timings: list[SectionTiming], no_fail: bool = False) -> CheckResult:
    """Reduce timings to totals and the process exit code."""
    main_total = sum(t.est_seconds for t in timings if t.is_main_clock)
    perguntas = sum(t.est_seconds for t in timings if t.is_perguntas)
    grand = sum(t.est_seconds for t in timings)
    any_over = any(t.over_budget for t in timings)
    breached = any_over or main_total > MAIN_CLOCK_BUDGET_SECONDS
    exit_code = 0 if no_fail or not breached else 1
    return CheckResult(
        main_total_seconds=main_total,
        perguntas_seconds=perguntas,
        grand_total_seconds=grand,
        exit_code=exit_code,
        timings=timings,
    )


def format_mmss(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


def format_report(result: CheckResult, wpm: int) -> str:
    lines = [
        f"Timed-script estimate @ {wpm} wpm",
        f"{'Section':<52} {'Words':>6} {'Est.':>10} {'Budget':>8}  Status",
        "-" * 88,
    ]
    for timing in result.timings:
        budget = f"{timing.budget_seconds}s" if timing.budget_seconds is not None else "—"
        status = "OVER" if timing.over_budget else "OK"
        est = f"{timing.est_seconds}s ({format_mmss(timing.est_seconds)})"
        lines.append(
            f"{timing.title:<52} {timing.words:>6} {est:>10} {budget:>8}  {status}"
        )
    lines.append("-" * 88)
    lines.append(
        f"Main clock TOTAL (Titulo+Problema+Solucao+Resultado): "
        f"{result.main_total_seconds}s ({format_mmss(result.main_total_seconds)}) "
        f"vs {MAIN_CLOCK_BUDGET_SECONDS}s budget"
    )
    lines.append(
        f"Perguntas: {result.perguntas_seconds}s "
        f"({format_mmss(result.perguntas_seconds)}) vs 60s budget"
    )
    lines.append(
        f"Grand total (all sections, informational): "
        f"{result.grand_total_seconds}s ({format_mmss(result.grand_total_seconds)})"
    )
    if result.main_total_seconds > MAIN_CLOCK_BUDGET_SECONDS:
        lines.append("WARNING: main-clock total over 360s budget")
    for timing in result.timings:
        if timing.over_budget:
            lines.append(
                f"WARNING: '{timing.title}' over budget "
                f"({timing.est_seconds}s > {timing.budget_seconds}s)"
            )
    return "\n".join(lines)


def run_selftest() -> None:
    """Embedded asserts: known counts, budget mapping, exit-code logic."""
    import contextlib
    import io
    import tempfile

    def words(count: int) -> str:
        return " ".join(["word"] * count)

    def timed_text(t_titulo: int, t_problema: int, t_solucao: int, t_resultado: int) -> str:
        return (
            f"## 0:00–0:20 · Título\n- {words(t_titulo)}\n"
            f"## 0:20–1:20 · Problema (1 min)\n- {words(t_problema)}\n"
            f"## 1:20–3:20 · Solução (2 min)\n- {words(t_solucao)}\n"
            f"## 3:20–6:20 · Resultado (3 min)\n- {words(t_resultado)}\n"
        )

    body_problem = words(61)
    body_questions = " ".join(["pergunta"] * 10)
    fixture = (
        "# Fixture title ignored words here\n"
        "## Problema (1 min)\n"
        f"- **{body_problem}**\n"
        "## Mutação (reserva · perguntas de confiança)\n"
        "- reserva sem orçamento aqui\n"
        "## Perguntas prováveis (1 min + sobra)\n"
        f"- {body_questions}\n"
    )
    sections = parse_sections(fixture)
    assert len(sections) == 3, sections
    assert count_words(sections[0].body) == 61
    assert count_words(sections[1].body) == 4
    assert count_words(sections[2].body) == 10
    timings = estimate(sections, wpm=60)
    assert timings[0].budget_seconds == 60
    assert timings[0].est_seconds == 61
    assert timings[0].is_main_clock
    assert timings[1].budget_seconds is None
    assert not timings[1].is_main_clock
    assert timings[2].budget_seconds == 60
    assert timings[2].is_perguntas
    result = check(timings)
    assert result.main_total_seconds == 61
    assert result.perguntas_seconds == 10
    assert result.grand_total_seconds == 75
    assert result.exit_code == 1, result
    result_no_fail = check(timings, no_fail=True)
    assert result_no_fail.exit_code == 0, result_no_fail
    ok_timings = estimate(parse_sections("## Título\n- um dois três\n"), wpm=60)
    assert check(ok_timings).exit_code == 0

    # Standalone emphasis/backtick markers count as zero words.
    assert count_words("- **\n- `\n- code word") == 2

    # Timed headings at exact budgets: pins 20/60/120/180, est == budget is
    # not over budget, and every timed head is on the main clock.
    exact = estimate(parse_sections(timed_text(20, 60, 120, 180)), wpm=60)
    assert tuple(t.budget_seconds for t in exact) == (20, 60, 120, 180)
    assert tuple(t.est_seconds for t in exact) == (20, 60, 120, 180)
    assert not any(t.over_budget for t in exact)
    assert all(t.is_main_clock for t in exact)
    assert check(exact).main_total_seconds == 380
    assert check(exact).perguntas_seconds == 0
    assert check(exact).grand_total_seconds == 380

    # Main-clock-only breach at 361s with no section over budget, and the
    # exact-360 boundary variant that must still pass.
    over360 = estimate(parse_sections(timed_text(20, 60, 120, 161)), wpm=60)
    assert not any(t.over_budget for t in over360)
    over360_result = check(over360)
    assert over360_result.main_total_seconds == 361
    assert over360_result.exit_code == 1, over360_result
    at360 = estimate(parse_sections(timed_text(20, 60, 120, 160)), wpm=60)
    assert check(at360).main_total_seconds == 360
    assert check(at360).exit_code == 0

    # Slash reserve: parenthetical must be discarded before head matching.
    economia = estimate(
        parse_sections("## Economia (reserva / perguntas)\n- um dois três quatro\n"),
        wpm=60,
    )
    assert economia[0].budget_seconds is None
    assert not economia[0].is_perguntas
    assert not economia[0].is_main_clock

    # Arithmetic at the real default rate (not the wpm=60 identity):
    # round(139 * 60 / 140) == 60; truncation or swapped formula differ.
    arith = estimate(parse_sections(f"## Problema (1 min)\n- {words(139)}\n"), wpm=140)
    assert arith[0].est_seconds == 60

    # CLI wiring through main(): breach, --no-fail pass-through, and the
    # default wpm=140 (100 words fits 60s at 140 wpm but not at 60 wpm).
    with tempfile.TemporaryDirectory() as tmp:
        breach_path = Path(tmp) / "breach.md"
        breach_path.write_text(
            f"## 0:20–1:20 · Problema (1 min)\n- {words(61)}\n", encoding="utf-8"
        )
        ok_path = Path(tmp) / "ok.md"
        ok_path.write_text(
            f"## 0:20–1:20 · Problema (1 min)\n- {words(100)}\n", encoding="utf-8"
        )
        at360_path = Path(tmp) / "at360.md"
        at360_path.write_text(timed_text(20, 60, 120, 160), encoding="utf-8")
        over360_path = Path(tmp) / "over360.md"
        over360_path.write_text(timed_text(20, 60, 120, 161), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert main(["--script", str(breach_path), "--wpm", "60"]) == 1
            assert "(61s > 60s)" in out.getvalue()
            out.truncate(0)
            out.seek(0)
            assert main(["--script", str(breach_path), "--wpm", "60", "--no-fail"]) == 0
            out.truncate(0)
            out.seek(0)
            assert main(["--script", str(ok_path)]) == 0
            assert "WARNING" not in out.getvalue()
            out.truncate(0)
            out.seek(0)
            assert main(["--script", str(at360_path), "--wpm", "60"]) == 0
            assert "WARNING" not in out.getvalue()
            out.truncate(0)
            out.seek(0)
            assert main(["--script", str(over360_path), "--wpm", "60"]) == 1
            assert "main-clock total over 360s budget" in out.getvalue()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Estimate spoken time for script.md sections.")
    default_script = Path(__file__).resolve().parent / "script.md"
    parser.add_argument("--script", type=Path, default=default_script, help="path to script.md")
    parser.add_argument("--wpm", type=int, default=140, help="speaking rate words per minute (default 140)")
    parser.add_argument("--no-fail", action="store_true", help="always exit 0 (warnings still printed)")
    parser.add_argument("--selftest", action="store_true", help="run embedded self-test and exit")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.wpm <= 0:
        parser.error("--wpm must be positive")
    if args.selftest:
        try:
            run_selftest()
        except AssertionError as exc:
            print(f"selftest FAILED: {exc}")
            return 1
        print("selftest OK")
        return 0
    text = args.script.read_text(encoding="utf-8")
    timings = estimate(parse_sections(text), wpm=args.wpm)
    result = check(timings, no_fail=args.no_fail)
    print(format_report(result, wpm=args.wpm))
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())

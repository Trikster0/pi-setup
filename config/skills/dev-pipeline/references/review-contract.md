# Review output contract — reference for dev-pipeline SKILL.md Stage 4 (Independent review) and Stage 5 (Final verification)

```json
{
  "reviewer": "review-arch | review-tests | review-sec",
  "base_commit": "40-hex commit the diff was reviewed against",
  "diff_sha256": "sha256 of the reviewed diff",
  "summary_for_user": "3-6 lines in the user's language: what is wrong, what it costs, what we propose",
  "findings": [
    {
      "severity": "critical | major | minor | nit",
      "file": "src/module.py:42",
      "issue": "the defect in one line",
      "what_happens": "plain language, no internal names: what breaks and who notices",
      "impact": "when it bites, how bad, whether it is reversible; or \"none: readability only\"",
      "evidence": [
        { "file": "src/module.py:42", "quote": "row.split(',')" },
        { "cmd": "pytest tests/test_csv.py -q", "output": "1 failed in 0.31s" },
        { "source": "https://docs.python.org/3/library/csv.html", "quote": "..." }
      ],
      "suggestion": "what to change, not a patch"
    }
  ],
  "unverified": [
    { "claim": "suspected issue that could not be evidenced", "what_would_prove_it": "the command or file check that would settle it" }
  ],
  "verdict": "approve | request_changes"
}
```

`reviewer`, `base_commit`, `diff_sha256`, and `summary_for_user` are top-level report fields,
not per-finding. `base_commit` and `diff_sha256` are the exact identity of the reviewed diff,
so the lead can tell whether a review is still current.

## Explaining a finding to a human

The user is not the author of this code. Every finding must be understandable to someone
who has never opened the file, and must say what it costs if left alone:

- `what_happens` — observable behavior, not mechanism. Write "импорт теряет строки с
  кавычками", not "рядок не проходит через csv-парсер". No internal function names, no
  protocol jargon unless the user used that term first.
- `impact` — the consequence: which scenario or data triggers it, how bad it is, whether it
  is reversible, and whether it is silent. "Ошибки не видно, пока не сверишь суммы" is the
  half of an impact that matters. `"none: readability only"` is a valid answer; an empty
  field is not.
- `summary_for_user` — the whole review in 3-6 plain sentences in the user's language,
  written before the JSON findings: what is wrong, what it costs, what we propose. It is a
  translation of the findings, never a substitute for their evidence.

## Evidence

A finding without evidence is a hypothesis, not a defect.

- `evidence` is required for `critical` and `major`. Each entry is one of: `file` + `quote`
  (the actual 2-5 lines, so the lead can confirm the quote exists), `cmd` + `output` (a
  command actually run, with its real output), or `source` + `quote` (an authoritative
  document, advisory, or specification).
- A `critical`/`major` finding with an empty `evidence` array must be moved to `unverified`
  with `what_would_prove_it`. Downgrading severity does not make an unevidenced claim a
  finding.
- Reviewers are read-only and have no shell, so their own `cmd` evidence is limited to
  commands whose output the lead supplied with the review inputs. Code quotes, spec quotes,
  and supplied gate output are all valid evidence. Stating "I ran the tests" is not.
- Never invent a quote, an output, a line number, or a source. A fabricated evidence entry is
  itself a `critical` finding about the report.

Rules:

- Empty diff, or no available base commit — **the review does not start**. The report states
  why (`"verdict": "request_changes"` with a `major` finding naming the blocker).
- A formal specification is optional. When agreed goals, stable behavior, or safety
  boundaries needed for review are missing or ambiguous, report what is missing rather than
  inventing requirements from the code. Inventing requirements is itself a `major` finding.
- Historical or legacy reports without these fields remain readable; the ledger checker
  treats them as unbound rather than invalid. The lead treats a missing `what_happens`,
  `impact`, or `evidence` on a blocking finding as an incomplete report, not a pass.

Severity:
- `critical` — data loss/corruption, a vulnerability, broken core functionality, or
  irreversible damage.
- `major` — a bug, spec violation, architectural flaw, unverified material requirement or
  risk, or an unhandled material edge case. A missing test alone is not a finding when existing
  checks adequately cover the risk.
- `minor` — an improvement that does not change required behavior.
- `nit` — style or cosmetic issue.

Reviewers must identify a concrete location and causal impact. Do not invent findings that are
unsupported by the diff or code.

## Scenario review

Review alternative paths and requirements before coding. Review QA assertions and frozen inputs independently of implementation. At acceptance compare the trace, drift report and affected contracts. Include reproducible findings in the existing findings array with an additional unique bug and regression object, for example

```json
{"bug":"BUG-012","issue":"Повтор платежа","regression":{"source":"SC-001","given":"платёж зачислен","when":"приходит дубликат","then":"баланс не меняется"}}
```

Preserve the other required finding fields. From a single matching report under .pi/reviews, use `regression SC-002 --bug BUG-012` with an unused ID to render a candidate. Check the inherited tags and expected result, link the approved example to its UC and follow ../workflows/regression-verification.md.

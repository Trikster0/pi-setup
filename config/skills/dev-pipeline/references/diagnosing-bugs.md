# Diagnosing bugs — reference for dev-pipeline SKILL.md Stage 1 and Stage 4

For flaky failures, race conditions, performance problems, and errors that resist
localization. Obvious bugs stay in Standard Mode; this procedure is for the ones where a
plausible story is cheap and being wrong is expensive.

## Hard rule

**No theorizing before a reproducible signal exists.** A hypothesis without a failing
observation is a guess, and guesses get implemented as "fixes" that hide the symptom. Build
the reproduction first; the reproduction is the deliverable of the first phase.

## Procedure

1. **Restate the bug report** in observable terms: input/environment/trigger → actual vs
   expected. Note what is unknown; do not fill gaps with assumptions.
2. **Build a reproduction.** Smallest runnable case that fails on the current code. Record the
   exact command, environment, seeds, timing, and data volume. A reproduction that fails 1 in
   10 runs is a reproduction — record the rate.
3. **Minimize it.** Delete inputs, config, layers, and steps while the failure persists. The
   minimal case usually names the culprit.
4. **Generate 3–5 hypotheses** that could each explain the reproduction. Rank them by
   evidence, write down how each could be falsified.
5. **Instrument, don't guess.** Add temporary logging, a debugger session, timing marks, or a
   targeted assertion to discriminate between hypotheses. State the observation that would
   confirm or kill each one.
6. **Name the root cause**: the actual mechanism, at a specific file and line, explaining why
   the reproduction fails and why the other hypotheses do not.
7. **Regression test first (RED).** Add a test that encodes the reproduction and fails for the
   reported reason. Follow the approved test ownership (`references/testing.md`); independent QA
   owns assertions in its assigned risk scope. The test must fail on the unfixed code.
8. **Minimal fix (GREEN).** Fix the mechanism, not the symptom. No unrelated cleanup in the
   same change.
9. **Verify the original reproduction** end to end — the real scenario from the report, not
   only the minimized test — then rerun the affected suite and machine gates.

## Flaky and concurrency cases

- Reproduce with repeated runs and record the rate; a single green run proves nothing.
- Suspect ordering, shared mutable state, unawaited work, unbounded retries, timing
  assumptions, and clock/UTC handling.
- Prefer a deterministic test (injected clock, controlled scheduling, deterministic seed) over
  a longer sleep loop. `ponytail:` a sleep-based test is acceptable only when no seam exists;
  name the ceiling and the upgrade path in a comment.

## Cleanup and hygiene

- Remove every temporary instrumentation change, debug print, feature flag, and scratch script
  before the use case is accepted. Leftover instrumentation is a finding, not a convenience.
- Mask secrets, tokens, personal data, and full request bodies in logs, traces, sample
  payloads, and test fixtures. A reproduction that leaks credentials is worse than the bug.
- Keep the reproduction command in the use case report so the lead can rerun it.

## Reporting

State: the reproduction command and observed rate, the hypotheses considered, the observation
that discriminated them, the root cause with file/line, the RED evidence, the fix, and the
verification of the original scenario. If the root cause remains unproven, say so — an
unexplained workaround is a `major` finding, not a fix.

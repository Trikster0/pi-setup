# Experiments and spikes

Use an experiment when a meaningful uncertainty needs observation or measurement; a lookup
in current, version-specific documentation is preferable when it answers the question. A
short spike may answer one blocking technical question; Exploration may consist of many
iterative experiments. Neither requires a fixed upfront algorithm or full specification.

Before implementation, agree the objective, permitted inputs and outputs, safety boundaries,
success criteria, and budget. Ask the user about material choices; do not guess permissions,
filtering, acceptable quality, or destructive behavior. Protect original datasets, secrets,
privacy, and irreversible operations regardless of uncertainty or risk mode.

1. State the hypothesis or question and the decision the result will inform. Research only
   the relevant unknowns; compare a second approach only if the choice is genuinely uncertain.
2. Choose small representative data and an independent oracle or invariant where possible.
   Justify and obtain an execution budget for expensive data, benchmarks, or full-scale runs.
3. Run the smallest experiment, iterate, and record actual commands and outcomes. If a result
   is inconclusive, say so rather than fabricating a recommendation.
4. Preserve what is needed to reproduce useful results: hypothesis, code revision, environment
   and dependency versions, parameters, seeds, dataset identity/version, commands, results,
   limitations, and conclusion as applicable. Do not embed secrets or sensitive data in logs.
5. Keep or discard artifacts according to their value and project policy. Valuable experiments
   may be versioned and developed; do not impose `spike/` exclusion or automatic deletion.
   A successful implementation can become production code without rewriting from scratch,
   after checks for its stable behavior, relevant regressions, integration, and risks.

The main agent may do this directly; delegate `prototyper` only when authorized and useful.
Independent review is selected for the risk of the stabilized result, not after every iteration.
Follow `references/testing.md` for experiment-first verification and `references/spec-format.md`
for progressive formalization. Report exact measurements only if actually taken.

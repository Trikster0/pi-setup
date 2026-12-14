# Risk-based testing

Choose the smallest set of checks that protects the material consequences of failure. Test
core algorithms and business behavior, mathematical invariants, data-loss paths and known
regressions; verify the principal path for substantial changes. Test material boundaries by
risk. Trivial getters, DTOs, wrappers and internal arrangements need no separate test when
observable behavior is already covered. Do not write tests for line coverage.

## Strategies

- **Test-first:** for a known stable contract, critical logic, or a reported bug: derive an
  independent expectation, write a small test, verify RED for the intended behavioral reason,
  implement the smallest fix, and verify GREEN. An import or fixture error is not RED evidence.
  Fix discovered bugs with a regression test first.
- **Test-after:** for new functionality with evolving interfaces but a known outcome: make a
  small increment, write a behavior test with an independent oracle, then verify and iterate.
- **Experiment-first:** when the algorithm or research result is not known: implement a bounded
  experiment, run and evaluate it, then test stable behavior and invariants as they emerge.
  Reproducibility and safety checks are not deferred.

Select and record the strategy and test ownership in the plan; stricter project rules apply.
Log the real commands and exits; report RED only if actually observed. Direct execution needs
no artificial QA/worker handoff. For delegated test-first batches, independent QA may read
contracts and existing tests but not the implementation under test before writing the tests and
confirming behavioral RED. Do not prewrite a backlog against speculative interfaces.

## Seams and independent oracles

Use the highest stable public interface that reliably exposes the required input, result,
error, state, or event. A test that breaks on a behavior-preserving refactor is suspect. Mock
primarily at external system boundaries; prefer real components, temporary directories, and
small representative fixtures where practical. Never mock away the behavior being checked.

Derive expectations from an approved contract, a hand calculation, a published/validated
dataset, a worked example, or an independent reference implementation. Never freeze the
implementation's output as its expected value. Do not weaken assertions to achieve GREEN.
A corrected expectation needs contract/oracle evidence and a recorded reason; ambiguous
requirements go to the user and material contract changes require renewed approval.

Independent QA owns assertions for its assigned security, authorization, critical-data, or
destructive-operation scope, or when project policy requires it. The implementer may fix
mechanical test breakage but may not change those assertions without QA's evidenced decision.
An unavailable required independent QA is a blocker, not an excuse to claim independence.
Reviewers are independent of the author and receive factual evidence, not a self-justification.

## Choose methods by risk

Reference comparisons, synthetic data with known answers, invariant/property checks,
regression tests, end-to-end smoke checks, benchmarks, and reproducibility checks are available;
none is universally mandatory. Use small representative datasets for ordinary checks. Agree an
execution budget and justification before expensive experiments. Coverage may help identify
unexamined code but is optional and never gates acceptance; mutation runs only on explicit user
request or project policy (`references/mutation-testing.md`).

For each meaningful test or review, ask: what failure would it catch, what material errors could
still escape, where does the expectation come from, and is the test redundant? Verify that the
selected tests actually ran; an identifier found in a file is not execution evidence.

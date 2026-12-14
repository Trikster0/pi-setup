# Agent model routing — reference for dev-pipeline SKILL.md

### Agent model routing

Direct execution by the main agent is the baseline; no delegate model is needed merely
because a task is Standard or Full. Route only work whose delegation is useful or whose
independence is required. Do not select a cheaper model at the expense of a required check.

Models and thinking levels are configured in Pi settings through:
`subagents.agentOverrides.<agent-name>.model` and `.thinking`.

- Use exact model IDs discovered by the configured Pi provider. With LiteLLM, use the model
  IDs/aliases exposed by the LiteLLM proxy and shown in Pi's `/model` picker.
- Do not invent IDs or assume a public provider model is deployed in this LiteLLM instance.
- A subagent must use its assigned model. Do not silently override it for an individual run.
- If the provider call fails, report that the agent did not run. Retry only with an explicitly
  configured fallback or after informing the user.
- Prefer model-family diversity between implementers and reviewers to reduce correlated
  blind spots. Diversity does not guarantee correctness; reviews must still cite concrete
  code, specifications, tests, and tool output.

Suggested balanced routing (configure only model IDs that are actually exposed by the active
Pi provider, for example the LiteLLM aliases visible in `/model`):
- Main Pi executor: a strong flagship coding/reasoning model.
- `architect`: a strong reasoning/coding model when design work is delegated.
- `worker`: a strong coding model with good cost/performance for implementation.
- `python-developer`, `rust-developer`: the same tier as `worker`; pick a model strong in that
  language (Rust especially benefits from a model with solid borrow-checker and idiom
  knowledge). They are the delegated implementation role in Python and Rust repositories;
  prefer reviewer-family diversity from the actual author, including the main agent.
- `review-arch`: a capable reviewer, preferably from a different family than the actual author.
- `review-tests`: a capable code/test reasoning model, preferably from a different family.
- `review-sec`: a strong security-reasoning model; use a specialist model for high-risk systems.
- `scout`: a fast, low-cost model.
- `prototyper`: a strong coding model with good research/analysis ability (spike code is small
  but the verdict is load-bearing), high thinking.
- `researcher`: a model with strong documentation and long-context analysis.
- Optional `oracle`: a strong independent model, only if this agent exists in the discovered
  agent list.
- `delegate`: a fast, low-cost general model.

This is a role recommendation, not a hard-coded dependency. Keep provider-specific model IDs
in Pi settings, not in this skill. Use high thinking for architecture and reviews; use low or
medium for reconnaissance and routine delegation. Confirm that the provider accepts the
selected thinking level for each model.

Before relying on any built-in or custom role, enumerate available agents with the
`subagent` tool's list action. The built-in agent set can vary by installed pi-subagents
version. Expected common roles include `scout`, `worker`, `reviewer`, `researcher`, and
`delegate`; do not assume optional roles such as `oracle` exist. If a required custom role is
missing, stop and report the missing agent instead of silently substituting a different role.

Use the actual Pi tool name `subagent` to launch a role, for example:
`subagent({ agent: "architect", task: "..." })`. For parallel independent reviews, use the installed subagent tool's supported parallel
workflow. Do not invent a separate router or change model settings automatically. Do not invent Harness tool names or call `subagent_fork`.


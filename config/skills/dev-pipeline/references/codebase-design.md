# Codebase design — reference for dev-pipeline SKILL.md Stage 2

Vocabulary for the two halves of design work: understanding the domain, and shaping the code.
Use the words precisely; they are what makes a design reviewable.

## Domain modeling

| Term | Meaning |
|---|---|
| Domain term | A word the business uses with a specific, settled meaning (`invoice`, `hold`, `payout batch`) |
| Ambiguous concept | One word used for two different things, or two words for one thing — resolve before design |
| State / transition | A lifecycle a domain object has, plus the allowed moves between states |
| Business invariant | A rule that must hold at all times or at all boundaries (`sum of lines == total`) |
| Constraint | An external limit: legal, contractual, concurrency, ordering, retention |
| Exception | A documented, user-visible deviation from the normal path — named, not an `except` block |

Rules:

- Ask the user for the domain vocabulary instead of inventing it from the code. Guessed domain
  terms are an assumption to record, not a fact.
- Name code after domain terms, not after technical layers (`PayoutBatch`, not `DataProcessor`).
- Every business invariant needs a place to live: a check, a constraint, or a test.

## Codebase design

| Term | Meaning |
|---|---|
| Module | A unit that hides a design decision behind an interface |
| Interface | Everything a caller must know: signatures, invariants, ordering, errors, config |
| Depth | How much behavior a module hides per unit of interface — deep is good |
| Seam | A place where behavior can be substituted or tested without editing callers |
| Adapter | A module that translates an external system's interface into the domain's |
| Locality | A change touches one place; related knowledge is not scattered |

Rules:

- Prefer deep modules: a small interface over real behavior. A shallow pass-through that only
  forwards calls adds indirection without hiding anything — delete it.
- Fewer, deeper modules beat many thin ones; each new module must hide a decision.
- A seam exists for testability and substitution, not as speculative extensibility.
- Adapters at external boundaries only. Do not wrap your own modules in adapters.
- Choose the design after the domain model, not before: names and states decide boundaries.

## Artifact rules

| Artifact | Holds | Do not put here |
|---|---|---|
| `GLOSSARY.md` | Domain term definitions only — one entry per term, the business meaning | Architecture notes, tech decisions, code walkthroughs, library choices |
| `docs/adr/` | Substantial, hard-to-reverse decisions with real trade-offs, one file per decision | Routine choices, reversible details, decisions already fixed by the current change |
| Change spec (`spec/changes/<change>/`) | Use cases, behavior contract, and design of **the current change** | Long-lived project-wide vocabulary or history |

Rules:

- `GLOSSARY.md` and `docs/adr/` are project-level and long-lived; the change spec is per-change.
- Create or extend `GLOSSARY.md` only when the change introduces substantial new domain terms
  that future changes will also need. Otherwise record the terms in the change spec.
- Write an ADR only when a decision is expensive to reverse and the alternatives matter
  (storage engine, protocol, public API shape, consistency model). Reversible refactors are
  not ADRs.
- Never create a glossary or an ADR for a small task. Two new words and one obvious choice do
  not deserve a project-level artifact.
- When a decision is recorded, follow it; changing it requires a new decision and user
  approval, not a quiet deviation.

## Project structure

Judge a structure by what happens when a feature is added, not by the elegance of the diagram.
The dividing line: **top level = domain**, layers live *inside* each domain module.

| Term | Meaning |
|---|---|
| Module per domain | Top level is a subdomain (`orders`, `payouts`), not a technical category |
| Layers inside the module | `Presentation` / `Application` / `Domain` / `Infrastructure` per module |
| Self-contained module | Config, migrations, fixtures and the module's own tests live inside it |
| Technical-category folder | `services/`, `helpers/`, `utils/`, `constants/`, `validators/` — a junk bin that scatters one feature over the tree |

Rules:

- Smell: a new feature touches four directories and one use case's code lives in four
  different layers. Smell: two files with the same name under different technical folders.
- Smell: `shared/`, `utils/`, `helpers/` growing. Shared holds only strictly common, highly
  isolated things; when it starts collecting, it has stopped being shared and become a bin.
- Interfaces and ports belong to the domain side, not next to the implementation in
  `Infrastructure` — otherwise the dependency points at details and DIP is broken.
- Layers are a cost. For a small domain that will not grow, drop the layers that only forward
  calls: they are shallow modules and add indirection without hiding anything.
- A layer may hold several subdomains when they share a lifecycle; split when they diverge.
- Adapters (hexagonal) hold integration only. Business logic inside an adapter is a defect, and
  so is a port that exists for no real external boundary and no substitution need.
- Duplicated *code* across domains is acceptable when the domains are genuinely different;
  duplicated *business logic* is not — it is the same rule written twice and will diverge.
- Module names are domain terms. A package called `Service` or `Manager` describes a technique,
  not a responsibility.

## Change boundary

For changes to an existing system, design states the impact explicitly as a table:

| Area | Status | Note |
|---|---|---|
| Retained | unchanged behavior that must keep working | where it is verified |
| Modified | behavior this change alters | old → new |
| Added | new behavior | requirement ID |
| Explicitly unchanged | areas a reader might expect to change but that stay as-is | why |

This is the cheapest defense against silent scope creep and against accidental regressions in
neighboring behavior.

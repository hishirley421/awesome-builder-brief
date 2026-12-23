# [We Are Entering the Software Singularity — Boris Cherny](https://borischerny.com/ai/2026/12/21/software-singularity.html)

When AI agents compress end-to-end software construction below the time it takes teams to decide what to build next, engineering leverage flips from hand-writing code to articulating problem definitions, encoding verification harnesses, and navigating organizational coordination.

## Author & Context

Boris Cherny is the creator and engineering lead of Claude Code at Anthropic, writing from firsthand telemetry inside an engineering organization where Claude now generates nearly 100% of merged production code. Published December 21, 2026, this essay distills a 78-year view of software transaction costs—from 1948 stored-program machine code to high-level compilers and multi-agent prompting—into a sharp operational thesis on why six-month product roadmaps no longer survive contact with modern coding agents.

## Core Takeaways

- **Autonomous task horizons jumped ~40–50x in 21 months**: skilled-human-equivalent task duration handled end-to-end by models rose from ~50 minutes in March 2025 to roughly 30–40 hours (and often longer in practice).
- **Near-total code generation adoption**: AI-written merged code at Anthropic climbed from low single digits at Claude Code's February 2025 launch to `>80%` fifteen months later and nearly 100% today (Cherny has not hand-written a line in over a year); Google's AI share of new code tripled to three-quarters in ~18 months.
- **10–100x product-engineering leverage with fewer defects**: Cherny reports single product engineers now match the prior output of 10–100 engineers while shipped defects fell and reliability improved—specifically noting this reflects product development rather than frontier model research.
- **Infrastructure-as-code compounds twice**: because release pipelines, security checks, and review harnesses are also code, models both author product software and accelerate the delivery machinery beneath it.
- **Failure-driven automation still matters**: a March bug that made Claude forgetful for two weeks bypassed every human check and Opus 4.6 review before Opus 4.7 caught it ten weeks later, turning each production miss into a permanent automated test case.
- **Planning is now slower than building**: Claude Code's roadmap cycle collapsed from 4–6 months → 2–3 months → 1 month → abandoned in favor of setting shared goals and delegating execution to small autonomous sub-teams.

## The Transaction-Cost Lens: Three Eras of Software Friction

Cherny frames programming evolution through an economic metric he calls *friction* (transaction cost): the overhead separating human intent from working machine execution. Plotting program size across language introduction years since 1948 reveals three step-function drops:

1. **Machine code (1948)**: loading virtual instructions into memory replaced physical rewiring and punch-card switches.
2. **High-level languages (COBOL, Prolog, Python, Haskell, Java)**: offloading memory and register mechanics to compilers cut keystrokes and domain specialization by an order of magnitude—expanding demand for software across finance, healthcare, transport, and commerce while still leaving most solvable problems unbuilt due to developer scarcity.
3. **Natural-language prompting & agent hierarchies**: prompting drops transaction friction by another order of magnitude, evolving rapidly from single-turn prompts to agents managing parallel agents—making English (or Japanese, Spanish, etc.) the effective new high-level programming language.

## Inside the 10–100x Velocity Curve and Double Leverage

Rather than treating raw code generation as the sole multiplier, Cherny traces Anthropic's product-engineering acceleration to systematically hunting down every adjacent delivery bottleneck: design reviews, permission prompts, code reviews, merging, security audits, and release tooling. Because modern infrastructure is defined in code, coding agents earn **double leverage**—writing both the user-facing product and faster, cheaper delivery pipelines that ship it.

Crucially, Cherny pairs technical leverage with cultural structure: flat ownership and low bureaucracy let one or two engineers own entire product areas—and across the industry, tiny one- or two-person teams now attempt compilers, programming languages, browsers, and operating systems that previously demanded dozens or hundreds of specialists.

## Failure Modes, Model-Version Gaps, and Persistent Bottlenecks

Cherny pushes back against naive "zero-effort automation" narratives by highlighting three concrete constraints still visible inside Anthropic:

- **Silent regression blind spots**: in March, Cherny shipped a bug that made Claude forgetful for two weeks; it passed every human review and automated gate. Replaying the full diff later showed Opus 4.6 still missed the bug, whereas Opus 4.7 (released ten weeks later) caught it—underscoring that verification quality tracks model capability and every incident must be converted into deterministic regression tests.
- **Coherent system steering**: steering models toward clean, maintainable system architecture and genuinely usable products still requires substantial human judgment and iteration, a friction Cherny candidly admits struggling with today.
- **Human coordination floors**: large multi-month infrastructure migrations and user-facing changes spanning non-engineering teams still move at organizational speed rather than token-generation speed.

## The Software Singularity: Building Outruns Planning

Cherny defines the **software singularity** narrowly—distinct from the general superintelligence timelines of Good, Vinge, Kurzweil, or Hanson—as the operational threshold where *software becomes faster to build than to plan*. Evidence from his own team is stark: their first six-month roadmap took 4–6 months, the next took 2–3 months, the following took 1 month, and long-term roadmapping was eventually retired altogether.

Once implementation ceases to be the scarce resource, the engineer's core work shifts upstream into three tasks: defining the exact product problem, designing the high-level system architecture, and building rigorous assumption-verification processes. Execution hands off to agents while humans decide what is worth building next.

## Critical Trade-offs & Open Questions

- **Verification lag vs. generation speed**: when an entire generation of models (Opus 4.6) misses a subtle stateful bug that only a later model (Opus 4.7) detects, how much automated test/formal-verification coverage must teams maintain so velocity does not quietly accumulate latent architectural debt?
- **Product coherence without long roadmaps**: abandoning multi-quarter roadmaps works well inside small, high-trust teams—what coordination primitives prevent architectural fragmentation when 20+ independent micro-teams ship at 10–100x speed?
- **Double-leverage blast radius**: letting agents continuously modify both application code and its CI/security/release harness raises the stakes of subtle policy regressions unless review and execution harnesses remain strictly isolated.

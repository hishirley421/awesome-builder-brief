# [We Are Entering the Software Singularity — Boris Cherny](https://borischerny.com/ai/2026/12/21/software-singularity.html)

When AI agents build software faster than teams can decide what to build next, engineering shifts from writing code to defining problems, designing architecture, and verifying assumptions.

## Author & Context

Boris Cherny is the creator and engineering lead of Claude Code at Anthropic, where Claude now generates nearly 100% of merged production code. Published December 21, 2026, the essay traces 78 years of programming history through transaction friction—from 1948 stored-program machine code to compilers and natural-language prompting—to explain why multi-quarter software roadmaps are breaking down.

## Core Takeaways

- Programming abstraction history is a sequence of step-function drops in transaction friction from human intent to machine execution: 1948 machine code, high-level language compilers, and now natural-language prompting with agent hierarchies. Software is reaching the point where building outruns planning, pushing Claude Code's team from six-month roadmaps to abandoning long-term roadmaps altogether.
- Nearly 100% of merged code at Anthropic is now written by Claude, and autonomous task horizons measured in skilled-engineer hours rose from ~50 minutes in March 2025 to 30–40 hours today. Product-engineering output per engineer has grown 10–100x with fewer defects because release pipelines, security checks, and review harnesses are also code, giving agents double leverage across both product software and delivery infrastructure.
- Automated coding has not removed verification or coordination limits: a March bug that made Claude forgetful for two weeks slipped past human reviews and Opus 4.6 before Opus 4.7 caught it ten weeks later, while maintaining coherent architecture and running cross-org migrations still depend on human judgment and team coordination.
- Once implementation ceases to be scarce, an engineer's primary work moves upstream into defining the product problem, designing the high-level architecture, and building assumption-verification processes while delegating execution to agents.

## Three Eras of Software Friction

Cherny analyzes programming evolution through transaction cost—the friction between human intent and working machine execution. Plotting program size by language introduction year since 1948 reveals three major drops.

First, stored-program machine code in 1948 replaced physical rewiring and punch-card switches by loading virtual instructions into memory. Second, high-level languages such as COBOL, Prolog, Python, Haskell, and Java offloaded register and memory mechanics to compilers, cutting keystrokes and specialization requirements by an order of magnitude. Software expanded across finance, healthcare, transport, and commerce, yet developer scarcity still left most solvable problems unbuilt. Third, natural-language prompting drops friction by another order of magnitude and is evolving rapidly from single-turn prompts to agents managing parallel agents, making human languages such as English, Japanese, or Spanish the effective top-level programming layer.

## Double Leverage and the 10–100x Velocity Curve

At Claude Code's February 2025 launch, AI wrote low single digits of merged code at Anthropic; fifteen months later the share crossed 80%, and today it approaches 100%, with Cherny himself not having hand-written code in over a year. Over roughly eighteen months, Google's AI share of new code also tripled to three-quarters.

Cherny attributes the 10–100x product-engineering gain—explicitly scoped to product development rather than frontier model research—to systematically clearing adjacent bottlenecks around coding: design reviews, permission prompts, code review, merging, security audits, and release tooling. Because modern infrastructure is defined in code, agents earn double leverage by writing both user-facing features and faster, cheaper delivery pipelines. Flat ownership and minimal bureaucracy reinforce this effect: one- or two-person teams now own entire product areas and across the industry are building compilers, programming languages, browsers, and operating systems that previously required dozens or hundreds of specialists.

## Failure Cases and Remaining Constraints

In March, Cherny merged a bug that made Claude forgetful for two weeks. It passed every human review and automated gate at the time; replaying the full diff later showed Opus 4.6 still missed the bug, whereas Opus 4.7 caught it ten weeks later. That incident anchored a permanent rule inside the team: every production miss is converted into a deterministic automated regression test rather than relying on informal confidence.

Two other limits remain unchanged. Guiding models to produce clean, maintainable architecture and genuinely usable complex products still requires sustained human judgment and iteration, a challenge Cherny notes he deals with daily. Meanwhile, multi-month infrastructure migrations and user-facing changes spanning non-engineering departments still move at human organizational speed rather than token-generation speed.

## The Software Singularity

Cherny defines the software singularity narrowly, distinct from the general superintelligence timelines of Good, Vinge, Kurzweil, or Hanson: it is simply the threshold where building software becomes faster than planning it. His own team's history tracks the transition directly—their first six-month roadmap took 4–6 months, the next took 2–3 months, the following took 1 month, and long-term roadmapping was retired in favor of shared goals delegated to small autonomous sub-teams.

When building ceases to be the bottleneck, engineers focus on three upstream responsibilities: defining the exact product problem, designing the high-level system architecture, and setting up assumption-verification processes. Once those are clear, execution hands off to Claude while humans decide what problem is worth solving next.

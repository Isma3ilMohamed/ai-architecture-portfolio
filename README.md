# AI Architecture Portfolio

Coursework and capstone for the **AI Architecture Design** course (MLOps MENA Academy, Oct–Dec 2026).

## Scenario

**Tawreed** is a B2B wholesale marketplace in Egypt. Small retailers such as groceries,
kiosks and mini-markets use the mobile app to reorder stock from distributors. Distributors and the marketing team work from a web dashboard.

**Nabd** is the marketing automation system inside Tawreed. Each night it scores every retailer
and picks the offer that fits them best. An agent then writes the push notification for that
offer, and it can only use offers the distributor has approved. A few cases can't wait until
the next night, like an abandoned cart, so simple rules handle those within minutes. And when a
retailer has a question about an offer or a policy, Nabd Assist answers it in the app from
Tawreed's own documents.

The scenario is made up for this course.

| Goal | Target |
| --- | --- |
| **G1** Repeat orders | Monthly reordering retailers +15% vs a holdout group |
| **G2** Relevance & trust | Retailer CSAT 60% → 80%; opt-out rate ≤ 1% per campaign |
| **G3** Cost | Marketing cost per incremental order −25% (LLM + push) |
| **G4** Compliance | Zero messages with a price or discount the distributor didn't approve; PDPL-compliant |

## Non-goals for v1

- WhatsApp or SMS. Push only
- A real-time ML model per event (see ADR-0002)
- One LLM draft per retailer. Drafts are per segment and offer; names and prices go into template slots
- Ranking the home page inside the Tawreed app. Nabd decides what to push, not what the app shows

## Assumptions (not verified yet)

- ~20,000 active retailers and ~150 distributors
- Nabd keeps its own Postgres, filled by change data capture from Tawreed's orders database. It never
  queries Tawreed's operational database (see ADR-0004)
- ~30 people use Nabd's dashboard screens at once on a normal day, ~80 at Ramadan and Eid peaks
- ~70% of retailers have push notifications turned on
- Most orders are weekly or biweekly reorders of the same SKUs
- Personal data can be processed in an in-country (or counsel-approved) cloud region

## How to read this repo

| Folder | Contents |
| --- | --- |
| [docs/](docs/) | One document per session. Start with the latest one |
| [diagrams/](diagrams/) | draw.io sources and exported PNGs |
| [adr/](adr/) | One file per architecture decision, numbered across the whole course |
| [capstone/](capstone/) | Final architecture document and slides |
| [contracts/](contracts/) | Tool contracts for Assist and the later agent layer |
| [poc/](poc/) | A small runnable slice of Nabd Assist with its eval cases |
| [tools/](tools/) | Checks that run in CI |

## Sessions

| # | Topic | Deliverable |
| --- | --- | --- |
| 01 | Architecture views, steps & process | [Governance pack](docs/01-governance-pack.md) · [diagram](diagrams/src/01-governance-architecture.drawio) · [ADR 0001–0003](adr/) |
| 02 | AI system building blocks | [Software design document](docs/02-sdd.md) · [diagram](diagrams/src/02-data-deployment.drawio) · [cold start flow](docs/02-cold-start-flow.md) · [ADR 0004](adr/0004-own-analytical-store.md) |
| 03 | Use-case flows: training and inference | [Components viewpoint in the SDD](docs/02-sdd.md#7-components-viewpoint) · [ADR 0005](adr/0005-guardrail-scanning.md) · ADR 0001 amended |
| 04 | RAG chatbot | [Nabd Assist design](docs/04-rag-chatbot.md) · [mini project notes](docs/04-rag-mini-project.md) · [diagram](diagrams/src/04-rag-chatbot.drawio) · [ADR 0006](adr/0006-rag-chatbot.md) |
| 05 | Service deployment & multi-turn context | [Mini project notes](docs/05-deployment-mini-project.md) · [diagram](diagrams/src/05-assist-deployment.drawio) · [ADR 0007](adr/0007-assist-deployment.md) |
| 06 | Orchestration, evaluation and GPU capacity | [Security and evals](docs/06-security-and-evals.md) · [agentic hooks](docs/06-agentic-hooks.md) · [ADR 0008](adr/0008-agentic-hooks.md) · [C1, C2, C3 views and the Day-1 check](docs/06-architecture-views.md) |

**Capstone.** The architecture document, sections A to E in 8 pages, is [capstone/architecture-document.pdf](capstone/architecture-document.pdf) ([source](capstone/architecture-document.md)). It condenses the [SDD](docs/02-sdd.md) and the Session 6 docs above. All capstone deliverables are listed in [capstone/README.md](capstone/README.md).

**Run the PoC.** A runnable slice of Nabd Assist (Lane B and a reduced Lane A of C3) with 9 eval cases: see [poc/README.md](poc/README.md).

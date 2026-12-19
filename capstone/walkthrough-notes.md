# Walkthrough notes

Speaker notes for [walkthrough-slides.pdf](walkthrough-slides.pdf), one section per slide. Every
number comes from the [architecture document](architecture-document.md).

## 1. Title

Hi, I'm Ismail, and this is Nabd. Tawreed is a wholesale marketplace in Egypt, where small shops
reorder stock from distributors on their phone. Nabd is the marketing system inside it. My capstone
takes one part end to end: Nabd Assist, which answers retailers' questions from Tawreed's own
documents and data.

## 2. Problem and goals

Today every retailer gets the same offers, so people stop trusting them. If someone leaves a cart,
they hear nothing, or they get a generic message days later. Marketing writes each push by hand, and
questions go to the support line. So I set four goals: more repeat orders, higher satisfaction, lower
cost per extra order, and zero unapproved prices.

## 3. How decisions are governed

Four principles drive everything. The one I come back to most is P1: the model writes words, never
numbers. The quality targets are ranked, so when two of them conflict, the higher one wins. There are
eight decision records, and I amended three of them when the design changed. Nothing ships until the
review board signs the release checklist, which covers the Egyptian privacy law.

## 4. System context

This is Nabd from the outside. Retailers use the mobile app, and marketers and distributors use the
dashboard. Look at the red arrows on the right: only three things leave Egypt. Two go to the language
model providers, with de-identified text only. The third goes to the push service, with a device token
and the message.

## 5. Service deployment

These are the services we run. The purple group is one GPU machine inside the country. It runs the
embeddings, the re-ranker and a small language model, so typed text is scanned before anything goes
out. Model calls leave through one place, LLMClient. Airflow sits on top because it runs batch work and
never serves a retailer.

## 6. Dual path

The top lane prepares documents, and nobody waits for it. The bottom lane answers a retailer, and it
has six seconds. Questions about an order, a price or stock take path (a): a lookup and a template,
with no language model. Document questions go through search, re-ranking and then the model. Complaints
and payment disputes go to a person.

## 7. Data and context

Each chunk says who may see it and when it expires, so an old term stops showing up by itself. We keep
the last six turns word for word and summarise the rest. If a retailer asks "and the minimum order?",
we rewrite it into a full question, and only that gets embedded. The bar shows where the time goes.
Writing the answer takes most of it, and we finish at about 4.7 seconds out of six.

## 8. Capacity, cost and fallbacks

Everything that touches typed text fits on one 24 gigabyte card. I cap each request at 4,096 tokens, so
about fifty fit at once; at the default only six would. It costs a bit over one cent per conversation,
and the target is two. To be honest, the GPU costs more than an API would, and it is there for
privacy. The table shows what the retailer sees when something breaks.

## 9. Security, evals and the feedback loop

There is a safeguard before the model and one after it. If either blocks or times out, the retailer
gets a fixed reply and a way to reach support. A release has to pass these gates. My small test run
passed every gate but one: the judge gave a correct answer a low score, which is why we calibrate it
on human labels first. Each week we review failures,
and every one we fix becomes a new test.

## 10. Agent hooks and the PoC

There is no agent today, but the hooks are ready: tool contracts, one gateway for model calls, and
saved runs with human approval. If nobody approves, nothing happens. You can run the proof of concept
with these three commands. The biggest open risk is disaster recovery: backups stay in one region, and
the chat database has no fallback yet. Thank you for watching.

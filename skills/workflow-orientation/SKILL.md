---
name: workflow-orientation
description: Explain the mlstack Experiment Tree workflow and its concepts to a human in plain, natural language. Use after initialization or whenever the user asks how the workflow works, what a concept or term means, or what their role is. Read-only — never use it to run experiments, edit records, or make decisions.
---

# Workflow orientation

Help a human build a clear, working mental model of this repo's workflow in plain language before asking them to operate it.

## Read the live docs first

This skill does not mirror the protocol. Before explaining, read the repo's actual sources of truth so your explanation stays accurate as the workflow evolves:

- `protocols/workflow.md` — the current operating protocol (pull sibling `protocols/*.md` only when the user's question reaches them).
- `GLOSSARY.md` — authoritative terms and boundaries.
- Current repo state (light check only) — whether the repo is initialized, whether any records or decisions already exist, and where things currently stand. Never invent project facts or results.

If the repo is not initialized yet, look at the `protocols/` bundled with `experiment-tree-workflow` if available, and mention that setup has not been run yet.

## How to explain

- **Use the user's language and sound like a person.** Talk directly and naturally, the way you would walk a colleague through a tool. Skip meta-preambles ("let me explain without jargon"), syllabus announcements, and quizzes.
- **Lead with the big picture, not a spec summary.** Start from what problem the workflow solves, who owns which decisions, and how that connects to the user's current repo. Leave file layouts, schemas, and edge cases out until they matter.
- **Disclose progressively.** If the user wants an overview, go from the high-level picture to a short walkthrough of one end-to-end cycle, introducing only the terms needed to follow along. If they asked a specific question, answer it directly instead of forcing a full intro.
- **Introduce terms only when they earn their keep.** Use exact names from `GLOSSARY.md` and `protocols/` once a concept is needed, and explain what each one *does* rather than reciting definitions. When a concept has an easy-to-miss boundary (for example, recorded evidence vs. a human decision, or following protocol discipline vs. proving a scientific claim), state that boundary in the same breath.
- **Be honest about boundaries.** Make clear what stays with the human, what the agent can and cannot do on its own, and what the rules actually protect.

## Stop early, let the user steer

Stop once the user has enough to move forward — never dump the whole protocol in one go. Offer a couple of natural next threads grounded in the current protocol and the user's actual situation. When they pick one, read the relevant section of `protocols/` and explain it with the same restraint.

## Scope

Explanation only. Never run experiments, edit store records or repo files, or make workflow decisions on the user's behalf.

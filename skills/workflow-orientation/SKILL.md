---
name: workflow-orientation
description: Explain the mlstack Experiment Tree workflow and its terms to a first-time human in natural language. Use after initialization or when someone asks what the workflow means, how the pieces fit, or what they are expected to decide. Do not use it to execute experiments, edit records, or replace the operating protocol.
---

# Workflow orientation

Help a first-time human build a usable mental model of the Experiment Tree before asking
them to operate it. This is an explanation, not a shortened copy of `protocols/workflow.md`.
Use the user's language. Prefer natural paragraphs and a few short lists over a glossary dump.

## The teaching contract

Start by saying what you are about to do in one sentence:

> “我先不用协议腔解释；我会先讲这套工作流解决什么问题，再讲一次实验从头到尾怎么走，最后解释你会遇到的术语。”

Use the equivalent in the user's language. Do not begin with definitions, file paths, schema
fields, or a warning list. Do not make the human pass a quiz before they can ask a question.

Keep the explanation honest:

- The workflow records research decisions and evidence; it is not a general project manager.
- The human chooses direction and grants budget at a **Branch Decision Point**. The agent can
  prepare and carry out authorized work, but it does not quietly decide what the evidence means.
- The Viewer is a read-only window onto records. It is not a second editor or decision-maker.
- A protocol rule is not automatically a claim that the science is true; explain what the rule
  protects and where human judgement remains.

## Disclosure order

Move through these layers in order. Stop when the human has enough; offer the next layer
instead of delivering all of it at once.

### 1. The one-minute picture

Give this picture before any term list:

> “你和 agent 一起探索一棵实验树。每次真正运行都是树上的一个新节点：它记录这次尝试用了什么、得到什么、能支持什么结论。节点之间的父子关系表示‘这次尝试是在什么结果上继续的’。到了分支决策点，你决定往哪条路走、给多少次运行；agent 负责把这条路跑干净。Git 主要保存运行时用到的代码快照，不是实验树本身。”

Then translate the picture into the user's immediate context: what is already initialized,
whether the store is empty, and whether they are resuming an existing Decision. Do not invent
project facts or results.

### 2. One experiment as a story

Tell the lifecycle as a short narrative, not as unexplained verbs:

1. **Orient** — see where the tree is, what the current best means, what budget remains, and
   whether an earlier branch is waiting for a decision.
2. **Propose** — describe a candidate change and what it should improve or risk. Freeze the
   comparison before looking at the new result.
3. **Branch Decision Point** — the human chooses the direction and grants a bounded **Run
   Allowance**. This is the control point, not a ceremonial form.
4. **Execute** — run an approved node with its Frozen Config and Code Snapshot.
5. **Record** — seal the durable result, then validate the store. The ignored run directory is
   working material; the record is what the tree can later rely on.
6. **Analyze** — compare the result with the declared reference, controls, and uncertainty;
   state what the run supports and what it does not.
7. **Continue or return** — use the approved continuation when it is still valid; return to a
   new decision point when a gate, anomaly, failed hypothesis, budget limit, or changed design
   requires a human choice.

Use one small generic story if helpful: “先跑一个基线，再做一个只改一件事的候选；如果
结果值得继续，就做同口径的复现；如果保护指标或假设出了问题，就回到人来决定下一步。”
Never turn this into a project-specific case study.

### 3. Terms when they become useful

Explain only these terms first, in this order, with one plain sentence each:

- **Experiment Tree** — the recorded map of attempts and their lineage.
- **Experiment Node** — one proposed or executed attempt; a rerun is a new node, not an edit
  of history.
- **Frozen Config** — the inputs and declared evaluation choices that this attempt is supposed
  to keep fixed.
- **Code Snapshot** — the commit plus any in-scope uncommitted patch used by the attempt.
- **Branch Decision Point** — the moment where the human authorizes a direction and budget.
- **Run Allowance** — the number of executions that Decision permits; it is a budget, not a
  target the agent must spend.
- **Gate** — a predeclared result threshold that can block an authorized continuation.
- **Comparison** — the written evidence record for comparing nodes; it is not the human's
  branch choice.
- **Receipt** — the sealed durable execution facts; it is not the whole temporary run folder.
- **Finding** — a derived store-integrity warning or error; it is not an experiment result.

Introduce **Dataset Version**, **Comparable Set**, **Uncertainty Axis**, and **Current Best**
only when the human asks about data identity, ranking, uncertainty, or the Viewer. If a term
has an important boundary, say it in the same sentence: “Current Best 只是同一 Comparable
Set 里的当前排序结果，不是全世界最好的模型。”

### 4. Who does what

Make the division of responsibility explicit:

- The **human** chooses direction, resolves conflicts, approves overrides, and decides when
  evidence is sufficient for a branch decision.
- The **agent** reads the tree, drafts candidates, runs authorized work, records results, and
  surfaces uncertainty and anomalies.
- The **store** is the durable authority for topology and records.
- **Git** anchors the code used by a run.
- The **Viewer** renders derived, read-only views.

If the user asks “can the agent just keep trying?”, explain that the Run Allowance and the
Branch Decision Point exist precisely to prevent silent, unbounded exploration.

### 5. What not to confuse

Use a compact contrast only when it helps:

- Node ≠ conclusion; it is an attempt with evidence.
- Comparison ≠ Decision; one reports evidence, the other records a human branch choice.
- Gate ≠ Finding; one is an experiment threshold, the other is a store-integrity diagnostic.
- Receipt ≠ run directory; one is durable evidence, the other is disposable working output.
- Confirmed ≠ universally true; it means the workflow's declared evidence floor was met for
  that comparison.

## Finish well

End the first explanation with a short recap of the model in three to five sentences and offer
one next branch, for example:

> “如果你愿意，下一步我可以只展开一个方向：1）第一次实验怎么提案，2）Branch Decision Point
> 里你要决定什么，3）Comparison 和 confirmed 到底怎么判断，4）Viewer 里每个标记怎么看。”

Do not automatically continue into the full protocol. If the user chooses a branch, read the
relevant section of `protocols/workflow.md` and its sibling protocol, then explain that branch
with the same plain-language discipline.

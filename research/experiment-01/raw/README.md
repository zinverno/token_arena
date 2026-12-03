# Reading the records

Use the task, observation and answer identifiers in [RESULTS.csv](../RESULTS.csv) to follow a result. Each task in `challenge.json` includes the public prompt, supplied inputs, evaluation rules, checks and reference. Open `answer.json` to see the response submitted for grading, its checks and tool history. In `call.json`, `content` is the visible provider output before grading, including incomplete outputs. A null is meaningful. Internal reasoning text and provider metadata were excluded. The identifiers in these records are local to the experiment.

| Stage | What to inspect |
|---|---|
| Pilots | [Original pilot attempts](pilots/pilot/call.json), [first control](pilots/control-1/results.csv), [second control](pilots/control-2/results.csv). Different generation conditions applied. |
| Strict authorship | [24 original and repair outputs](strict-authorship/call.json), [12 slot decisions](strict-authorship/author-slots.json), [retrospective technical normalization](strict-authorship/retrospective-review.json) |
| Independent discovery | [Four task definitions](discovery/challenge.json), [answers](discovery/answer.json), [spending](discovery/discovery-billing.json) |
| Competition | [Target selection](competition/evidence-selection.json), [six author decisions](competition/author-decisions.json), [task and check definitions](competition/challenge.json), [model answers](competition/answer.json), [weakness matrix and role assignment](competition/results.json) |
| Final | [Eight frozen tasks](final/challenge.json), [answers and critiques](final/answer.json), [eight paired comparisons](final/paired.csv), [per-call spend](final/finance.json) |

The two rows of experimental interest are the independently scored original answer and its revision on the same task. Results count the shared draft once per physical execution. The physical ledger distinguishes actual payments from the estimated cost of independently deploying each arm. The financial report includes an early RUB 13.038850 expense with no surviving request attribution.

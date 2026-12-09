# Results

## Baseline v1: rules R1-R4

Run `c94c1920-7fd0-4c06-b2a1-a56b777af1df` (rules v1), scored with `05_evaluation/01_evaluate_rules`
after the day-level split fix (PR #13). Scored from 2022-09-04 (after the warm-up):
train = Sep 4-5, validation = Sep 6-7. Test is untouched.

### Account-days
Positive account-days: 1,364 (train), 1,602 (val).

| Rule | Alerted (train / val) | Precision (train / val) | Recall (train / val) |
| --- | --- | --- | --- |
| R1 fan-out | 24 / 26 | 100% / 100% | 1.76% / 1.62% |
| R2 fan-in | 24 / 38 | 4.2% / 5.3% | 0.07% / 0.12% |
| R3 pass-through | 9 / 14 | 0% / 7.1% | 0% / 0.06% |
| R4 funnel | 6 / 9 | 0% / 11.1% | 0% / 0.06% |
| All rules | 63 / 86 | 39.7% / 33.7% | 1.83% / 1.81% |

### Transactions in alert evidence
Laundering transactions: 1,176 (train), 1,082 (val).

| Rule | Evidence (train / val) | Laundering in evidence | Evidence precision | Share of laundering |
| --- | --- | --- | --- | --- |
| R1 | 123 / 86 | 122 / 85 | 99.2% / 98.8% | 10.4% / 7.9% |
| R2 | 2,246 / 1,959 | 2 / 1 | 0.09% / 0.05% | 0.17% / 0.09% |
| R3 | 46 / 25 | 0 / 1 | 0% / 4.0% | 0% / 0.09% |
| R4 | 161 / 82 | 5 / 3 | 3.1% / 3.7% | 0.43% / 0.28% |
| All rules | 2,573 / 2,151 | 126 / 89 | 4.9% / 4.1% | 10.7% / 8.2% |

### Laundering attempts with a transaction in alert evidence (train and val, 167 attempts)

| Pattern | Attempts | All rules (all via R1) |
| --- | --- | --- |
| Scatter-gather | 21 | 47.6% |
| Fan-out | 22 | 27.3% |
| Gather-scatter | 18 | 11.1% |
| Bipartite | 17 | 5.9% |
| Stack | 26 | 0% |
| Cycle | 25 | 0% |
| Random | 21 | 0% |
| Fan-in | 17 | 0% |

R2, R3 and R4 cover no attempts.

### Findings
- R1 is perfectly precise but catches under 2% of positive account-days.
- R2, R3 and R4 add 5 true positive account-days across 124 alerts.
- Cycle, stack, random and fan-in attempts are invisible to single-account rules.
- R1's precision is likely higher than on real data: normal accounts in the simulation rarely
  pay several new receivers in one day.

## Graph tool: find_cycles

`05_evaluation/02_evaluate_find_cycles`: for each of the 44 CYCLE attempts in train and val, start at the
sender of the attempt's first transaction, set as_of one minute after the attempt ends (max 12 hops), and check
whether a found cycle covers the attempt.

| Check | Recovered |
| --- | --- |
| Same accounts as the attempt | 37 / 44 (84%) |
| Exactly the attempt's transactions | 22 / 44 (50%) |

- 4 of the 7 misses have hops that are not strictly later than the previous hop, so they are excluded by
  the point-in-time rule.
- Exact paths are ambiguous when accounts trade back and forth: several sets of payments form the same loop.
- This measures reconstruction from a known starting account, not detection. Rules R1-R4 cover 0% of cycle attempts.
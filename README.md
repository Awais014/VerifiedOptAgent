# VerifiedOptAgent

VerifiedOptAgent translates a two-shift operations brief into a linear or mixed-integer model, solves it with SciPy HiGHS, checks each constraint against its source sentence, and returns an allocation, a human-review decision, or an abstention.

AI4015 Agentic Artificial Intelligence · Fall 2026 · G1-01 · Muhammad Awais (22I-0930) · Supervisor Muhammad Sajjad

## Phase 2 findings

On 400 held-out cases from 50 operational scenarios, the offline verified system recovered all 50 transient omissions. It produced 300 exact models, escalated 100 persistent faults and accepted 249 cases. Every accepted case had the correct structure and objective. A single-pass solver accepted 150 incorrect models among 349 acceptances. All systems used the same inputs, reference scorer and HiGHS backend.

| Policy | Exact models | Accepted | Errors among accepted | Generations per case |
|---|---:|---:|---:|---:|
| Single pass | 250/400 | 349 | 150/349 (42.98%) | 1.00 |
| Solver-feedback proxy | 250/400 | 349 | 150/349 (42.98%) | 1.13 |
| Verified | 300/400 | 249 | 0/249 (0%) | 2.00 |
| Best of two | 300/400 | 349 | 100/349 (28.65%) | 2.00 |

The deterministic parser covers the benchmark’s controlled two-shift language. It abstained on all five free-form Phase 1 prompts and all 200 public comparison problems. These transfer runs bound the scope of the headline figures.

### Gap resolution

The middle comparison column uses the Phase 1 solver-feedback proxy on the same OpsOR-Shift data. LLMOPT’s published paper reports solving accuracy on public datasets. The separate E2 public comparison below uses that metric.

| Phase 1 gap | Component | Metric | Base-paper method proxy | Verified result | Addressed? |
|---|---|---|---:|---:|---|
| Semantic verification | Source-row audit, independent wording probe and repair | CCR / HCR / paired invariance | 95.24% / 4.76% / 100% | 97.62% / 4.65% / 100% | Partially. All first-attempt omissions flagged. Extra-row rate exceeds the 3% target. |
| Calibrated refusal | Held-out group threshold plus solver feasibility gate | Accepted error / coverage | 42.98% / 87.25% | 0% / 62.25% | Partially. The empirical target was met here. Population selective risk remains unestablished. |
| Equal compute | Bounded adaptive retry and Best-of-N control | Exact models at two generations maximum | 62.50% (debugger) / 75.00% (Best of two) | 75.00% | Not demonstrated. The 20-point advantage over Best of two was absent. Live-token efficiency remains open. |

## Run one brief

Use Python 3.12 and Git. The default workflow runs on CPU without service credentials.

```bash
git clone https://github.com/Awais014/VerifiedOptAgent.git
cd VerifiedOptAgent
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m src.phase2 <<'END'
Plan two shifts for freight loading. Use nonnegative whole units. Minimize cost at 4 per early unit and 7 per late unit. Schedule at least 18 units in total. Limit the early shift to 12 units. Limit the late shift to 10 units.
END
```

The optimum is 12 early units and 6 late units at a cost of 90. The CLI prints JSON containing the candidate, solver status, allocation, audit, selected attempt, decision and event trace. Pass a UTF-8 text file as the positional argument to solve from disk. Unknown clauses go to review when a candidate exists. Solving a case never dispatches resources.

## Architecture

```mermaid
flowchart TD
    T["Operational text"] --> P["Sentence parser"]
    P --> F["Formalizer"]
    F --> S["HiGHS solver"]
    S --> V["Source and coefficient audit"]
    V -->|Discrepancy| R["Retry or paraphrase probe"]
    V -->|Check wording| R
    R -->|Remaining budget| F
    V --> D["Calibrated decision"]
    S -->|Infeasible after retries| D
    D --> O["Allocation, review or abstention"]
```

The formalizer receives text and bounded feedback. Evaluation references and fault labels stay in the experiment harness. The verifier independently reads source clauses, matches signed and scaled rows, and checks costs, types and bounds. When a candidate passes and a generation remains, the controller reformulates an alternate wording and compares both structures. The graph fingerprint uses two rounds of Weisfeiler–Lehman refinement on the variable–row incidence graph. A matching canonical signature also checks each named variable, objective and row. Variable renaming and arbitrary algebraic reformulations can fall outside this equivalence rule.

The calibration step takes the largest audit score among correct feasible outputs in each eligible calibration group. It selects the order statistic at rank `ceil((n+1)(1-alpha))`. An unavailable rank defers all successful solves for review. This threshold measures compatibility with calibration examples. Conditional error among accepted cases is measured separately on test data.

## Data and experiments

`data/phase2.py` generates 90 numeric scenarios across five operational settings. The settings share one early/late allocation structure. Eight variants per scenario cover original wording, paraphrase, transient row omission, persistent RHS change, persistent extra row, contradiction, ratio policy and coupled policy. Faults are applied to generated candidates by the experiment harness. The 15 development, 25 calibration and 50 test groups are disjoint. The manifest records seed 4015 and all group assignments.

| Experiment | Command | Saved evidence |
|---|---|---|
| E1 · Simple baseline | `python -m experiments.run --experiment E1` | `results/E1.json` |
| E2 · Solver-feedback control | `python -m experiments.run --experiment E2` | `results/E2.json` |
| E2 · Published comparison | Clone the pinned upstream history and run the commands below | `results/E2-public.json` |
| E3 · Complete system | `python -m experiments.run --experiment E3` | `results/E3.json`, calibration and sample trajectories |
| E4 · Gap-wise tests | `python -m experiments.run --experiment E4` and `python -m experiments.sweep` | `results/E4.json`, `results/compute-sweep.json` |
| E5 · Remove audit, calibration or retry | `python -m experiments.run --experiment E5` | `results/E5.json` |
| E6 · Efficiency and reliability | `python -m experiments.run --experiment E6` | `results/E6.json` |

```bash
python -m experiments.run              # main test run, 2,800 policy/case records
python -m experiments.sweep            # E4 caps of 1, 2 and 3 generations
python data/generate_dataset.py
python -m experiments.transfer          # original Phase 1 prose
git clone --filter=blob:none https://github.com/antgroup/LLMOPT.git ../LLMOPT
python -m experiments.paper_benchmark ../LLMOPT
```

The main CSV is gzip-compressed at `results/cases-all.csv.gz`. Per-experiment runs write separate case files. To measure development iterations, use `--split dev --output outputs/dev --logs outputs/dev-logs`. To regenerate the figure, install `matplotlib==3.10.8` and run `python -m experiments.plot`. Timing varies by host. All reported offline policies consumed zero provider tokens and incurred zero API charges.

![Offline compute and selective-execution measurements](results/comparison.png)

### E2 public comparison

| Paper-era test split | Cases | LLMOPT Qwen1.5-14B, published solving accuracy | VerifiedOptAgent offline, measured solving accuracy |
|---|---:|---:|---:|
| NL4Opt | 100 | 93.0% | 0/100 |
| IndustryOR | 100 | 46.0% | 0/100 |

The runner verifies file checksums at upstream revision `f46b2c5bcf749d8188b04a8e3a6c57dbfdf94dd3`, before the 2025 test-set revisions. Each question is passed to the same text-only pipeline. A missing solution counts as a miss. The published figures come from Table 1. The original trained checkpoint was not run locally. The controlled solver-feedback experiment implements one part of the base approach. [ICLR paper](https://proceedings.iclr.cc/paper_files/paper/2025/hash/fbe6dd68b0cf2b1d43b458d2b8ca31b0-Abstract-Conference.html) · [Pinned test files](https://github.com/antgroup/LLMOPT/tree/f46b2c5bcf749d8188b04a8e3a6c57dbfdf94dd3/data/testset)

### Metrics and failure analysis

Exact formulation accuracy compares named variable domains, objective terms and the multiset of canonical constraint rows to the reference. It credits a correctly modeled infeasible instance. CCR is the number of matching rows divided by reference rows. HCR is the number of unmatched candidate rows divided by emitted rows. SIS is the fraction of paired clean/paraphrase cases with matching models. Objective accuracy tests the optimum on feasible references. An accepted error means the accepted case lacks an exact model or a matching optimum. Undefined ratios are stored as JSON null.

In E5, removing verification reduced exact accuracy to 62.5% and increased accepted error to 42.98%. Removing calibration kept exact accuracy at 75% but accepted 100 incorrect plans. Removing the second generation retained zero observed accepted errors and reduced acceptances from 249 to 199. In E6 the verified run averaged 2.34 ms per case with a 2.98 ms 95th percentile on the recorded host.

| Example from group D1-01 | Trace and outcome |
|---|---|
| Clean allocation | Both wordings yield the same optimum and structure. The system accepts. |
| Transient omission | The labor row is missing on attempt one. The audit requests it, the second formulation restores it and the system accepts. |
| Persistent RHS change | Both attempts alter the demand value. HiGHS can solve the changed model. The source audit sends it for review. This accounts for 50 model failures. |
| Persistent extra row | Both attempts add an unsupported late-shift cap. The optimum can stay the same. The audit sends it for review. This accounts for the other 50 model failures. |

All eight sample trajectories include sentence inputs, candidate coefficients, solver outputs, audit findings and decision events. Persistent faults would require an alternative generator or human revision. The original-prose and public-benchmark failures arise before optimization, when the offline grammar cannot construct a candidate. [Sample trajectories](logs/trajectories-test.json) · [Development log](docs/devlog.md)

## Optional chat model

Set values from `.env.example` in the shell. The application reads exported variables. `OPENAI_API_KEY` authenticates the OpenAI endpoint. `OPT_MODEL` selects a model snapshot. `OPT_CHAT_URL` and `OPT_CHAT_API_KEY` configure an alternative Chat Completions endpoint. The adapter validates JSON against the existing Pydantic contract and charges the returned usage to a per-case budget. It never executes generated Python. A missing matching calibration artifact causes successful solves to go to review in the proposed policy.

```bash
python -m experiments.run --provider chat --experiment E3 --split dev --output outputs/chat-dev --logs outputs/chat-dev/logs
python -m src.phase2 brief.txt --provider chat --calibration outputs/chat-dev/calibration.json
```

Chat experiments request temperature 0, record seeds 4015, 4016 and 4017, and report means and sample standard deviations for defined runs. The default token ceiling is 20,000 per case. These commands make billable calls when pointed at a commercial provider. Live model quality and pricing were not measured for this release. The adapter contract was exercised with a local response fixture.

## Changes since Phase 1

Phase 1 passed reference models into the inference pipeline, used a mock provider and a hand-set calibration sample, and compared a candidate optimum with a reference to approximate invariance. Phase 2 uses a text-only interface, group-held-out calibration, independent scoring and explicit paired reformulation. It adds an offline two-shift benchmark extension and an optional chat provider. The CLI serves as the operator interface. The original five problems and their historical baseline remain reproducible with `python data/generate_dataset.py`, `python data/generate_perturbations.py` and `python run_baseline.py`.

No supervisor feedback was supplied with the project files. The course requires the student-authored paper and both Turnitin reports for submission. The source and experiment results provide the evidence for that work.

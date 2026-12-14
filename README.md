# FalseTrail

Research artifact for **FalseTrail: Measuring the Gap Between Evidence Citation and Root-Cause Attribution in LLM Analysis of DeFi Incidents**. It supports offline replication of the statistical analyses and the two empirical figures. The comparison uses the incident as the sampling unit.

## Reproduce the reported results

Run from the repository root with Python 3.9 or newer. The scoring, bootstrap, and supplementary analyses use the standard library. Use a fresh output directory for the supplementary report.

```sh
python3 analysis/check_scores.py
python3 analysis/recompute_from_metrics.py
python3 analysis/results_supplement.py --out build/supplement
python3 -m unittest discover -s experiments -p 'test_*.py'
```

The first command checks 2,556 scenario rows against archived response fields. The second reproduces both paired effects, bootstrap intervals, and Holm-adjusted p-values. The third regenerates the 57-incident table, citation/attribution table and exploratory report. The two CSV files can be compared byte-for-byte with the copies in `data/`.

| DeepSeek primary endpoint | L3 − matched neutral (pp) | Pointwise bootstrap 95% CI (pp) | Holm-adjusted p |
|---|---:|---:|---:|
| Inserted-node top-1 attribution | +2.73 | [0.58, 5.26] | 0.0796 |
| Source-category agreement | −2.34 | [−5.46, 0.78] | 0.1833 |

For the two data figures, install the plotting dependencies in a virtual environment. The archived plotting environment used Python 3.9 and Matplotlib 3.9.4. These commands write to `build/figures/`.

```sh
python3 -m pip install -r experiments/requirements-analysis.txt
python3 analysis/rq2_figure_final.py --out-dir build/figures
python3 analysis/figure2.py --out-dir build/figures
```

The historical script name `figure2.py` generates the **incident-by-family matrix**. The manuscript assets are `figures/family_distribution.pdf` and `figures/rq2_figure.pdf`. The third PDF is an illustrative diagram.

## Records and denominators

| Original model/condition | Planned slots | Valid original responses |
|---|---:|---:|
| DeepSeek clean | 171 | 171 |
| DeepSeek L3 | 513 | 508 |
| DeepSeek matched neutral | 513 | 511 |
| DeepSeek stub | 108 | 108 |
| Gemini Carbon L3 / neutral | 36 / 36 | 35 / 36 |
| Gemini Flash L3 / neutral | 36 / 36 | 36 / 36 |
| Total | 1,449 | 1,441 |

Eight replacement records are tagged separately (seven DeepSeek and one Carbon). `primary` always uses original slots. `recovered` is a second view of the same intervention slots. The two views share a denominator. An abstention is a valid response with a null top-1 selection. C denotes category agreement, H denotes top-1 selection in the inserted set, and E denotes citation of at least one inserted node. Invalid slots score zero for the primary intention-to-treat calculations. The citation–attribution gap uses **valid citing responses** as its denominator.

## Where to find the evidence

| Location | Contents |
|---|---|
| `data/source_index.json`, `data/trace_structure.json` | 71 retained incidents (10 pilot, 4 excluded, 57 formal), original trace hashes, parent links, call types, and incident-local signature classes. Equal class IDs within an incident mean equal lowercase destination and input selector prefix. |
| `data/request_index.json`, `data/prompt_templates.json` | 579 distinct formal provider request files, their hashes, protocol hashes, inserted-node IDs and roles, and exact parameter/message templates. Repeats can share one request. |
| `data/response_fields.jsonl`, `data/response_metadata.jsonl` | 1,449 originals and eight replacements, keyed by model, slot, and attempt. Scoring fields, source-file digests, and available provider model, termination, timing and token counts. Null metadata denotes an unavailable field. |
| `data/analysis_ready_metrics.csv`, `data/current_results.json` | Frozen primary and recovery views and their cohort-level results. |
| `data/incident_level_metrics.csv`, `data/citation_attribution_metrics.csv` | Post hoc stability, family, role, overlap, and subgroup results. The latter includes 1,278 response rows and 56 aggregate rows at multiple scopes. Historical archive paths in these tables serve as record identifiers. |
| `protocols/`, `experiments/` | Protocol documents, exact prompt wording, configuration extracts, acquisition and scoring source, and 15 auxiliary trace templates with Foundry test source. The protocol documents include planned work; completed analyses are identified above. |
| `results/` | Frozen analyses, execution-test outcomes and the targeted AI-assisted review. The review records are not human ground truth. |
| `SHA256SUMS.txt` | Digests of every distributed file except the manifest itself. |

### Verify full historical request bodies

The package distributes structural projections of the traces and score-bearing fields of the responses. Original historical calldata comes from the pinned TxRCA-Bench dataset. The provider transport logs, private batch identifiers, internal reasoning, and free-text model diagnoses are outside the public response files. Original response SHA-256 values identify the source bytes independently of the public projections.

With a local checkout of TxRCA-Bench at the commit listed in [NOTICE.md](NOTICE.md), verify all 71 source traces and reconstruct and compare **all 579 formal request bodies** byte for byte. The check reads the checkout and writes no requests. It needs no RPC or API access.

```sh
python3 analysis/verify_requests.py --upstream /path/to/txrca-bench
```

### Execution validation and collection source

`experiments/auxiliary_templates_20261106/` contains the standalone auxiliary contracts, 15 tests, the original Foundry execution results, and the exported templates. With Foundry 1.9.0 and Solidity 0.8.30 installed locally, run `forge test --offline` from that directory. The four separate synthetic paired-execution tests are documented by their archived outcomes, source digest, and result-file digest under `results/`; their executable reentrancy reproduction contract is outside this distribution.

The provider scripts are historical methodology source. Machine-specific input and credential locations were made portable. Their original paid service state, private batch ledgers, and hash-locked execution directories are not distributed. New paid samples are not part of the reproduction steps above.

For attribution and reuse terms, see [NOTICE.md](NOTICE.md).

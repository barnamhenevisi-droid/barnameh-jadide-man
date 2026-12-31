# post_processing

SST assignment for special Antrag SSTs (E00, A01, AMB, AMU, AME, AMD, AOR, AMW) on top of the PnC model.
New batches are **prediction only** – nothing here trains a model.

The decision unit is the **stack**: a stack of a special SST is almost always one document.
A stack gets an SST from Data Matrix fields (Technikblatt) and OCR regex signals; without a matching rule it stays
`A00`. For one small group (broken or missing Technikblatt and no Antrag form seen) an LLM then reads the email and can
change the SST to A01 / E00. The final result is `llm_intent/stack_sst_final.csv` (rules + LLM). Without SecureGPT the
rules result `sst_rules/stack_sst.csv` can be used. The signature check was tested and is **not** part of the final path
(`sst_rules_and_signals.md`, section 8).

**Status 31.12.2026:** rules and LLM fallback unchanged since 28.12.2026. New batch (`antrag_life_special_SST`, without
AOR): 7,773 of 10,035 stacks right (77.5 %). Old batch (`antrag_life_A00_G07_MAD`): 6,239 of 6,393 A00 stay A00 (97.6 %).
More than half of the errors are AMD / AME whose Technikblatt we can read; the questions to the business are open
(section 9). A check on a fresh batch is still missing.

All rules and the full regex text: [`sst_rules_and_signals.md`](sst_rules_and_signals.md).

## Files

| File | Purpose |
|---|---|
| `datamatrix.py` | Shared core: read Data Matrix codes, split a stack into Technikblätter, decode each, `tb_status`, contract fields. No `main`. |
| `datamatrix_signals.py` | Data Matrix result per stack (TB status, `kzbAV`, `mandantId`, …) |
| `email_pages.py` | Email page selection (email, letter, continuation with evidence), used by `sst_signals.py`; also writes it per page with the reason |
| `sst_signals.py` | OCR regex signals per stack; E00/A01 phrases on the email pages |
| `llm_fallback/llm_intent.py` | LLM fallback after the rules (SecureGPT): intent of the email for stacks with a rule of `FALLBACK_RULES` and no Antrag form; writes the final SST |
| `llm_fallback/response_model.py` | Answer of the LLM (`intent`, `evidence`), checked with pydantic |
| `llm_fallback/securegpt_client.py` | SecureGPT connection for `llm_intent.py` (text only); the model is set here (`MODEL`) |
| `prompts/` | Prompt of `llm_intent.py`, one file per part (`common.md`, `E00.md`, `A01.md`, `A00.md`), and of `signature_check.py` (`signature.md`) |
| `signature/signature_check.py` | Experiment, not in the final path: are the signature fields of DÄV stacks signed (SecureGPT vision) |
| `sst_rules.py` | Rules → predicted SST per stack, scores against the Snowflake SST |
| `special_sst_check.py` | Model check: page classes, document boundaries, stack types per SST |
| `tb_datamatrix_check.py` | Validation of the decoder per document against `sfdoc_class` |

## Requirements

Before these steps the batch must have gone through mapping, download/render, OCR/CLIP and the model run in
`training` (`prepare --no-splits`, `precompute_features --predict-only`, `predict_stage2 --predict-only`).

## Run (from the project root, in this order)

**1. Data Matrix per stack**
```
PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.post_processing.datamatrix_signals --batch-id <batch_id> --workers 64
```

**2. OCR signals per stack**
```
PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.post_processing.sst_signals --batch-id <batch_id> --samples 0
```

**3. Rules → SST per stack** (needs 1 and 2)
```
PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.post_processing.sst_rules --batch-id <batch_id>
```

**4. LLM fallback after the rules → final SST** (needs 3; model in `llm_fallback/securegpt_client.py`)

Check the prompts first, without calls:
```
PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.post_processing.llm_fallback.llm_intent --batch-id <batch_id> --dry-run
```
Test on a few stacks:
```
PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.post_processing.llm_fallback.llm_intent --batch-id <batch_id> --limit-stacks 100
```
All fallback stacks:
```
PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.post_processing.llm_fallback.llm_intent --batch-id <batch_id>
```
The final SST is written to `llm_intent/stack_sst_final.csv`; `sst_rules/stack_sst.csv` is not changed. With
errors (`429` quota, `database is locked`) use `--workers 1` and run again: only the errors are asked again.

**Optional – model check**
```
PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.post_processing.special_sst_check --batch-id <batch_id> --predictions <predict_stage2 CSV>
```

**Optional – email pages per page with the reason (to check them)**
```
PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.post_processing.email_pages --batch-id <batch_id>
```

**Optional – decoder validation**
```
PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.post_processing.tb_datamatrix_check --batch-id <batch_id>
```

Long runs: start with `nohup … > <log> 2>&1 &`. Step 1 (per page) and step 4 (per stack) have a cache and continue after an
interruption; steps 2 and 3 always run completely. After a change in `sst_signals.py` run steps 2, 3 and 4 again, after a
change in `sst_rules.py` steps 3 and 4.

## Options

| Option | Script | Meaning |
|---|---|---|
| `--workers` | `datamatrix_signals` | Processes for reading (default 32) |
| `--limit-stacks N` | `datamatrix_signals`, `sst_signals` | First N stacks only (smoke test) |
| `--save-payloads` | `datamatrix_signals`, `tb_datamatrix_check` | Writes decoded XML to `tb_payloads/` |
| `--label-fixes <csv>` | `sst_rules` | CSV with `stack_id`, `fixed_sst` (labels the business corrected): a second score table, `sst_scores_fixed_labels.json` |
| `--max-continuation N` | `email_pages` | Continuation pages in a row (default 2; still only with evidence) |
| `--dry-run` | `llm_intent` | Builds the prompts, writes 5 of them to `llm_inputs_sample.txt`; no SecureGPT calls |
| `--stacks-csv <csv>` | `llm_intent` | Only the stacks in this CSV (column `stack_id`) |
| `--limit-stacks N` | `llm_intent` | First N chosen stacks |
| `--workers N` | `llm_intent` | Parallel SecureGPT calls (default 4) |
| `--samples N` | `sst_signals` | Writes N email texts per group to `email_samples.csv` (default 30, `0` = off) |

⚠️ `tb_payloads/`, `email_samples.csv`, `llm_inputs_sample.txt`, `llm_intent.csv`, `llm_intent.jsonl` and `signature_fields.csv` contain **personal data**. Keep them in the batch folder; do not commit or share.

## Outputs (`results/<batch_id>/`)

| Folder | File |
|---|---|
| `datamatrix/` | `tb_stack_status.csv` |
| `email_pages/` | `email_pages.csv` (selected pages), `email_page_audit.csv` (all pages with `kind`, `selected`, `reason`) |
| `sst_signals/` | `stack_signals.csv` (with `email_pages`: email pages as `MID:pdf_page`) |
| `llm_intent/` | `llm_intent.csv` (intent, quote, decision per asked stack), `stack_sst_final.csv` (**final SST**, rules + LLM) + `sst_scores.json`, `llm_inputs_sample.txt` (dry run) |
| `sst_rules/` | `stack_sst.csv` (`mids`, `stack_id`, `sst`, `true_sst`, `predicted_sst`, `rule`), `sst_scores.json`: result of the rules |
| `special_sst_check/` | metrics and stack types |

Caches (in `classification_output/`): `datamatrix_texts.jsonl`, `datamatrix_fallback.jsonl`, `ocr_text.jsonl`, `llm_intent.jsonl`.

# SST rules and signals, category Antrag

Status: 31.12.2026. Code: `classification/post_processing/`. How to run it: [`README.md`](README.md).
Measurements, tests and signals that were left out: [`sst_experiments.md`](sst_experiments.md).

## 1. Rules

The decision unit is the **stack**: 99.1 % of the stacks with a special SST are one single document. The rules run in
this order (`sst_rules.py`); the first one that fires gives the SST of the whole stack.

| # | Rule | SST | Fires when |
|---|---|---|---|
| 1 | `amu_datamatrix` | AMU | Data Matrix: `kzbAV` = `RUECKDECK_UK` |
| 2 | `amb_datamatrix` | AMB | Data Matrix: `kzbAV` = `DIREKT` |
| 3 | `amu_ocr` | AMU | no `kzbAV`, but the OCR text shows a U-Kasse |
| 4 | `amb_ocr` | AMB | no `kzbAV`, but the OCR text shows a bAV |
| 5 | `e00_phrase` | E00 | the newest email is a reminder |
| 6 | `a01_phrase` | A01 | the newest email brings missing documents, or a Nachbearbeitung from AXA is quoted. With an Antrag form in the stack only the quoted Nachbearbeitung counts |
| 7 | `amd_broken_daev` | AMD | Technikblatt broken **and** DÄV |
| 8 | `a01_no_axa_form` | A01 | there is an email but no Antrag form (no `AXA01` form number, no title "Antrag auf Abschluss") |
| 9 | `tb_broken_or_missing` | AMD / AME | Technikblatt broken or missing: AMD for DÄV, else AME |
| – | `none` | A00 | no rule fired: normal stack, the model decides per page |

**Why this order (business, 16. / 17.12.2026):**

- bAV and U-Kasse are always AMB / AMU, also with a broken Technikblatt.
- AMD / AME are only for a **new application**. A reminder stays E00, a supplement stays A01.
- Rule 8 and the condition in rule 6 (Antrag form in the stack) are our own, not yet confirmed by the business.

| | Technikblatt intact | Technikblatt broken / missing |
|---|---|---|
| New application | A00 | AME (AMD for DÄV) |
| Reminder / supplement | E00 / A01 | E00 / A01 |

**No rule:** AOR (needs a lookup in AMA; these stacks are left out of the scores), AMW (struck out by the business), LNS
(out of scope).

## 2. Signals

**Data Matrix** (`datamatrix_signals.py`):

| Signal | Meaning |
|---|---|
| Technikblatt `intact` | containers 102 (Antrag) and 103 (Angebot) are complete |
| Technikblatt `broken` / `no_tb` | 102 or 103 is incomplete / no Technikblatt found |
| `kzbAV`, `mandantId` | bAV type and company, from container 103 |
| `forms` | AXA form numbers from the small `AXA01` codes |

The rules use the first reading (`tb_status_before_fallback`).

**OCR text** (`sst_signals.py`, with the exact patterns):

| For | Text, for example | Where |
|---|---|---|
| E00 | "erinnern", "Bearbeitungsstand", "keine Police", "keine Rückmeldung" | newest email |
| A01 | "fehlende Unterlagen", "ergänzende Angaben", "nachgereicht" (not "wird nachgereicht") | newest email |
| A01 | quoted AXA Nachbearbeitung | whole email page |
| AMU | "Durchführungsweg: Unterstützungskasse", "Unterstützungskasse AXA e.V.", "Rückdeckungsversicherung der … Unterstützungskasse" | every page |
| AMB | "Routing: bAV", "Durchführungsweg: Direktversicherung", "Direktversicherung … § 3 Nr. 63 EStG", "§ 100 EStG" | every page |
| DÄV | "Deutsche Ärzteversicherung", "Gesellschaft: DÄV", DÄV sender; only when `mandantId` was not read and the page does not say "Gesellschaft: AXA" | every page |

`email_pages.py` finds the email pages. Only the newest message counts, not the older emails quoted below it.

## 3. LLM fallback after the rules

Rule 9 gives AMD / AME, but these are only for a new application. Without an Antrag form this is doubtful, so an LLM
(SecureGPT, `llm_fallback/llm_intent.py`) reads the email when all three are true:

1. rule 9 decided,
2. the stack has an email page,
3. OCR found no title "Antrag auf Abschluss".

Extra documents → A01, reminder → E00, any other answer → AMD / AME stays. The LLM must quote the email, and the quote is
checked against the text. New batch: 84 stacks asked, 43 corrected, 4 right ones lost.
Final result: `llm_intent/stack_sst_final.csv`.

## 4. Results

**New batch** `antrag_life_special_SST` (special SSTs only, no A00 stacks): 7,773 of 10,035 stacks right (**77.5 %**).

| SST | Stacks | Recall | Precision |
|---|---|---|---|
| AMB | 2,194 | 0.984 | 0.983 |
| AMU | 105 | 0.886 | 0.727 |
| E00 | 2,714 | 0.868 | 0.947 |
| A01 | 1,200 | 0.728 | 0.890 |
| AMD | 1,286 | 0.635 | 0.867 |
| AME | 2,486 | 0.594 | 0.859 |
| AMW | 47 | 0 | – |

3 more stacks have several special SSTs. In production, precision will be lower, because most stacks there are A00.

**Old batch** `antrag_life_A00_G07_MAD` (only A00): 6,239 of 6,393 stay A00 (**97.6 %**), 154 get a wrong SST.

## 5. Known limits

- **AMD / AME with a readable Technikblatt:** 1,190 stacks, more than half of all errors. The clerk says it is broken ("TB
  kaputt trotz Analyse"), we can read it, so we give A00.
- **E00 needs AMA:** the text shows a reminder, but not whether the Antrag is already in AMA.
- **AMB / AMU labels:** 24 U-Kasse stacks are labelled AMB, so AMU precision looks lower than it is.
- **Tested and not used:** signature check for DÄV, LLM for the other rules, "Neuantrag" in the email subject (reasons in
  `sst_experiments.md`).

## 6. Open questions for the business

Prepared 30.12.2026, no answers yet:

1. AMD / AME although we can read the Technikblatt: does it stay AMD / AME, or can it be A00?
2. "Anbei die fehlenden Unterlagen": when is it A00, when A01?
3. Why are some reminders A00? And are E00 without a reminder in the text visible only in AMA?
4. Are the 24 U-Kasse stacks labelled AMB label errors?
5. Is an email without an Antrag form usually A01 (rule 8), also with "Neuantrag" in the subject?
6. When is a lookup in AMA available (E00, AOR, AMD, AME)?
7. Is the class after the Analyse (still 40) available in production?

## 7. To do

- **Check on a fresh batch:** all SSTs in the production mix, other dates; run once without changing the rules. The rules
  were built on the two batches above, so new data can give lower scores.
- **Human review with a threshold** (proposal, not built): post_processing is the least certain step, so its decisions
  should be routed: below the threshold a clerk checks the stack. Details: `sst_experiments.md`, section 7.

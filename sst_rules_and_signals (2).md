# SST rules and signals, category Antrag

Status: 31.12.2026 (rules and scores of 28.12.2026, unchanged since; test of 30.12.2026 in section 3.2). Code in `classification/post_processing/`: `sst_rules.py` (rules), `sst_signals.py` (OCR signals),
`datamatrix_signals.py` (Data Matrix signals), `datamatrix.py` (Data Matrix reading and decoding).

---

## 1. How the SST is decided

- The decision unit is the **stack**: 99.1 % of the stacks with a special SST are one single document.
- The rules run **in this order**; the first rule that fires gives the SST of the whole stack.
- If no rule fires, the stack is a normal stack: the model gives the document boundaries and the page classes
  (A00, G07, MAD, TB0 inside A00).

| # | Rule | SST | Source | Fires when |
|---|---|---|---|---|
| 1 | `amu_datamatrix` | AMU | Data Matrix | `kzbAV` contains `RUECKDECK_UK` |
| 2 | `amb_datamatrix` | AMB | Data Matrix | `kzbAV` contains `DIREKT` |
| 3 | `amu_ocr` | AMU | OCR | `kzbAV` is empty **and** a U-Kasse signal (section 3.3) |
| 4 | `amb_ocr` | AMB | OCR | `kzbAV` is empty **and** a bAV signal (section 3.4), e.g. § 3 Nr. 63 EStG in the Antrag title |
| 5 | `e00_phrase` | E00 | OCR | a reminder phrase in the newest message on the email pages (section 3.1) |
| 6 | `a01_phrase` | A01 | OCR | a supplement phrase in the newest message on the email pages, or a quoted AXA Nachbearbeitung; **with an Antrag form in the stack only with the quoted Nachbearbeitung** (section 3.2) |
| 7 | `amd_broken_daev` | AMD | Data Matrix + OCR / `mandantId` | Technikblatt `broken` before the fallback **and** DÄV (section 3.5). After the phrases: AMD is only for a new application |
| 8 | `a01_no_axa_form` | A01 | Data Matrix (AXA01) + OCR | The stack has an email but **no Antrag form**, so it probably only brings extra documents. All three must be true: (1) OCR finds an email header (`email_header` > 0); (2) no AXA form number is read from the small `AXA01` Data Matrix (`forms` is empty); (3) OCR does not find the form title "Antrag auf Abschluss" (`antrag_form_text` = 0) |
| 9 | `tb_broken_or_missing` | AMD / AME | Data Matrix (+ OCR for DÄV) | Technikblatt `broken` or `no_tb` before the fallback; **AMD** if DÄV (section 3.5), else **AME** |
| – | `none` | A00 | model | no rule fired |

`antrag_form_text` = pattern `antrag ?auf ?abschluss`. It is a second check for rule 8: the form can be in the stack
although its small Data Matrix was not read.

**Order (business meeting 16.12.2026, answers 17.12.):**
1. bAV / U-Kasse are the clearest signals: always AMB / AMU, also with a broken Technikblatt (rules 1-4). AMU before AMB: a U-Kasse document also holds bAV words. § 3 Nr. 63 EStG in the Antrag title is one AMB signal like the others, **not** before U-Kasse (business: "gleich wie 3 / 5").
2. E00 and A01 from the newest email, including its subject (rules 5-6). A01 has priority over the Antrag SSTs (AMB / AMU / AMD / AME), **not** over E00.
3. AMD / AME are only for a **new application** with a broken or missing Technikblatt; a reminder or a supplement stays E00 / A01. So `amd_broken_daev` runs after the AMU / AMB rules and the phrases. Simulation on the new batch, before the change: 94 stacks become right (78 AMB, 9 E00, 5 A01, 2 AMU) and 26 right AMD become wrong, net +68.
4. Our own structural rule (rule 8), then the rest with a broken / missing Technikblatt (rule 9).

| | Technikblatt intact | Technikblatt broken / missing |
|---|---|---|
| New application | A00 | AME (AMD for DÄV) |
| Reminder / supplement | E00 / A01 | E00 / A01 |

**Lookup in AMA (business):** E00 is set only when the same Antrag with a policy is in the file in AMA; otherwise the stack is processed as a new application. AME / AMD also only when the Antrag is not in AMA. The rules read only the text, so E00 here means "the email is a reminder"; like AOR, the final decision needs the lookup.

**Not used:** a contract number (`0077…`) on the email page as an A01 rule (about +46 on this batch): it also comes with Bestand documents, which are not in our data; a contract number on an email page is A01 in only 57 % of the stacks with it.

**After the rules:** the LLM fallback (`llm_fallback/llm_intent.py`, section 7) reads the email of the stacks that ended with rule 9, have an email page and show **no Antrag form title** in the OCR: AMD / AME are only for a new application, and none is seen there. It can change them to A01 (`llm_a01`) or E00 (`llm_e00`); every other answer keeps AMD / AME. The final result is `llm_intent/stack_sst_final.csv`. A signature check for DÄV was tested and is not used (section 8).

**Confirmed by the business (Manuela Dujimovic, 10.12.2026):**

| Case | Document class | SST | Markers on the Antrag form |
|---|---|---|---|
| bAV Direktversicherung | 40 | **AMB** (always) | "**bAV** … als **Direktversicherung** nach § 3 Nr. 63 EStG" |
| Unterstützungskasse (also a Rückdeckung for a U-Kasse) | 40 | **AMU** (always) | "Rückdeckungsversicherung … **Unterstützungskasse**" |

Orga-Nr. and the name of the VP are taken over from these forms.
So the Rückdeckung rules (`amu_datamatrix` with `RUECKDECK_UK`, `amu_ocr` with `amu_rueckdeckung_ukasse`) are right,
and the 24 stacks with a Rückdeckung for a U-Kasse labelled AMB in Snowflake are label errors (list:
`amb_rueckdeckung_ukasse.csv`; `sst_rules --label-fixes` scores them a second time with the corrected label). Open question: a private pension (Schicht 3, Routing LVB, no bAV) labelled AMB.

**No rule yet:**

| SST | Why |
|---|---|
| AOR | needs a lookup: is an identical Antrag already in the system? |
| AMW | rule struck out by Nina |
| LNS | out of scope for now |

**Left out for now:** stacks that hold AOR (also mixed stacks such as `AOR E00`) are dropped in `sst_rules.py`
(`EXCLUDED_SSTS`): they are neither predicted nor scored. Remove AOR there once the AMA lookup rule exists.
In production these stacks still come in and get another SST until then.

---

## 2. Data Matrix signals (`datamatrix_signals.py`)

Read with zxing on every page of the stack. A stack can hold several Technikblätter: the AXA03 pages are split into
one Technikblatt per run of consecutive PDF pages of the same MID (`tb_count`), and each is checked on its own.

| Signal | Meaning |
|---|---|
| `kzbAV` | from the intact Technikblätter only; field `kzbAV` in the XML of container `0000000103`: `DIREKT` (bAV, AMB) or `RUECKDECK_UK` (Rückdeckung / U-Kasse, AMU) |
| `mandantId` | field `mandantId` in container `0000000103`: `DAEV` or `ALV` |
| `forms` | AXA form numbers from the small `AXA01` codes, pattern `^AXA01(D\d{8})` |
| `tb_status_before_fallback` | Technikblatt status from zxing on the normal image only (used by rules 7 and 9) |
| `tb_status` | the same after the fallback (contrast, sharpen, 2x upscale); kept for comparison |

**Technikblatt status** per Technikblatt (same logic as `tbCheckDocClassForContainer` in `AXATechnikblatt.spl`):

| Status | Condition |
|---|---|
| `intact` | containers `0000000102` and `0000000103` both complete |
| `broken` | a Technikblatt is there (AXA03 chunks or a TB form) but 102 or 103 is incomplete |
| `no_tb` | no AXA03 chunk and no TB form number |
| `unknown` | conflicting chunks inside one Technikblatt or a payload that does not open |

**Stack status:** `broken` if one Technikblatt is broken, `intact` if all are intact, otherwise `unknown`;
without AXA03 chunks `no_tb` or `broken` (TB form only). Several values of a field (two intact Technikblätter) are joined with `|`.

TB form numbers: `D21011325`, `D21011326`, `D21012001`.

---

## 3. OCR signals (`sst_signals.py`)

**Normalisation before matching:** lower case, `ä→a`, `ö→o`, `ü→u`, `ß→ss`, all whitespace collapsed to one space.
The patterns below are written for this normalised text.

**Email page** (`email_page`, listed as `MID:pdf_page` in the column `email_pages`). The selection lives in
`email_pages.py` (`email_kinds`); `sst_signals.py` uses it, and `email_pages.py` also writes it per page with the
reason (`email_page_audit.csv`). It works on the OCR lines of the page. Never an email page: a page without OCR text,
a page with an AXA form or Technikblatt code (AXA01 / AXA03, main and fallback Data Matrix cache), and a page that is
no email and starts with a form title (`antrag auf abschluss eines versicherungsvertrag`, `technikblatt`,
`gesundheitserklarung`, `gesundheitsfragen`, `sepa-lastschriftmandat`, `direktversicherung mit anwendung des`, within
the first 8 lines, checkbox marks before it skipped).

| Kind | When | Selected |
|---|---|---|
| `email` | `absender\s*:\s*.*empfa(?:e)?nger\s*:\|empfangen am\s*:` or at least 3 of `von/from:`, `gesendet/sent:`, `an/to:`, `betreff/subject:` (checked before the form title, so a body line like "Technikblatt anbei" does not hide the email) | yes |
| `letter` | `sehr geehrte` and a closing line, or `sehr geehrte` and a `Betreff:` line in the first 12 lines | yes |
| `continuation` | the next PDF page of the same MID after a selected page whose message is not closed, with evidence: consistent page numbers ("Seite 2 von 3" after "Seite 1 von 3") or the same `Betreff:` line; at most `MAX_CONTINUATION` (2, `--max-continuation`) in a row | yes |
| `continuation_candidate` | as continuation, but without evidence (e.g. a signature and an email disclaimer only) | **no** (audit only) |

Closing (per OCR line): a greeting at the start of a line, also with the name after it
(`(mit) freundliche(n) grüße(n)`, `liebe / beste / herzliche / viele grüße`, `gruß`, `freundlich grüßt`, `mfg`, `vg`,
`lg`), or "Vielen Dank" / "Herzlichen Dank" as a line of their own ("Vielen Dank für Ihre Mühe, …" inside prose is no
closing).

Why so strict: reading more pages made the rules worse. With every page after an open email read as continuation (no
evidence needed), A01 went from 0.722 / 0.830 to 0.708 / 0.810 (recall / precision): attachments such as medical
reports or the Antrag conditions ("nachträglich", "erneut", "fehlende Unterlagen") were read as the email. With the
current selection (rules of 11.12.): A01 0.720 / 0.843, AME 0.570 / 0.849, E00 unchanged. The 5 A01 lost against the older selection had
been found by chance in Antrag form / conditions text that looked like a letter; their real signal is on the email
page but needs reading (e.g. "ich habe eine E-Mail von Ihnen zur Nachbearbeitung nicht finden können").

**Newest message:** the phrases (3.1, 3.2) are searched only on email pages, and only in the text before the first
`\b(?:von|from) ?:`, so older emails in the chain do not count. When the text before it has no greeting and no
closing (`sehr geehrte|hallo|guten (?:tag|morgen)|\bliebe|\bgruss(?:e|en|t)?\b|\b(?:mfg|vg|lg)\b`), it is only a print
header and the newest email starts with that `Von:`: then the text up to the second `Von:` is used. When the newest
message reaches the end of the page, it runs on into the next email pages, up to their first `Von:`. Only the first
message of a MID counts: an older email that starts on a later page is not read (corrected on 28.12.; before, every
email page was read as if it started a new message). Known limit: a newest message without greeting and closing is
taken for a print header, and then the older email below it is read.

`email_header` (`absender ?:.*empfa(?:e)?nger ?:`) is still counted, for rule 8.

### 3.1 E00: reminder phrases

| Signal | Pattern | In `e00_phrase` |
|---|---|---|
| `rem_erinner` | `erinner` | yes |
| `rem_bearbeitungsstand` | `bearbeitungsstand` | yes |
| `rem_keine_police` | `keine police\|fehlt (?:uns )?noch (?:wie vor )?die police\|bereits policiert` | yes |
| `rem_keine_rueckmeldung` | `keine ru(?:e)?ckmeldung` | yes |
| `rem_noch_mal` | `noch ?mal` | no |
| `rem_erneut` | `erneut` | no |
| `rem_nicht_auffindbar` | `nicht auffindbar` | no |
| `rem_wann_wird` | `wann wird` | no |
| `rem_sachstand` | `sachstand` | no |
| `rem_bereits_gesendet` | `bereits .{0,40}(?:zugesandt\|ubersandt\|ubermittelt\|gesendet\|eingereicht\|zugestellt)` | no |

Alone (no other `e00_phrase` signal): `rem_erinner` 2068 of 2187 E00 (95 %), `rem_bearbeitungsstand` 33 of 48 (69 %), `rem_keine_police` 29 of 42 (69 %), `rem_keine_rueckmeldung` 5 of 8. The business struck "Bearbeitungsstand" / "Police fehlt noch" as examples (E00 needs the AMA lookup); they stay: without them about 62 E00 become wrong.

### 3.2 A01: supplement phrases

| Signal | Pattern | In `a01_phrase` |
|---|---|---|
| `sup_erganzend` | `erganz(?:ende\|ten) (?:angaben\|unterlage)` | yes |
| `sup_fehlend` | `(?:noch )?fehlende(?:n)? (?:unterlagen\|dokumente\|technikbl\|seite\|unterschrift)\|noch fehlend` | yes |
| `sup_weitere_unterlagen` | `(?:weitere\|angeforderten\|benotigten) (?:unterlagen\|dokumente)` | no, since 26.12. (below) |
| `sup_nachtraglich` | `nachtraglich`, or `nachgereicht` / `nachreich` without `wird` / `werde(n)` before it in the same sentence or directly after it (full pattern in `sst_signals.py`) | yes |
| `sup_erganzt` | `\berganzt\b` | no, since 26.12. (below) |
| `sup_wie_gewunscht` | `wie (?:von ihnen )?(?:gewunscht\|angefordert)` | no, since 26.12. (below) |
| `nachbearbeitung_reply` | `antragsbearbeitung an vm\|nachbearbeitung zu einem von ihnen eingereichten`, on the **whole** email page (the AXA Nachbearbeitung is quoted) | yes |
| `sup_veranlassung` | `weitere veranlassung` | no: also usual when a new Antrag is sent |
| `sup_nachbearbeitung` | `nachbearbeitung` | no |

**With an Antrag form in the stack** (`antrag_form_text`, since 28.12., `is_supplement` in `sst_rules.py`): a phrase such
as "anbei die fehlenden Unterlagen" is A01 only when an AXA Nachbearbeitung is quoted. Otherwise the next rules decide.
In the emails read, AXA had not yet taken the Antrag into work (incomplete, Technikblatt or signature missing), and the
stack now holds the complete Antrag. Our own condition from the data, not yet confirmed by the business:

| Decisions of `a01_phrase` before the condition (and before the correction of the newest message) | A01 | AMD / AME | E00 | A00 (old batch) |
|---|---|---|---|---|
| no Antrag form | 246 | 15 | 5 | 1 |
| Antrag form and quoted Nachbearbeitung | 38 | 16 | 13 | 2 |
| **Antrag form, no Nachbearbeitung (no longer A01)** | 23 | 23 | 5 | 29 |

Measured again after the correction of the newest message (section 3): the condition still gives +19 A00 (old batch), +6
AMD and +6 AME against −21 A01, so it stays. Known limit: `antrag_form_text` also matches the form title in an email text.

Decisions of `a01_phrase` where the signal was the only one (measured before the change of 26.12.):

| Signal | A01 right | Other SST wrong (new batch) | A00 wrong (old batch) | |
|---|---|---|---|---|
| `nachbearbeitung_reply` | 198 | 39 | 2 | kept |
| `sup_fehlend` | 60 | 14 | 18 | kept |
| `sup_erganzend` | 5 | 3 | 1 | kept |
| `sup_nachtraglich` | 20 | 26 | 12 | kept, but no longer for an announcement ("wird nachgereicht" in a new Antrag); the business named "nachgereicht" as an A01 example |
| `sup_weitere_unterlagen` | 15 | 22 | 13 | left out |
| `sup_wie_gewunscht` | 5 | 11 | 15 | left out |
| `sup_erganzt` | 2 | 13 | 5 | left out |

**"Neuantrag" in the email subject: tested on 30.12., not used.** Idea: a stack that a rule makes A01 is a new application
when the subject of its first email says "Neuantrag". Stacks with an A01 rule and such a subject (new batch):

| Rule | A01 | AMD / AME | E00 | Right now | Right if the A01 rules are skipped |
|---|---|---|---|---|---|
| `a01_no_axa_form` | 38 | 18 | 1 | 38 | 18 |
| `a01_phrase` | 1 | 2 | 0 | 1 | 2 |
| **Total (60 stacks)** | **39** | **20** | **1** | **39** | **20** |

- Skipping A01 (rule 9 or `none` then decides) makes 20 stacks right and 39 wrong: 19 worse.
- Straight to A00 makes none of them right: the new batch has no A00.
- Old batch: no effect. The 2 A00 that `a01_phrase` gets wrong have another subject.
- Replies (`AW:` / `RE:`) are counted apart: 1 A01 and 1 E00, both `a01_no_axa_form`.
- "liegt bereits vor" is no signal either (not measured): in one email read, "bereits vor" was in the subject and the
  text sent a new Antrag.

### 3.3 AMU: Unterstützungskasse (whole page)

In `amu_ocr` (Maral: a Rückdeckung for a U-Kasse is always AMU): `amu_rueckdeckung_ukasse` = `ruckdeckungsversicherung der .{0,40}unterstu(?:e)?tzungskasse` (Antrag title, any U-Kasse, e.g. u.di). New batch: AMU 41 %, AMB 1.1 % (24 stacks labelled AMB, 18 of them with `kzbAV = RUECKDECK_UK`: question to Nina).

| Signal | Pattern | In `amu_ocr` |
|---|---|---|
| `dfw_unterstuetzungskasse` | `durchf\w{0,2}hrungsweg ?: ?unterstu(?:e)?tzungskasse` | yes |
| `vn_unterstuetzungskasse` | `unterstu(?:e)?tzungskasse axa e\. ?v` | yes |
| `any_unterstuetzungskasse` | `unterstu(?:e)?tzungskasse` | no |

### 3.4 AMB: bAV (whole page)

| Signal | Pattern | Where it is printed | In `amb_ocr` |
|---|---|---|---|
| `routing_bav` | `routing ?: ?bav\b` | Technikblatt text page | yes |
| `dfw_direktversicherung` | `durchf\w{0,2}hrungsweg ?: ?direktversicherung` (OCR reads ü also as o) | Technikblatt text page | yes |
| `bav_form_direktversicherung` | `direktversicherung mit anwendung des` | title of the bAV Antrag form | yes |
| `bav_als_direktversicherung` | `\bals ?direktversicherung` | title of the newer bAV Antrag form ("bAV easyInvest als Direktversicherung"), marked by the business | no: measure first |
| `bav_estg_100` | `(?<!\d)1[0o]{2} ?estg` (OCR drops spaces and §, reads 100 as 1oo) | bAV Antrag form | yes |
| `bav_estg_3_63` | `(?<!\d)3 ?nr\.? ?63 ?estg` | anywhere (form, Merkblatt, email) | no: anywhere it made 265 E00/AME/A01 AMB |
| `bav_title_3_63` | `direktversicherung.{0,30}3 ?nr\.? ?63 ?estg` | title of the bAV Antrag form, with or without "als" ("bAV easyInvest als Direktversicherung nach § 3 Nr. 63 EStG", "Relax Rente Comfort / Direktversicherung nach § 3 Nr. 63 EStG", "Direktversicherung mit Anwendung des § 3 Nr. 63 EStG"); product name left out, the same product is also a Rückdeckung (AMU). New batch: AMB 2006, AMU 27, A01 8, AME 8, AMD 5, E00 4 stacks | yes |
| `bav_entgeltumwandlung` | `entgeltumwandlung` | bAV forms | no |
| `finanzierung_ag` | `finanzierungsart ?: ?ag\b` | Technikblatt text page | no |

The field labels (`Routing:`, `Durchführungsweg:`) are printed on every standard Technikblatt, so a pattern always
needs the value. `§` is often read as `$` or `S` by the OCR.

### 3.5 AMD: DÄV (rules 7 and 9, AMD or AME)

DÄV = `mandantId` from the Data Matrix when it was read; otherwise, unless the printed Technikblatt says `Gesellschaft: AXA` (`gesellschaft_axa`, `gesellschaft ?: ?axa\b`: then never DÄV; DÄV from OCR with a broken / missing TB: AMD 0 of 135 have it, AME 38, AMB 76), one of these OCR signals:

| Signal | Pattern | Used |
|---|---|---|
| `daev_name` | `deutsche a(?:e)?rzteversicherung` | yes |
| `daev_gesellschaft` | `gesellschaft ?: ?da(?:e)?v\b` | yes |
| `daev_sender` | `absender ?:[^:]{0,150}(?:a(?:e)?rzte-?finanz\|a(?:e)?rzteversicherung\|apo-?finanz)` | yes |
| `daev_vertrieb` | `deutsche a(?:e)?rzte ?finanz\|a(?:e)?rzte-finanz\|apo ?-?finanz\|a(?:e)?rzteversicherung\.de` | no |

`daev_sender` looks only at the email sender (`[^:]` stops at `Empfaenger:`). "DBV" does not match any DÄV pattern.

### 3.6 Measured only

| Signal | Pattern | SST |
|---|---|---|
| `quoted_chain` | `\b(?:von\|from) ?:.*\b(?:gesendet\|sent) ?:` (every page) | E00 |

---

## 4. Why some signals are not in the rules

Every signal in a rule is close to 0 % on the A00 stacks of the old batch; the A00 that are still hit are in section 5.
The A01 signals left out on 26.12. are in section 3.2.

| Signal | In its own SST | In A00 (old batch) | Reason |
|---|---|---|---|
| `daev_vertrieb` | AMD 99 % | 51–80 % | part of the list of AXA group companies printed on AXA forms |
| `any_unterstuetzungskasse` | AMU 97 %, AMB 60 % | up to 27 % | the word appears in standard form texts |
| `bav_entgeltumwandlung` | – | 0.5–1.2 % | ~600 false AMB per year in production |
| `sup_nachbearbeitung` | A01 36 % | 0.8–6 % | also in E00 and AOR; precision ~25 % |
| "Neuantrag" in the subject (against A01) | – | – | tested 30.12.: 39 of the 60 stacks are A01 (section 3.2) |
| `quoted_chain` | E00 12.6 % | 12–29 % | more frequent in A00 than in E00 |
| `rem_noch_mal`, `rem_erneut`, `rem_nicht_auffindbar`, `rem_wann_wird`, `rem_sachstand`, `rem_bereits_gesendet` | E00 ≤ 9 % | ≤ 1.2 % | add almost nothing to `rem_erinner` |
| `finanzierung_ag` | – | – | confirmation only |

---

## 5. Results

### New batch `antrag_life_special_SST` (12,522 stacks, 10,035 without AOR)

Final result (rules + LLM fallback), AOR left out, 28.12.2026: 7,773 of 10,035 stacks right (77.5 %); rules only 7,734
(77.1 %).

| SST | Stacks | Predicted | Correct | Recall | Precision | Rules only (recall / precision) |
|---|---|---|---|---|---|---|
| AMB | 2,194 | 2,196 | 2,158 | 0.984 | 0.983 | 0.984 / 0.983 |
| AMU | 105 | 128 | 93 | 0.886 | 0.727 | 0.886 / 0.727 |
| E00 | 2,714 | 2,487 | 2,355 | 0.868 | 0.947 | 0.867 / 0.947 |
| A01 | 1,200 | 982 | 874 | 0.728 | 0.890 | 0.693 / 0.889 |
| AMD | 1,286 | 942 | 817 | 0.635 | 0.867 | 0.635 / 0.858 |
| AME | 2,486 | 1,719 | 1,476 | 0.594 | 0.859 | 0.595 / 0.842 |
| AMW | 47 | 0 | 0 | 0 | – | 0 / – |

AMU precision and AMB recall are lower than real: 24 Rückdeckungen for a U-Kasse are labelled AMB, the business says
always AMU (`sst_rules --label-fixes label_fixes.csv` scores them a second time with the corrected label).
Precision on this batch is higher than in production, because the batch has no A00 stacks. The table adds up to 10,032
stacks: the other 3 have several special SSTs (`multi`) and always count as wrong.

How the main changes moved the scores (recall / precision):

| Step | AMB | AMU | AMD | AME | A01 | E00 |
|---|---|---|---|---|---|---|
| Start (AOR still scored) | 0.935 / 0.982 | 0.857 / 0.732 | 0.593 / 0.566 | 0.486 / 0.584 | 0.725 / 0.590 | 0.858 / 0.868 |
| AOR left out, Data Matrix first, OCR bAV before phrases | 0.984 / 0.887 | 0.886 / 0.727 | 0.606 / 0.838 | 0.516 / 0.858 | – | – |
| § 3 Nr. 63 only in the form title, broken TB + DÄV first | 0.948 / 0.983 | 0.867 / 0.722 | 0.631 / 0.755 | 0.533 / 0.860 | 0.751 / 0.758 | 0.868 / 0.946 |
| Antrag title tolerant (`antrag ?auf ?abschluss`) | 0.948 / 0.983 | 0.867 / 0.722 | 0.640 / 0.753 | 0.566 / 0.847 | 0.722 / 0.830 | 0.868 / 0.946 |
| Email pages from `email_pages.py` (11.12.) | 0.948 / 0.983 | 0.867 / 0.722 | 0.640 / 0.753 | 0.570 / 0.849 | 0.720 / 0.843 | 0.867 / 0.946 |
| Order after the business answers of 17.12. | 0.984 / 0.983 | 0.886 / 0.727 | 0.620 / 0.862 | 0.582 / 0.849 | 0.724 / 0.822 | 0.871 / 0.943 |
| Three weak A01 signals left out (26.12.) | 0.984 / 0.983 | 0.886 / 0.727 | 0.625 / 0.858 | 0.591 / 0.849 | 0.717 / 0.858 | 0.871 / 0.943 |
| Announced "wird nachgereicht" no longer A01 (26.12.) | 0.984 / 0.983 | 0.886 / 0.727 | 0.628 / 0.858 | 0.592 / 0.849 | 0.714 / 0.867 | 0.871 / 0.943 |
| Antrag form without Nachbearbeitung no longer A01 (28.12.) | 0.984 / 0.983 | 0.886 / 0.727 | 0.633 / 0.858 | 0.595 / 0.844 | 0.695 / 0.890 | 0.871 / 0.943 |
| Older emails on later pages no longer read (28.12.) | 0.984 / 0.983 | 0.886 / 0.727 | 0.635 / 0.858 | 0.595 / 0.842 | 0.693 / 0.889 | 0.867 / 0.947 |
| LLM fallback for rule 9 without an Antrag form (28.12., now) | 0.984 / 0.983 | 0.886 / 0.727 | 0.635 / 0.867 | 0.594 / 0.859 | 0.728 / 0.890 | 0.868 / 0.947 |

The remaining 2,262 errors:

| Error | Stacks | Share |
|---|---|---|
| AMD / AME predicted as A00 (we see no broken or missing Technikblatt) | 1,190 | 53 % |
| A01 / E00 predicted as A00 | 350 | 15 % |
| A01 / E00 predicted as AMD / AME | 246 | 11 % |
| other | 476 | 21 % |

### Old batch `antrag_life_A00_G07_MAD` (6,393 A00 stacks)

A00 predicted as another SST:

| Rule | Rules of 17.12. | Three A01 signals left out (26.12.) | "wird nachgereicht" (26.12.) | Antrag form without Nachbearbeitung (28.12.) | Final: older emails on later pages not read (28.12.) |
|---|---|---|---|---|---|
| `tb_broken_or_missing` | 74 | 74 | 74 | 75 | 75 |
| `e00_phrase` | 73 | 73 | 73 | 73 | 66 |
| `a01_phrase` | 70 | 36 | 32 | 3 | 2 |
| `amd_broken_daev` | 9 | 9 | 9 | 10 | 10 |
| `amb_ocr` | 1 | 1 | 1 | 1 | 1 |
| **Total** | **227 (3.6 %)** | **193 (3.0 %)** | **189 (3.0 %)** | **162 (2.5 %)** | **154 (2.4 %)** |

6,239 of 6,393 stacks stay A00 (recall 0.976). These are the rules; the LLM fallback asks only 1 stack of this batch, an
A00 that rule 9 already has wrong.

---

## 6. Main error sources

| # | Error | Effect | Open with |
|---|---|---|---|
| 1 | AOR has no rule | left out of the scores (2,487 stacks); in production they still get another SST | lookup in AMA |
| 2 | AME / AMD with a readable Technikblatt | 413 AMD and 777 AME become A00 (business: about half of all AME and a quarter of AMD have an intact Data Matrix). Reasons: "TB kaputt trotz Analyse"; for DÄV also "Antrag nicht unterschrieben". Other reasons (Ausweis, address) depend on the product and are no general AME / AMD rule. Many AMD have the reason in the comment field (`AD_DOCUMENT.REMARK`, analysis only, not an input); for 664 AMD in Snowflake it is empty | business: AMD / AME or A00 when we can read the Technikblatt completely? (section 8) |
| 3 | Intent of the email | E00 / A01 found on the email page (98-99 % of the missed ones have one), but the text is not understood by regex (reply to a Nachbearbeitung, "wird nachgereicht" in a Neuantrag, E00 without reminder words) | LLM only for rule 9 without an Antrag form (section 7); E00 needs the AMA lookup |
| 4 | `a01_no_axa_form` is a guess | 0.91 precision on the new batch (553 of 607), no A00 wrong in the old batch; our own rule, not from the business. Of its 26 wrong AMD / AME, 18 have "Neuantrag" in the subject, but so have 38 right A01 (section 3.2) | Nina: does A01 come without an Antrag form? |
| 5 | Label noise | 24 Rückdeckungen labelled AMB (business: AMU); a private pension (Schicht 3) labelled AMB; AME with a bAV form | Nina / Manuela |
| 6 | DÄV OCR signals outside DÄV | `daev_name` also in broker email signatures ("Finanzberater für die apoBank und die Deutsche Ärzteversicherung") and AXA group company lists | partly fixed: `Gesellschaft: AXA` on the printed TB means not DÄV |
| 7 | Internal AXA forward | the newest message is a short note of an AXA employee ("bitte dokumentieren", "erinnert"); the intent is in the forwarded broker email; about 15 stacks | business: does the forwarded email decide? |
| 8 | Inconsistent E00 / A01 labels | reply to a Nachbearbeitung: A01 234, E00 61; signed original after EES: A01 31, E00 15; status question with forwarded documents labelled A01 | business: newest email or documents in the stack? |

---

## 7. LLM fallback for the intent of the email (`llm_fallback/llm_intent.py`)

**Decision (28.12.2026): used only for rule 9 (`tb_broken_or_missing`) without an Antrag form title in the OCR.** In this
group 58 of 84 stacks of the new batch are A01, and only 1 A00 of the old batch is in it. Result with the prompt of
28.12. (`gpt-4o-2024-08-06`), all 84 answered:

| True SST | Asked | LLM: A01 | LLM: E00 | AMD / AME kept |
|---|---|---|---|---|
| A01 | 58 | **42** | 0 | 16 |
| AME | 14 | 3 | 1 | 10 |
| AMD | 7 | 0 | 0 | 7 |
| E00 | 3 | 1 | 1 | 1 |
| AMB, AMW | 2 | 0 | 0 | 2 |

43 stacks corrected, 4 right AME lost. The group was chosen on this batch, so the gain on new data can be smaller. Without
SecureGPT these stacks keep AMD / AME.

**Not used for the other groups.** Measured before (the prompt of 28.12. was not tested on them):

| Stacks asked | Prompt | New batch | Old batch (A00) |
|---|---|---|---|
| `tb_broken_or_missing` | v5 | 1,068 of 1,839 answered: 64 corrected (58 A01, 6 E00), 44 right ones lost (36 AME, 8 AMD) | not run |
| `none` + `a01_no_axa_form` | v5 | 1,739 of 2,078 answered: A01 +50, E00 +40, almost all from `none`; `a01_no_axa_form` between −12 and +7 | `none`: 9 of 178 wrong (5.1 %) |
| `none` | new `A00.md` | the 283 A01 / E00 with a v5 answer: 96 corrected (61 of 103 A01, 35 of 180 E00) | 11 of 171 wrong (6.4 %) |
| `e00_phrase` + `a01_phrase` | new `A00.md` | sample of 292 (all 52 A01 / E00 mix-ups, 120 right ones per rule), 247 answered: A01 +1, E00 +1 | none of the 109 wrong A00 corrected |

- **`a01_phrase` alone** (new `A00.md`, before the condition of 28.12.): `new_application` for 20 of the 32 wrong A00, 18 of
  44 AMD / AME and 22 of 260 A01 (stacks in this LLM result; the rule itself had 307 A01 and 54 AMD / AME, section 3.2).
  The condition with the Antrag form does the same without an LLM: 29 of 32 A00, 23
  AMD / AME, 23 A01. Half of the wrong A00 that the LLM called `supplement` have only one email page to read.
- **`none`:** 6,149 of the 6,200 A00 stacks with `none` in the old batch have an email page. At 6.4 % about 390 of them
  become wrong, against about 100 corrected stacks in the whole new batch. The old batch is only about one eighth of
  the A00 in production.
- **Phrases:** the LLM corrects about as many mix-ups as it creates. `new_application` cannot be used as A00 either: it
  is the answer for 38 of the 109 wrong A00, but also for 91 of 116 E00 (a reminder often holds the Antrag again).
- **A01 stacks with "Neuantrag" in the subject** (60, section 3.2): not tested with the LLM. At most 20 of 10,035 stacks
  could become right, and 39 right A01 are at risk, because their subject also says "Neuantrag". Adding an A01 rule to
  `FALLBACK_RULES` alone would not help: `new_application` keeps the SST of the rules, so the stack stays A01.
- **Limit of the text:** E00 is decided with the lookup in AMA, which the LLM does not see.

How it works:

| | |
|---|---|
| Which stacks | from `sst_rules/stack_sst.csv`: an email page (`email_pages` of `stack_signals.csv`) **and** a rule in `FALLBACK_RULES` (`tb_broken_or_missing`) **and** `antrag_form_text` = 0 |
| Input (text only) | two Technikblatt facts (status before the fallback, AXA form code read yes / no); the OCR text of the selected email pages (at most 4, 5,000 characters each); the first line of the other pages (at most 80), to see an enclosed Antrag form |
| Prompt | `post_processing/prompts/common.md`, `E00.md`, `A01.md`, `A00.md` joined in this order (`PROMPT_FILES`); `<!-- -->` comments are removed. The examples are invented (the files are in git) |
| Answer | `llm_fallback/response_model.py`: `{"intent": "reminder \| supplement \| new_application \| other \| unclear", "evidence": "<quote>"}`, pydantic with `extra="forbid"`, `strict=True`; reminder and supplement need a quote; one retry when the schema does not match |
| Quote check | the quote must be found in the email text (letters and digits only, so OCR spacing does not matter, at least 10 characters); otherwise no decision |
| Decision | reminder → E00 (rule `llm_e00`), supplement → A01 (rule `llm_a01`) replace the SST of the rules; new_application / other / unclear / no quote → the SST of the rules stays |
| SecureGPT | `llm_fallback/securegpt_client.py` (`axallm` 0.11.1, from the Ausweis extraction; text here, page images only for the signature check of section 8): model fixed in the code (`MODEL`, now `gpt-4o-2024-08-06`), `temperature=0.0`, `seed=42`, retries for temporary errors. Each call is a new chat (`remember_chat_history=False`), so no stack sees the text of another stack. The answer comes as `IntentResponse` (`response_model`) |
| Cache | `classification_output/llm_intent.jsonl`, key = stack, prompt version (hash of model and prompt) and input hash; a changed prompt or input is asked again, errors are asked again in the next run |
| Output | `results/<batch>/llm_intent/`: `llm_intent.csv` (`stack_id`, `true_sst`, `rule`, `intent`, `evidence`, `evidence_found`, `decision`, `error`), `stack_sst_final.csv` (rules + LLM, same columns as `stack_sst.csv`) and `sst_scores.json` |
| Data | the emails hold personal data: SecureGPT only; `llm_inputs_sample.txt` (dry run), `llm_intent.csv` and the cache stay in the batch folder |

Not planned: training the PnC model on LLM-labelled email pages. The email pages are already found, the model does not
decide the SST, LLM labels would be learnt with their errors and scored against themselves, and the rare new class
could hurt A00 / G07 / MAD.

---

## 8. AMD / AME with a readable Technikblatt

**"TB kaputt trotz Analyse":** 148 AMD have this remark (or "nicht reparierbar") in Snowflake. For 91 of them we read
containers 102 and 103 completely, all without the fallback and 90 of them with only one Technikblatt in the stack.
In our data they look like A00, so no rule can find them. The remark is written by the clerk and is no input.

**An unread second Technikblatt is not the reason:** a page with a Technikblatt form code but no AXA03 chunk is a normal
part of a Technikblatt. Of the stacks with rule `none` and an intact Technikblatt it is in 399 of 412 AMD, 737 of 775
AME and 6,210 of 6,230 A00. Such a page must not count as an incomplete Technikblatt.

**Signature check for DÄV (`signature/signature_check.py`): tested, not in the final path.** The business says a DÄV
Antrag without a signature is AMD.

How the test works (run: `README.md`, "Experiment – signature check for DÄV"):

| | |
|---|---|
| Stacks | DÄV stacks where no rule fired (`signature_check/daev_intact_stacks.csv`): new batch 396 (true SST AMD; 395 with an intact Technikblatt, the other 1 probably `unknown`), old batch 399 (A00). 50 per batch drawn (seed 13) |
| Signature pages | OCR text with "Unterschrift" and "Datum" or "Ort"; found in 385 of 396 AMD and 399 of 399 A00 stacks. At most 4 per stack, the pages with the most "Unterschrift" first |
| Input | the page image (`normalize_page_image`: short side at least 1,024 px, long side at most 2,400 px, JPEG), `image_detail="high"`; prompt `prompts/signature.md` |
| Answer | per signature field: `label` (printed label, no names), `role` (versicherungsnehmer, versicherte_person, beitragszahler, kontoinhaber, vermittler, other), `signed` (yes / no / unclear), `electronic`, `date` (filled / empty / no_field); `signature/response_model.py` |
| Check | Maral compared the answers with the pages by hand (A00 and AMD): the fields and `signed` were read correctly. The result below is no reading error of the LLM |
| Output | `signature_check/signature_fields.csv` (one row per field, `page` as `MID:pdf_page`); cache `classification_output/signature_llm.jsonl` |

Per stack two measures are used: **no field of a role signed** (`none_yes`) and **at least one field of a role not
signed** (`any_no`). The second is usual in normal stacks (copies, the customer copy, the proposal), so only the first
can mean "not signed".

| Test | Result |
|---|---|
| AMD with an intact Technikblatt and a signature remark | 19 of about 396 (21 AMD in all of Snowflake; at least, because many AMD have no remark); one was in the test and was read correctly (VN and Vermittler not signed) |
| 50 AMD against 50 A00 (DÄV, intact, at most 4 pages), VN or Vermittler unsigned in the whole stack (`none_yes`) | 2 of 50 AMD, 2 of 50 A00; Versicherungsnehmer alone: 1 of 50 AMD, 1 of 50 A00 |
| some fields signed, some not ("unclear") | 11 of 50 AMD, 16 of 50 A00: usual in normal stacks; Versicherungsnehmer with at least one unsigned field (`any_no`): 7 of 50 AMD, 17 of 50 A00 |
| stacks with more than 4 signature pages | 135 of 385 AMD, 192 of 399 A00: the limit of 4 is too low for a decision per stack |

The gain is small (19 known stacks, about 1.5 points of AMD recall) and the test does not separate AMD from A00.
In the Snowflake remarks of these AMD, `tb_broken` ("TB kaputt", "trotz Analyse", Data Matrix) is far more frequent
than a signature remark (203 of 428 rows, 47 %; one stack can have several rows). So the most frequent known reason is the
Technikblatt as AXA reads it, not the signature.

Known limits of the prompt: one role per field (a joint field "Versicherungsnehmer / versicherte Person" gets one of
them), and a date field shared by two signature fields counts only for the field next to it (the other gets
`no_field`); `signed` is not affected. A revised prompt (list of roles, shared date field, `date` = unclear, stricter
rule for an electronic signature) was written but not tested, because the test already showed no difference.

---

## 9. Open questions for the business

Prepared for the email to Nina and Manuela (30.12.2026, with example stacks); no answers yet:

1. **AMD / AME with a readable Technikblatt:** does a stack stay AMD / AME when our system can read the Technikblatt
   completely, or can it run as A00? If it stays: how do the clerks see it? (section 8)
2. **Missing documents, A00 or A01:** "anbei die fehlenden Unterlagen" is A00 in some stacks and A01 in others, also when
   an Antrag form is in the stack. Our guess: A00 when AXA has not yet taken the Antrag into work, A01 when AXA already
   has it. (`is_supplement`, section 3.2)
3. **Reminder, A00 or E00:** why are some stacks with "Erinnerung" / "erinnern" in the email A00? And are the E00 without
   any reminder in the text visible only in AMA?
4. **AMB or AMU:** 24 Rückdeckungen for a U-Kasse are labelled AMB. By the rule of the business they are AMU: label
   errors? (section 1)

Not in the email:

5. `a01_no_axa_form`: is an email with single documents and without an Antrag form usually A01? Why are 38 stacks with
   "Neuantrag" in the subject and no AXA Antrag form A01? (section 3.2)
6. Is the class after the Analyse (still 40) available in production?
7. Lookup in AMA for E00, AOR, AME and AMD: when is it available?

**Still to do:**

1. A check on a fresh batch (all SSTs in the production mix, other dates), run once without changing the rules. The
   rules and the LLM group were chosen on the two batches above, so new data can give lower scores.
2. **Human review with a threshold** (proposal of 31.12.2026, not built). The rules give no probability, so the
   confidence of a decision would be:
   - the **precision of the rule** that decided (per rule and predicted SST), measured on a mix like production (both
     batches weighted by the real SST frequencies, better a fresh batch). On the new batch alone precision is too high,
     because it has no A00 stacks;
   - lowered by **signs of doubt** in the stack: DÄV only from OCR (no `mandantId`), `tb_status` = `unknown`, E00 and A01
     phrases together, an Antrag form together with an A01 phrase, `a01_no_axa_form` (a guess), the LLM disagreeing
     with the rule.

   Decisions below the threshold go to a clerk. The threshold is chosen with the business from the review capacity:
   for each threshold, the share of stacks sent to review against the precision of the automatic rest. The PnC
   pipeline routes pages with a threshold in the same way.

   Limit: a threshold only catches wrong decisions of a rule. The largest error group (about 1,190 AMD / AME predicted
   as A00, section 5) ends with `none`, where no rule fired and no sign is seen; these would only reach review if every
   A00 did. That group still needs the answer of the business (section 9, question 1).
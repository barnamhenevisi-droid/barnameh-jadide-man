# Life MasterIndex Mapping

Maps a MasterIndex file (which MID holds which stack and document) to the final
Analyse-DB page labels in Snowflake (`<SCHEMA>.PROC_LIFE_FINAL_PAGE_LABELS`).
The result is one row per page with its class and its page number inside its
MasterIndex PDF. The classification pipeline reads its labels from here.

## Scripts

| Script | What it does |
|--------|--------------|
| `00_map_mid_to_adb.py` | The mapping itself |
| `run_life_data_pipeline.py` | Builds the Analyse-DB tables, then runs the mapping; stops on the first failure |

## Input

The MasterIndex file (CSV or Excel) needs these columns:
`StackID, DocID, SubDocId, SST, MasterindexID`. Separator and encoding are
detected automatically.

## Rules

### Page class

TB0 is not detected with OCR. A page is labelled `TB0` when its `sfdoc_class`
contains "Technikblatt"; otherwise it keeps the SST of its document.

### Document check

Every document gets a `mapping_status`. The first rule that applies wins:

| Status | Meaning |
|--------|---------|
| `NO_ANALYSE_DB_PAGES` | The document is not in Analyse-DB |
| `MISSING_SST` | The document has no SST |
| `DOCUMENT_MULTIPLE_SST` | The document has more than one SST |
| `SST_MISMATCH` | The SST in Analyse-DB differs from the SST in the MasterIndex file |
| `AMBIGUOUS_PROCESS_ID` | The document key matches more than one `process_id` |
| `DUPLICATE_IMAGE_ID` | An `image_id` appears twice in the document |
| `OK` | Usable |

Only `OK` documents produce page rows. `is_training_eligible` also requires a
GOLD or SILVER label.

### Page number inside the MasterIndex PDF

**Document order.** The documents of one MID are put in order first.
Snowflake returns rows without `ORDER BY`, in chunks, so `delivery_row` (the
order the rows arrived in) is not reliable across chunk borders.

| `doc_order_source` | When | Order |
|--------------------|------|-------|
| `DELIVERY_MIN` | No document of the MID is split in the delivery | By the first delivered row of each document |
| `ADJACENCY` | A document arrives split around another one (e.g. TB, A00, TB) | If the last page of X is delivered directly before the first page of Y, X comes before Y |
| `SPLIT_NO_CHAIN` | Split, but those links do not chain every document | Falls back to `DELIVERY_MIN` |

**Position.** `pdf_page_source` says where the page number comes from:

- `ARITHMETIC`: a document starts right after all pages of the documents
  before it in the MID, and `seqno` gives the position inside the document.
  Used when the MID is not rendered.
- `INVENTORY`: the MID is rendered, so the positions come from
  `page_inventory.parquet` and are given to the label rows in the order above.

**Foreign pages.** A MasterIndex PDF can hold a page that belongs to another MID
of the same stack, because the page was never physically detached. It can sit
anywhere in the PDF. It is found because the same image also appears under that
other MID, with the same `image_sha256`. Blank and very small pages are not
used for this, because they look the same in every PDF.

`mid_alignment_status` says what happened per MID:

| Status | Meaning |
|--------|---------|
| `NOT_RENDERED` | No rendered pages; `ARITHMETIC` is used |
| `ALIGNED` | Rendered pages = label rows |
| `RESOLVED_FOREIGN` | More rendered pages; removing the foreign pages makes them equal |
| `UNRESOLVED_MISSING_IMAGES` | Fewer rendered pages than label rows |
| `UNRESOLVED_NO_HASH_MATCH` | More rendered pages, but no foreign page was found |
| `UNRESOLVED_COUNT_MISMATCH` | Foreign pages were found, but the counts still differ |
| `UNRESOLVED_AMBIGUOUS_ORDER` | A computed page number is missing or repeated |

`UNRESOLVED_*` rows keep the `ARITHMETIC` page number and must not be used for
training.

## Running

Run everything from the repository root.

```bash
pixi run -e dev python packages/life-docai-analytics/life_docai_analytics_antrag/datasets/mapping/00_map_mid_to_adb.py --schema D131_D2D --batch-id <batch_id>
```

`--batch-id` decides the output folder and the page inventory that is read
(`aws_download_ingestion/output/<batch_id>/page_inventory.parquet`). Without an
inventory every page number is `ARITHMETIC`. Optional: `--mapping-file`,
`--inventory`, `--no-inventory`.

If the Analyse-DB tables have changed, build them first, then run the mapping.
`run_life_data_pipeline.py` does both in one go:

```bash
pixi run -e dev python packages/life-docai-analytics/life_docai_analytics_antrag/datasets/mapping/run_life_data_pipeline.py D131_D2D --batch-id <batch_id>
```

It runs `run_pipeline.py` from the same folder, then the mapping with the same
`--batch-id`. Optional: `--mapping-file` (passed to the mapping),
`--skip-analyse-db` (mapping only), `--yes` (no prompt).

## Publishing

Read the summary first. Then publish the usable documents of one batch to
`<SCHEMA>.PROC_LIFE_MID_ADB`:

```bash
pixi run -e dev python packages/life-docai-analytics/life_docai_analytics_antrag/datasets/mapping/00_map_mid_to_adb.py --schema D131_D2D --batch-id <batch_id> --publish-snowflake
```

This replaces the whole table, so it then holds only this batch.

## Outputs (`output/<batch_id>/`)

| File | Content |
|------|---------|
| `life_mid_documents.csv` / `.parquet` | One row per mapped document with its `mapping_status` |
| `life_mid_pages.csv` / `.parquet` | One row per page of the usable documents |
| `life_mid_summary.csv` | Documents, MIDs, stacks and pages per `mapping_status` |

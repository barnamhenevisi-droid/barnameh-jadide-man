# Page Classification and Document Segmentation

This pipeline classifies the pages of Life Antrag stacks. It takes an incoming
stack of scanned pages, in its original order, and for every page predicts:

- its class: `A00`, `G07`, `MAD`, `TB0` (Technikblatt pages inside `A00` documents) or `OTHER` (pages that are none of these, e.g. Bestand documents), and
- whether a new document starts on that page.

From these two predictions the stack is split into its documents.

## How it works

The pipeline has two stages, following the PnC architecture.

- **Stage 1: page model.** 
- **Stage 2: sequence model.**


## Structure

```
classification/
├── training/
│   ├── config.py       paths, classes, model locations
│   ├── data.py         building the stacks, labels and train/val/test splits
│   ├── models.py       page model and sequence model
│   ├── ocr.py          OCR of the page images
│   ├── storage.py      on-disk storage of image vectors and page features
│   ├── workflows.py    the individual steps
│   ├── evaluation.py   metrics
│   ├── page_review.py  HTML page for reviewing page classes by hand (writes page_review.csv)
│   └── main.py         command-line entry point
├── gwg/                optional: finding GWG identification pages from the OCR text
├── post_processing/    SST assignment for special Antrag SSTs on top of the model
├── output/             intermediate files and model checkpoints, per batch
└── results/            metrics and predictions, per batch
```

## Dependencies

- Python 3.10 or newer, with `torch`, `transformers`, `open_clip_torch`, `safetensors`, `rapidocr-onnxruntime`, `numpy`, `pyarrow`, `pillow` and `tqdm`
- Pretrained weights: GBERT-large and OpenCLIP ViT-H-14. Their locations are set in `training/config.py` and can be overridden with environment variables.
- A GPU for training and for computing the image vectors
- Upstream outputs: the page labels from the mapping step, and the rendered page images from the ingestion step

## Running

Run each command directly from the repository root. Every command below is
self-contained. Steps that use the GPU (3, 4, 5, 6, 7, 8, 9) run in the Pixi `dev-gpu`
environment; the others use `dev`. With `dev`, PyTorch has no CUDA, so `--device cuda` fails.

Every step needs `--batch-id`: it selects the input data and the output folder
of that batch, so nothing depends on a built-in default. The dataset report
records the batch, the split seed and a checksum of every input file, so a run
can always be traced back to its exact data. Add `--help` to any command to see
its options. The pipeline has ten executable commands: seven main
processing/training commands and three optional evaluation commands.

From step 4 on, every command takes the same `--run-name` and `--modality`. Step 4 uses
them to name the run; the later steps use them to find the best checkpoint of that run
and its page features, and write their results to `results/<batch_id>/`.

1. **Build the dataset**: groups the pages into stacks in their original order, sets the labels, and makes the train/validation/test split.
   If the batch has pages that should become `OTHER`, or documents whose SST is not right for all their pages,
   read [Labels and the `OTHER` class](#labels-and-the-other-class) before this step.
   ```bash
   PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.training.main prepare --batch-id <batch_id>
   ```
2. **OCR the pages**:
   ```bash
   PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.training.main compute_ocr --batch-id <batch_id> --workers 8
   ```
3. **Compute the image vectors** (needed for `fusion` and `vision`):
   ```bash
   PYTHONPATH=packages/life-docai-analytics pixi run -e dev-gpu python -m life_docai_analytics_antrag.classification.training.main compute_visual_embeddings --batch-id <batch_id> --device cuda
   ```
4. **Train Stage 1**:
   ```bash
   PYTHONPATH=packages/life-docai-analytics pixi run -e dev-gpu python -m life_docai_analytics_antrag.classification.training.main train_stage1 --batch-id <batch_id> --run-name <run_name> --modality fusion --device cuda
   ```
5. **Evaluate Stage 1** (optional):
   ```bash
   PYTHONPATH=packages/life-docai-analytics pixi run -e dev-gpu python -m life_docai_analytics_antrag.classification.training.main evaluate_stage1 --batch-id <batch_id> --run-name <run_name> --modality fusion --split test --device cuda
   ```
6. **Extract the page features for Stage 2**:
   ```bash
   PYTHONPATH=packages/life-docai-analytics pixi run -e dev-gpu python -m life_docai_analytics_antrag.classification.training.main precompute_features --batch-id <batch_id> --run-name <run_name> --modality fusion --device cuda
   ```
7. **Train Stage 2**:
   ```bash
   PYTHONPATH=packages/life-docai-analytics pixi run -e dev-gpu python -m life_docai_analytics_antrag.classification.training.main train_stage2 --batch-id <batch_id> --run-name <run_name> --modality fusion --device cuda
   ```
8. **Evaluate Stage 2** (optional):
   ```bash
   PYTHONPATH=packages/life-docai-analytics pixi run -e dev-gpu python -m life_docai_analytics_antrag.classification.training.main evaluate_stage2 --batch-id <batch_id> --run-name <run_name> --modality fusion --split test --device cuda
   ```
9. **Run the final prediction**:
   ```bash
   PYTHONPATH=packages/life-docai-analytics pixi run -e dev-gpu python -m life_docai_analytics_antrag.classification.training.main predict_stage2 --batch-id <batch_id> --run-name <run_name> --modality fusion --device cuda
   ```
10. **Confidence report** (optional): reads the predictions from step 9 and shows, for each threshold, how many pages would be processed automatically, how many go to human review, and the errors and F1 scores on the automatic part. A page is processed automatically when its highest class probability is above the threshold. Needs no GPU; writes `report_<split>_<level>_<predictions name>.json` and the same table as `.csv`. With `--review-threshold`, also writes `..._review_t<threshold>.csv`: the pages that go to human review at that threshold, least confident first, with empty columns for the reviewer.
    ```bash
    PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.training.main report --batch-id <batch_id> --run-name <run_name> --modality fusion --review-threshold 0.8
    ```
    `--level document` uses the mean probabilities of each predicted document (PnC probability pooling) instead of single pages. `--split` (default `val`) and `--thresholds` (default `0.0 0.5 0.6 0.7 0.8 0.9`) can be changed. `--confidence-percentile` (as PnC, default `0` = off) keeps that percent of pages with the lowest entropy instead of using the thresholds; its files are named `report_<split>_<level>_p<percentile>_...`.

Steps 2 and 3 skip pages that are already done, so they can be stopped and
resumed. Training saves a checkpoint after every epoch and keeps the best one
by validation score. A run can be continued with `--resume <checkpoint>`.
Without a GPU, use `--device cpu`. On GPUs with bf16 support (e.g. L4, A100), `--use-bf16` speeds up Stage 1. A specific checkpoint or features folder can still
be given with `--checkpoint`, `--stage1-checkpoint` or `--stage1-features`.

## Labels and the `OTHER` class

`prepare` reads the page labels from the mapping step (`sst`, and `TB0` from `sfdoc_class`).
Two options change them:

- `--other-ssts <SST> ...`: pages of these SSTs get the class `OTHER`.
- `--page-review <page_review.csv>`: classes set by hand win over everything else. Where a reviewed
  page changes class, a new document starts. `UNSURE` counts as not reviewed.

```bash
PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.training.main prepare --batch-id <batch_id> --other-ssts <SST> ... --page-review <path>/page_review.csv
```

`page_review.csv` can be written by hand or with the review page below.

## Prediction on a new batch

A batch that is only predicted uses the checkpoints of the training batch; give their paths explicitly
(`--run-name` looks in the new batch):

1. `prepare --batch-id <new_batch> --no-splits`, then steps 2 and 3.
2. `precompute_features --batch-id <new_batch> --predict-only --stage1-checkpoint <stage1 best checkpoint>`
3. `predict_stage2 --batch-id <new_batch> --predict-only --stage1-checkpoint <...> --stage1-features <features folder> --checkpoint <stage2 best checkpoint>`

## Manual page review (optional)

The mapping gives every page the SST of its document. That is right when G07, MAD and TB0 come as documents of
their own, as in the Antrag data. General documents such as an ID copy (G07) or a MAD page can also sit inside
another document, e.g. a Bestand `AB1` letter; their pages then carry `AB1` and, with `--other-ssts`, become `OTHER`.
The review finds and corrects these pages. The result is `page_review.csv` for `prepare --page-review`.

1. **Predict the batch** with the current model (see above), and run Stage 1 alone as well:
   ```bash
   PYTHONPATH=packages/life-docai-analytics pixi run -e dev-gpu python -m life_docai_analytics_antrag.classification.training.main predict_stage1 --batch-id <batch_id> --device cuda --checkpoint <stage1 best checkpoint>
   ```
2. **Build the review page** from both prediction CSVs in `results/<batch_id>/`. It lists the pages that Stage 1 or
   Stage 2 predicts as G07, MAD or TB0, then uncertain pages, then 100 random control pages:
   ```bash
   PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.training.page_review --batch-id <batch_id> --stage1-predictions <predictions_stage1 CSV> --stage2-predictions <predictions_final CSV>
   ```
3. **Open it.** Start a local server on the instance and keep it running:
   ```bash
   pixi run -e dev python -m http.server 8765 --bind 127.0.0.1 --directory packages/life-docai-analytics/life_docai_analytics_antrag
   ```
   Open `http://127.0.0.1:8765/classification/output/<batch_id>/page_review/page_review.html` in the browser
   (forward port 8765 in the VS Code **Ports** tab if needed). Opening the HTML file directly shows no images.
4. **Review.** Keys `1`–`6` set `G07`, `MAD`, `TB0`, `A00`, `OTHER`, `UNSURE` and go to the next page; `→` skips
   without a label, `←` goes back. `N` marks a new document; press it before the label, only when the previous page
   has the same class but belongs to another document. Labels are kept in the browser for this address.
5. **Download CSV** and save it as `output/<batch_id>/page_review/page_review.csv`. Pages without a label keep
   their class from the SST (or `OTHER` with `--other-ssts`).
6. **Train with it:** add `--page-review` (and `--other-ssts`) to the `prepare` command of step 1:
   ```bash
   PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.training.main prepare --batch-id <batch_id> --other-ssts <SST> ... --page-review <path>/page_review.csv
   ```
   Then run steps 2 to 8 as usual.

## Outputs

- **`output/<batch_id>/`**: the dataset, OCR text, image vectors, Stage 1 features and model checkpoints.
- **`results/<batch_id>/`**: metrics for every epoch, evaluation results, and predictions with one row per page.

Existing files are never overwritten. Each run needs a new `--run-name` or a new output path.

## SST post-processing

`post_processing/` assigns the special Antrag SSTs (E00, A01, AMB, AMU, AME, AMD, …) per stack, using Data Matrix,
OCR rules and an LLM fallback on top of the model predictions; it trains nothing. See
[`post_processing/README.md`](post_processing/README.md) for details and commands.

## GWG pages (optional)

Uses the existing OCR cache; does not run OCR, CLIP or an LLM.
Writes gwg_page_scores.csv, gwg_review_sheet.csv and gwg_manifest.json to **`output/<batch_id>/gwg/<run_name>/`**.

`gwg/` finds pages with a GWG identification table, using the OCR text from step 2:

```bash
PYTHONPATH=packages/life-docai-analytics pixi run -e dev python -m life_docai_analytics_antrag.classification.gwg.gwg_candidate --batch-id <batch_id> --run-name <run_name>
```
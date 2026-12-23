"""Vision test: does a missing signature separate AMD from A00 for DÄV stacks with an intact Technikblatt?

1. Reads the DÄV stacks with an intact Technikblatt where no rule fired (results/<batch>/signature_check/
   daev_intact_stacks.csv, from the measurement of 21.12.) and keeps the AMD and A00 stacks.
2. Signature pages from the OCR text: "Unterschrift" and "Datum" or "Ort". Prints per true SST how many stacks have one.
3. A sample of SAMPLE_SIZE stacks per true SST (with a signature page); per stack at most MAX_PAGES signature pages
   (most "Unterschrift" first) go as images to SecureGPT, which returns every signature field: printed label, role,
   signed, electronic, date (response_model.py, prompts/signature.md).
4. Prints per role: stacks with a field of this role, with an unsigned field, with an empty date, with an electronic
   signature; per true SST.

Writes signature_check/signature_fields.csv (one row per field) per batch. Answers are cached per page and prompt
version (classification_output/signature_llm.jsonl), so a run can stop and continue. Images and answers hold personal
data: SecureGPT only, and the output files stay in the batch folder.
"""

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
from pydantic import ValidationError

from ...training.config import PipelineConfig
from ..datamatrix_signals import load_pages
from ..email_pages import normalise, ocr_rows
from ..llm_fallback import securegpt_client as api
from ..llm_fallback.llm_intent import PROMPT_DIR, read_cache, short_hash, squash
from .response_model import SignatureResponse, decode

TRUE_SSTS = ["AMD", "A00"]
SAMPLE_SIZE = 50
MAX_PAGES = 4
SEED = 13
CACHE_NAME = "signature_llm.jsonl"
SIGN_FIELD = re.compile(r"\bdatum\b|\bort\b")
USER_PROMPT = "Beschreibe jedes Unterschriftsfeld auf dieser Seite."


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

def daev_stacks(config):
    stacks = pd.read_csv(config.results_dir / "signature_check" / "daev_intact_stacks.csv", dtype=str)
    return stacks[stacks["true_sst"].isin(TRUE_SSTS)]


def signature_pages(config, stacks):
    """Pages of the stacks with 'Unterschrift' and 'Datum' or 'Ort'; column signs = how often 'Unterschrift'."""
    pages = load_pages(config, None)
    pages = pages[pages["stack_id"].isin(stacks["stack_id"])]
    texts = dict(ocr_rows(config.ocr_text_file, set(pages["image_path"])))
    signs = {path: normalise(text).count("unterschrift") for path, text in texts.items()
             if SIGN_FIELD.search(normalise(text))}
    pages = pages[pages["image_path"].map(lambda path: signs.get(path, 0) > 0)]
    return pages.assign(signs=pages["image_path"].map(signs), text=pages["image_path"].map(texts))


def print_coverage(batch_id, stacks, pages):
    has_page = stacks["stack_id"].isin(pages["stack_id"])
    print(f"\n{batch_id}: stacks with a signature page (Unterschrift + Datum or Ort)")
    print(pd.crosstab(stacks["true_sst"], has_page, margins=True).to_string())


def sample(stacks, pages, size, limit):
    with_page = stacks[stacks["stack_id"].isin(pages["stack_id"])]
    chosen = pd.concat([group.sample(min(size, len(group)), random_state=SEED) for _, group in with_page.groupby("true_sst")])
    return chosen.head(limit) if limit else chosen


def chosen_pages(pages, stacks, max_pages):
    """At most max_pages signature pages per stack: most 'Unterschrift' first, then the stack order."""
    pages = pages[pages["stack_id"].isin(stacks["stack_id"])]
    pages = pages.sort_values(["stack_id", "signs", "stack_position"], ascending=[True, False, True])
    return pages.groupby("stack_id").head(max_pages).merge(stacks[["stack_id", "true_sst"]], on="stack_id")


# ---------------------------------------------------------------------------
# SecureGPT
# ---------------------------------------------------------------------------

def load_prompt():
    text = (PROMPT_DIR / "signature.md").read_text(encoding="utf-8")
    return re.sub(r"<!--.*?-->", "", text, flags=re.S).strip()


def call(system, image):
    # New client per call (see llm_intent.IntentReader._call); every page is a new chat.
    client = api.create_securegpt_client()
    response = client.new_chat(USER_PROMPT, system_prompt=system, user_image=image, image_detail="high",
                               response_model=SignatureResponse, remember_chat_history=False)
    return response.answer if hasattr(response, "answer") else response


def read_page(system, image_path):
    image = api.normalize_page_image(image_path)
    for attempt in range(api.MAX_ATTEMPTS):
        try:
            return decode(call(system, image))
        except ValidationError:
            if attempt + 1 == api.MAX_ATTEMPTS:
                raise
        except Exception as error:
            if not api.is_retryable_securegpt_error(error) or attempt + 1 == api.MAX_ATTEMPTS:
                raise
            time.sleep(api.RETRY_DELAYS_SECONDS[min(attempt, len(api.RETRY_DELAYS_SECONDS) - 1)])


def ask(system, config, page, key):
    """One cache record; an error is stored (not raised), so the page is asked again in the next run."""
    record = {"key": key, "stack_id": page["stack_id"], "image_path": page["image_path"], "model": api.MODEL}
    try:
        return {**record, **read_page(system, config.render_root / page["image_path"]), "error": ""}
    except Exception as error:
        return {**record, "fields": [], "error": f"{type(error).__name__}: {error}"}


def run(system, config, todo, cache_path, workers):
    with cache_path.open("a", encoding="utf-8") as handle, ThreadPoolExecutor(workers) as pool:
        futures = [pool.submit(ask, system, config, page, key) for page, key in todo]
        for done, future in enumerate(as_completed(futures), start=1):
            handle.write(json.dumps(future.result(), ensure_ascii=False) + "\n")
            handle.flush()
            if done % 20 == 0 or done == len(futures):
                print(f"asked {done} / {len(futures)}")


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

def field_rows(batch_id, pages, keys, cache):
    """One row per signature field; a page without a field or with an error gets one row with an empty role."""
    rows = []
    for page, key in zip(pages.to_dict("records"), keys):
        answer = cache.get(key, {"fields": [], "error": "not asked"})
        base = {"batch_id": batch_id, "stack_id": page["stack_id"], "true_sst": page["true_sst"],
                "image_path": page["image_path"], "error": answer["error"]}
        for field in answer["fields"]:
            rows.append({**base, **field, "label_in_ocr": squash(field["label"]) in squash(page["text"])})
        if not answer["fields"]:
            rows.append({**base, "role": ""})
    return pd.DataFrame(rows)


def per_role(fields):
    """Per role and true SST: stacks with the role, with an unsigned / unclear field, empty date, electronic."""
    found = fields[fields["role"].ne("") & fields["error"].eq("")]
    stack = found.groupby(["role", "true_sst", "stack_id"]).agg(
        unsigned=("signed", lambda s: s.eq("no").any()), unclear=("signed", lambda s: s.eq("unclear").any()),
        date_empty=("date", lambda s: s.eq("empty").any()), electronic=("electronic", "any")).reset_index()
    return stack.groupby(["role", "true_sst"]).agg(
        stacks=("stack_id", "size"), unsigned=("unsigned", "sum"), unclear=("unclear", "sum"),
        date_empty=("date_empty", "sum"), electronic=("electronic", "sum")).unstack("true_sst").fillna(0).astype(int)


def report(fields):
    pd.set_option("display.width", 250)
    answered = fields[fields["error"].eq("")]
    print(f"\npages asked: {fields['image_path'].nunique()}  errors: {fields.loc[fields['error'].ne(''), 'image_path'].nunique()}")
    print("\nStacks answered per true SST")
    print(answered.groupby("true_sst")["stack_id"].nunique().to_string())
    print(f"\nfields: {answered['role'].ne('').sum()}  label not found in the OCR text: "
          f"{(answered['role'].ne('') & ~answered['label_in_ocr'].fillna(False).astype(bool)).sum()}")
    print("\nPer role (stacks)")
    print(per_role(fields).to_string())


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

def batch_pages(batch_id, args):
    config = PipelineConfig(batch_id=batch_id)
    stacks = daev_stacks(config)
    pages = signature_pages(config, stacks)
    print_coverage(batch_id, stacks, pages)
    return config, chosen_pages(pages, sample(stacks, pages, args.sample_size, args.limit_stacks), args.max_pages)


def ask_batch(batch_id, config, pages, system, version, workers):
    keys = [f"{path}:{version}" for path in pages["image_path"]]
    cache_path = config.classification_output / CACHE_NAME
    cache = {key: row for key, row in read_cache(cache_path).items() if not row["error"]}
    todo = [(page, key) for page, key in zip(pages.to_dict("records"), keys) if key not in cache]
    print(f"{batch_id}: pages {len(pages)}  cached: {len(pages) - len(todo)}  to ask: {len(todo)}")
    run(system, config, todo, cache_path, workers)
    fields = field_rows(batch_id, pages, keys, read_cache(cache_path))
    output = config.results_dir / "signature_check" / "signature_fields.csv"
    fields.to_csv(output, index=False)
    print(output)
    return fields


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-ids", nargs="+", required=True)
    parser.add_argument("--sample-size", type=int, default=SAMPLE_SIZE, help="stacks per true SST and batch")
    parser.add_argument("--max-pages", type=int, default=MAX_PAGES, help="signature pages per stack")
    parser.add_argument("--limit-stacks", type=int, help="first N sampled stacks per batch (tests)")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--dry-run", action="store_true", help="only the coverage and the chosen pages; no calls")
    args = parser.parse_args()

    system = load_prompt()
    version = short_hash(f"{api.MODEL}\n{system}")
    tables = []
    for batch_id in args.batch_ids:
        config, pages = batch_pages(batch_id, args)
        print(f"{batch_id}: chosen stacks {pages['stack_id'].nunique()}  pages {len(pages)}")
        if not args.dry_run:
            tables.append(ask_batch(batch_id, config, pages, system, version, args.workers))
    if tables:
        report(pd.concat(tables, ignore_index=True))


if __name__ == "__main__":
    main()

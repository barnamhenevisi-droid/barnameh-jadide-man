"""LLM fallback for the intent of the email (E00 / A01): runs after sst_rules.py, only where the rules did not
read the intent.

1. Reads the result of the rules (results/<batch>/sst_rules/stack_sst.csv) and takes the stacks that have an email
   page (email_pages.py, column email_pages of stack_signals.csv), a rule of FALLBACK_RULES and no Antrag form title in
   the OCR (antrag_form_text): AME / AMD need a new Antrag, and none is seen there.
2. Per stack, SecureGPT reads the selected email pages, the first line of the other pages and two Technikblatt facts,
   and returns the intent (response_model.py) with a quote as evidence.
3. Only reminder (E00) and supplement (A01) whose quote is found in the email text replace the SST of the rules
   (rule llm_e00 / llm_a01); every other stack keeps the SST of the rules.

Writes llm_intent.csv (answer per asked stack) and stack_sst_final.csv (rules + LLM) with the scores. The prompt is
built from post_processing/prompts/*.md (PROMPT_FILES). Answers are cached per stack, prompt version and input
(classification_output/llm_intent.jsonl), so a run can stop and continue. Run sst_rules first. The inputs and
answers hold personal data: SecureGPT only, and the output files stay in the batch folder.
"""

import argparse
import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
from pydantic import ValidationError

from ...training.config import PipelineConfig
from ..datamatrix_signals import load_pages
from ..email_pages import normalise, ocr_rows
from ..sst_rules import load_stacks
from ..sst_rules import report as rules_report
from .response_model import DECISIONS, IntentResponse, decode

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"
PROMPT_FILES = ["common.md", "E00.md", "A01.md", "A00.md"]
# Only the default for a broken or missing Technikblatt. The other rules were measured and left out: none makes more A00
# wrong than it finds E00 / A01 (sst_rules_and_signals.md, section 7).
FALLBACK_RULES = {"tb_broken_or_missing"}
RESULT_COLUMNS = ["mids", "stack_id", "true_sst", "rule", "intent", "evidence", "evidence_found", "decision", "error"]
MAX_EMAIL_PAGES = 4
MAX_PAGE_CHARS = 5000
MAX_OTHER_PAGES = 80
FIRST_LINE_CHARS = 100
MIN_EVIDENCE_CHARS = 10
CACHE_NAME = "llm_intent.jsonl"


# ---------------------------------------------------------------------------
# Quote check
# ---------------------------------------------------------------------------

def squash(text):
    """Letters and digits only: OCR spacing and punctuation do not matter for the quote check."""
    return re.sub(r"[^a-z0-9]", "", normalise(text))


def evidence_found(evidence, email_text):
    quote = squash(evidence or "")
    return len(quote) >= MIN_EVIDENCE_CHARS and quote in squash(email_text)


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

def load_prompt():
    parts = [(PROMPT_DIR / name).read_text(encoding="utf-8") for name in PROMPT_FILES]
    return "\n\n".join(re.sub(r"<!--.*?-->", "", part, flags=re.S).strip() for part in parts)


def short_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def stack_facts(row):
    return ["Feste Angaben aus dem Technikblatt:",
            f"- Technikblatt-Status: {row['tb_status_before_fallback'] or 'unbekannt'}",
            f"- AXA-Formularcode im Vorgang gelesen: {'ja' if row['forms'] else 'nein'}"]


def first_line(text):
    return next((line.strip() for line in text.splitlines() if line.strip()), "")[:FIRST_LINE_CHARS]


def user_prompt(row, stack, texts):
    """Input of one stack: facts, the email pages, the first line of the other pages."""
    email = stack[stack["is_email"]].head(MAX_EMAIL_PAGES)
    others = stack[~stack["is_email"]].head(MAX_OTHER_PAGES)
    lines = [*stack_facts(row), "", "E-Mail- und Briefseiten:"]
    for page, path in zip(email["page"], email["image_path"]):
        lines += [f"<<<SEITE {page}>>>", texts.get(path, ""), "<<<ENDE SEITE>>>"]
    lines += ["", "Erste Zeile der übrigen Seiten (nur Übersicht):"]
    lines += [f"- {page}: {texts.get(path, '')}" for page, path in zip(others["page"], others["image_path"])]
    return "\n".join(lines)


def email_text(stack, texts):
    return "\n".join(texts.get(path, "") for path in stack.loc[stack["is_email"], "image_path"])


# ---------------------------------------------------------------------------
# Which stacks
# ---------------------------------------------------------------------------

def fallback_stacks(config, stacks_csv=None):
    """Stacks of the rules result with an email page, a rule in FALLBACK_RULES and no Antrag form title in the OCR;
    optionally only those in stacks_csv."""
    rules = pd.read_csv(config.results_dir / "sst_rules" / "stack_sst.csv", dtype=str)
    stacks = load_stacks(config).merge(rules[["stack_id", "true_sst", "rule"]], on="stack_id")
    stacks = stacks.assign(email_pages=stacks["email_pages"].fillna(""))
    chosen = stacks[stacks["email_pages"].ne("") & stacks["rule"].isin(FALLBACK_RULES)
                    & stacks["antrag_form_text"].eq(0)]
    if stacks_csv:
        chosen = chosen[chosen["stack_id"].isin(pd.read_csv(stacks_csv, dtype=str)["stack_id"])]
    return chosen


def stack_pages(config, stacks):
    """Pages of the chosen stacks with MID:pdf page and whether they are a selected email page."""
    pages = load_pages(config, None)
    pages = pages[pages["stack_id"].isin(stacks["stack_id"])].copy()
    pages["page"] = pages["masterindex_id"] + ":" + pages["pdf_page_number"]
    email = stacks.set_index("stack_id")["email_pages"].str.split()
    pages["is_email"] = [page in (email.get(stack) or []) for stack, page in zip(pages["stack_id"], pages["page"])]
    return pages


def page_texts(ocr_path, pages):
    """Email pages: text up to MAX_PAGE_CHARS; other pages: first line only (keeps the memory small)."""
    email = set(pages.loc[pages["is_email"], "image_path"])
    return {path: text[:MAX_PAGE_CHARS] if path in email else first_line(text)
            for path, text in ocr_rows(ocr_path, set(pages["image_path"]))}


def build_inputs(stacks, pages, texts):
    """[(stack row, user prompt, email text)] in the order of the stacks."""
    grouped = dict(tuple(pages.groupby("stack_id", sort=False)))
    return [(row, user_prompt(row, grouped[row["stack_id"]], texts), email_text(grouped[row["stack_id"]], texts))
            for row in stacks.to_dict("records") if row["stack_id"] in grouped]


# ---------------------------------------------------------------------------
# SecureGPT
# ---------------------------------------------------------------------------

class IntentReader:
    def __init__(self, system):
        from . import securegpt_client as api
        self.api, self.system = api, system

    def _call(self, prompt):
        # New client per call: axallm runs each call in a new event loop (asyncio.run), and a shared client reuses an
        # HTTP connection of the closed loop ("Event loop is closed"). remember_chat_history=False: every stack is a
        # new chat; otherwise earlier stacks are sent again.
        client = self.api.create_securegpt_client()
        response = client.new_chat(prompt, system_prompt=self.system, response_model=IntentResponse,
                                   remember_chat_history=False)
        return response.answer if hasattr(response, "answer") else response

    def read(self, prompt):
        schema_retry = False
        for attempt in range(self.api.MAX_ATTEMPTS):
            try:
                return decode(self._call(prompt))
            except (ValidationError, json.JSONDecodeError):
                if schema_retry or attempt + 1 == self.api.MAX_ATTEMPTS:
                    raise
                schema_retry = True
                prompt += "\nDie vorherige Antwort entsprach nicht dem Schema. Gib nur das JSON-Objekt zurück."
            except Exception as error:
                if not self.api.is_retryable_securegpt_error(error) or attempt + 1 == self.api.MAX_ATTEMPTS:
                    raise
                delays = self.api.RETRY_DELAYS_SECONDS
                time.sleep(delays[min(attempt, len(delays) - 1)])

    def metadata(self):
        return {"model": self.api.MODEL}


# ---------------------------------------------------------------------------
# Cache and run
# ---------------------------------------------------------------------------

def read_cache(path):
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    return {row["key"]: row for row in rows}


def ask(reader, row, prompt, text, key):
    """One cache record; an error is stored (not raised), so the stack is asked again in the next run."""
    record = {"key": key, "stack_id": row["stack_id"]}
    try:
        answer = reader.read(prompt)
    except Exception as error:
        return {**record, "intent": "", "evidence": "", "evidence_found": False, "decision": "", "error": str(error)}
    found = evidence_found(answer["evidence"], text)
    decision = DECISIONS.get(answer["intent"], "") if found else ""
    return {**record, **answer, "evidence_found": found, "decision": decision, "error": "", **reader.metadata()}


def run(reader, todo, cache_path, workers):
    """Asks SecureGPT for the stacks not in the cache yet and appends each answer to the cache."""
    with cache_path.open("a", encoding="utf-8") as handle, ThreadPoolExecutor(workers) as pool:
        futures = [pool.submit(ask, reader, row, prompt, text, key) for row, prompt, text, key in todo]
        for done, future in enumerate(as_completed(futures), start=1):
            handle.write(json.dumps(future.result(), ensure_ascii=False) + "\n")
            handle.flush()
            if done % 50 == 0 or done == len(futures):
                print(f"asked {done} / {len(futures)}")


def results_table(inputs, keys, cache):
    rows = []
    for (row, _, _), key in zip(inputs, keys):
        found = cache.get(key, {})
        rows.append({"mids": row["mids"], "stack_id": row["stack_id"], "true_sst": row["true_sst"],
                     "rule": row["rule"], **{name: found.get(name, "") for name in
                                             ("intent", "evidence", "evidence_found", "decision", "error")}})
    return pd.DataFrame(rows, columns=RESULT_COLUMNS)


def final_sst(config, table):
    """The rules result with the LLM decisions: E00 / A01 and rule llm_e00 / llm_a01 where the LLM decided."""
    final = pd.read_csv(config.results_dir / "sst_rules" / "stack_sst.csv", dtype=str)
    decided = table[table["decision"].ne("")].set_index("stack_id")["decision"]
    hit = final["stack_id"].isin(decided.index)
    final.loc[hit, "predicted_sst"] = final.loc[hit, "stack_id"].map(decided)
    final.loc[hit, "rule"] = "llm_" + final.loc[hit, "predicted_sst"].str.lower()
    print(f"\nLLM decisions: {hit.sum()} stacks changed from the rules")
    return final


def report(table, output):
    pd.set_option("display.width", 250)
    table.to_csv(output, index=False)
    asked = table[table["error"].eq("") & table["intent"].ne("")]
    print(f"stacks: {len(table)}  answered: {len(asked)}  errors: {table['error'].ne('').sum()}")
    print(f"reminder / supplement without the quote in the text: "
          f"{(asked['intent'].isin(DECISIONS.keys()) & ~asked['evidence_found'].astype(bool)).sum()}")
    print("\nTrue SST (rows) against LLM intent (columns)")
    print(pd.crosstab(asked["true_sst"], asked["intent"], margins=True).to_string())
    print("\nTrue SST (rows) against LLM decision (columns; empty = the regex rules decide)")
    print(pd.crosstab(asked["true_sst"], asked["decision"].replace("", "-"), margins=True).to_string())
    print(output)


def dry_run(system, inputs, output):
    """Writes the system prompt and the first user prompts, without calling SecureGPT."""
    parts = ["=== SYSTEM ===", system] + [f"=== {row['stack_id']} ===\n{prompt}" for row, prompt, _ in inputs[:5]]
    output.write_text("\n\n".join(parts), encoding="utf-8")
    sizes = [len(prompt) for _, prompt, _ in inputs]
    print(f"stacks: {len(inputs)}  characters per prompt: median {int(pd.Series(sizes).median())}, max {max(sizes)}")
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-id", required=True)
    parser.add_argument("--stacks-csv", help="only the stacks in this CSV (column stack_id), e.g. an error list")
    parser.add_argument("--limit-stacks", type=int, help="first N chosen stacks (tests)")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--dry-run", action="store_true", help="build the prompts and write 5 of them; no calls")
    args = parser.parse_args()

    config = PipelineConfig(batch_id=args.batch_id)
    out_dir = config.results_dir / "llm_intent"
    out_dir.mkdir(parents=True, exist_ok=True)
    stacks = fallback_stacks(config, args.stacks_csv)
    stacks = stacks.head(args.limit_stacks) if args.limit_stacks else stacks
    pages = stack_pages(config, stacks)
    inputs = build_inputs(stacks, pages, page_texts(config.ocr_text_file, pages))
    system = load_prompt()
    if args.dry_run:
        dry_run(system, inputs, out_dir / "llm_inputs_sample.txt")
        return

    reader = IntentReader(system)
    version = short_hash(f"{reader.api.MODEL}\n{system}")
    keys = [f"{row['stack_id']}:{version}:{short_hash(prompt)}" for row, prompt, _ in inputs]
    cache_path = config.classification_output / CACHE_NAME
    cache = {key: row for key, row in read_cache(cache_path).items() if not row["error"]}
    todo = [(row, prompt, text, key) for (row, prompt, text), key in zip(inputs, keys) if key not in cache]
    print(f"prompt version {version}  stacks: {len(inputs)}  cached: {len(inputs) - len(todo)}  to ask: {len(todo)}")
    run(reader, todo, cache_path, args.workers)
    table = results_table(inputs, keys, read_cache(cache_path))
    report(table, out_dir / "llm_intent.csv")
    rules_report(final_sst(config, table), out_dir / "stack_sst_final.csv")


if __name__ == "__main__":
    main()

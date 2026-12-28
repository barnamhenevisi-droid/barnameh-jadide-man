"""SST per stack from the Data Matrix status (datamatrix_signals) and the OCR signals (sst_signals).

Rules run in order; the first that fires decides. A stack where no rule fires is a normal stack (A00), whose
documents and page classes come from the model. Writes one row per stack with the predicted SST and the rule
that fired, and prints the true SST against the predicted SST.

Stacks with an SST of EXCLUDED_SSTS (AOR for now) are left out. Run datamatrix_signals and sst_signals for the
batch first. The LLM fallback (llm_fallback/llm_intent.py) runs after this script, on its result.
"""

import argparse
from pathlib import Path

import pandas as pd

from ..training.config import PipelineConfig

NORMAL_SSTS = {"A00", "G07", "MAD"}
STATUS_COLUMNS = ["stack_id", "tb_status_before_fallback", "forms", "kzbAV", "mandantId"]
# OCR signals per rule. Only signals that are 0 (or near 0) on the A00 stacks of the old batch are used.
E00_SIGNALS = ["rem_erinner", "rem_bearbeitungsstand", "rem_keine_police", "rem_keine_rueckmeldung"]
# not "nachbearbeitung" alone (also in E00); nachbearbeitung_reply = the AXA Nachbearbeitung quoted on an email page
# left out: sup_weitere_unterlagen, sup_wie_gewunscht, sup_erganzt (as the only signal: 22 A01 right, 33 A00 wrong)
A01_SIGNALS = ["sup_erganzend", "sup_fehlend", "sup_nachtraglich", "nachbearbeitung_reply"]
# amu_rueckdeckung_ukasse: Antrag title "Rückdeckungsversicherung der <any> Unterstützungskasse" (e.g. u.di)
AMU_SIGNALS = ["dfw_unterstuetzungskasse", "vn_unterstuetzungskasse", "amu_rueckdeckung_ukasse"]
# bav_title_3_63 (Maral): "§ 3 Nr. 63 EStG" only in the title of the newer bAV Antrag form ("... als
# Direktversicherung nach § 3 Nr. 63 EStG"); anywhere in the text (bav_estg_3_63) it made 265 E00/AME/A01 AMB.
AMB_SIGNALS = ["routing_bav", "dfw_direktversicherung", "bav_form_direktversicherung", "bav_estg_100", "bav_title_3_63"]
DAEV_SIGNALS = ["daev_name", "daev_gesellschaft", "daev_sender"]  # not daev_vertrieb: 51-80 % of A00
BROKEN = {"broken", "no_tb"}  # before the fallback: closer to what SmartFIX reads
# SSTs left out for now (stacks that hold one of them are neither predicted nor scored).
# AOR: no rule yet, it needs a lookup in AMA. Remove it here once that rule exists.
EXCLUDED_SSTS = {"AOR"}


def any_signal(row, names):
    return any(row[name] > 0 for name in names)


def no_kzbav(row):
    """The Data Matrix gives no bAV value (Technikblatt broken or missing): only then the OCR decides."""
    return row["kzbAV"] == ""


def is_daev(row):
    """DÄV: mandantId from the Data Matrix when it was read; otherwise the OCR signals, unless the printed
    Technikblatt says "Gesellschaft: AXA" (the DÄV signals also come from email signatures of brokers)."""
    if row["mandantId"]:
        return "DAEV" in row["mandantId"]
    if row["gesellschaft_axa"] > 0:
        return False
    return any_signal(row, DAEV_SIGNALS)


def is_supplement(row):
    """A supplement phrase; with an Antrag form in the stack only when an AXA Nachbearbeitung is quoted."""
    if row["antrag_form_text"] > 0:
        return row["nachbearbeitung_reply"] > 0
    return any_signal(row, A01_SIGNALS)


def ame_or_amd(row):
    return "AMD" if is_daev(row) else "AME"


# (rule, condition, SST or function giving the SST); the first rule that fires decides.
# Order (business meeting 16.12.2026, answers 17.12.):
# 1. bAV / U-Kasse (AMB / AMU) are the clearest signals and run first: always AMB / AMU, also with a broken
#    Technikblatt. AMU before AMB: a U-Kasse document also holds bAV words. § 3 Nr. 63 EStG in the Antrag title is
#    one AMB signal like the others (bav_title_3_63 in amb_ocr), not before U-Kasse.
# 2. E00 and A01 phrases of the newest email. A01 has priority over the Antrag SSTs (AMB/AMU/AMD/AME), not over E00.
#    E00 is finally decided with a lookup in AMA (the same Antrag with a policy in the file); we only read the text.
#    rem_bearbeitungsstand / rem_keine_police alone: about 69 % E00 (rem_erinner alone: 95 %).
#    Our own condition for A01 (is_supplement): "fehlende Unterlagen" with a complete Antrag and no quoted AXA
#    Nachbearbeitung is mostly an Antrag not yet in work at AXA (23 A01, 28 other SSTs, 29 A00 of the old batch).
# 3. AMD / AME only for a new application (Neuantrag) with a broken or missing Technikblatt; a reminder or a
#    supplement stays E00 / A01. So amd_broken_daev runs after the phrases (new batch: +94 / -26 stacks).
# 4. Our own structural rule a01_no_axa_form (an email, no AXA01 form code, no Antrag title). A contract number on
#    the email page is not used: it also comes with Bestand documents, which are not in our data.
# 5. The rest with a broken / missing Technikblatt: AME, or AMD for DÄV.
# Known limit: AMD / AME with an intact Technikblatt ("TB kaputt trotz Analyse", a missing signature for DÄV) cannot
# be seen in the text: A00.
RULES = [
    ("amu_datamatrix", lambda row: "RUECKDECK_UK" in row["kzbAV"], "AMU"),
    ("amb_datamatrix", lambda row: "DIREKT" in row["kzbAV"], "AMB"),
    ("amu_ocr", lambda row: no_kzbav(row) and any_signal(row, AMU_SIGNALS), "AMU"),
    ("amb_ocr", lambda row: no_kzbav(row) and any_signal(row, AMB_SIGNALS), "AMB"),
    ("e00_phrase", lambda row: any_signal(row, E00_SIGNALS), "E00"),
    ("a01_phrase", is_supplement, "A01"),
    ("amd_broken_daev", lambda row: row["tb_status_before_fallback"] == "broken" and is_daev(row), "AMD"),
    ("a01_no_axa_form", lambda row: row["email_header"] > 0 and row["forms"] == "" and row["antrag_form_text"] == 0,
     "A01"),
    ("tb_broken_or_missing", lambda row: row["tb_status_before_fallback"] in BROKEN, ame_or_amd),
]


def decide(row):
    """(SST, rule) of the first rule that fires; (A00, none) for a normal stack."""
    for rule, condition, sst in RULES:
        if condition(row):
            return (sst(row) if callable(sst) else sst), rule
    return "A00", "none"


def true_sst(sst):
    """A00 for a normal stack, the special SST when there is one, 'multi' for several special SSTs."""
    special = {s for s in sst.split() if s not in NORMAL_SSTS}
    if not special:
        return "A00"
    return special.pop() if len(special) == 1 else "multi"


def load_stacks(config):
    signals = pd.read_csv(config.results_dir / "sst_signals" / "stack_signals.csv", dtype={"stack_id": str})
    status = pd.read_csv(config.results_dir / "datamatrix" / "tb_stack_status.csv", dtype=str, usecols=STATUS_COLUMNS)
    stacks = signals.merge(status.fillna(""), on="stack_id", how="left", validate="one_to_one")
    return stacks.fillna({"forms": "", "kzbAV": "", "mandantId": ""})


def without_excluded(stacks):
    """Drops the stacks that hold an SST of EXCLUDED_SSTS (also mixed stacks, e.g. 'AOR E00')."""
    excluded = stacks["sst"].str.split().map(lambda ssts: bool(EXCLUDED_SSTS & set(ssts)))
    print(f"left out ({' '.join(sorted(EXCLUDED_SSTS))}): {excluded.sum()} of {len(stacks)} stacks")
    return stacks[~excluded]


def predict(stacks):
    decided = [decide(row) for row in stacks.to_dict("records")]
    result = stacks[["mids", "stack_id", "sst"]].copy()
    result["true_sst"] = result["sst"].map(true_sst)
    result["predicted_sst"] = [sst for sst, _ in decided]
    result["rule"] = [rule for _, rule in decided]
    return result


def scores(result):
    """Per SST: stacks, predicted, correct, recall and precision on this batch."""
    labels = sorted(set(result["true_sst"]) | set(result["predicted_sst"]))
    correct = result["true_sst"].eq(result["predicted_sst"])
    rows = []
    for label in labels:
        truth, pred = result["true_sst"].eq(label), result["predicted_sst"].eq(label)
        hit = (truth & correct).sum()
        rows.append({"sst": label, "stacks": truth.sum(), "predicted": pred.sum(), "correct": hit,
                     "recall": round(hit / max(truth.sum(), 1), 3), "precision": round(hit / max(pred.sum(), 1), 3)})
    return pd.DataFrame(rows).set_index("sst")


def with_fixed_labels(result, fixes_path):
    """true_sst replaced by fixed_sst for the stacks the business corrected (CSV: stack_id, fixed_sst)."""
    fixes = pd.read_csv(fixes_path, dtype=str, usecols=["stack_id", "fixed_sst"]).set_index("stack_id")["fixed_sst"]
    fixed = result.copy()
    fixed["true_sst"] = fixed["stack_id"].map(fixes).fillna(fixed["true_sst"])
    print(f"\nlabel fixes ({fixes_path.name}): {fixed['true_sst'].ne(result['true_sst']).sum()} stacks changed")
    return fixed


def report_fixed(result, fixes_path, output):
    """Second score table with the corrected labels; the Snowflake labels in stack_sst.csv stay as they are."""
    table = scores(with_fixed_labels(result, fixes_path))
    print("Scores with the corrected labels")
    print(table.to_string())
    scores_path = output.with_name("sst_scores_fixed_labels.json")
    table.to_json(scores_path, orient="index", indent=2)
    print(scores_path)


def report(result, output):
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", None)
    result.to_csv(output, index=False)
    print("\nTrue SST (rows) against predicted SST (columns), stacks")
    print(pd.crosstab(result["true_sst"], result["predicted_sst"], margins=True).to_string())
    print("\nRule that decided, per true SST")
    print(pd.crosstab(result["true_sst"], result["rule"]).to_string())
    table = scores(result)
    print("\nScores on this batch (precision depends on the SST mix of the batch)")
    print(table.to_string())
    scores_path = output.with_name("sst_scores.json")
    table.to_json(scores_path, orient="index", indent=2)
    print(output)
    print(scores_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-id", required=True)
    parser.add_argument("--label-fixes", type=Path,
                        help="CSV with stack_id, fixed_sst: labels the business corrected; adds a second score table")
    args = parser.parse_args()

    config = PipelineConfig(batch_id=args.batch_id)
    out_dir = config.results_dir / "sst_rules"
    out_dir.mkdir(parents=True, exist_ok=True)
    result = predict(without_excluded(load_stacks(config)))
    report(result, out_dir / "stack_sst.csv")
    if args.label_fixes:
        report_fixed(result, args.label_fixes, out_dir / "stack_sst.csv")


if __name__ == "__main__":
    main()

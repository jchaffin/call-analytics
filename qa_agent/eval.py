from __future__ import annotations

import json
import time
from typing import Dict, Any, List

import pandas as pd
from tqdm import tqdm

from .analysis import analyze_call


def _load_jsonl(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with open(path, "r") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def evaluate(input_path: str, models: List[str]) -> pd.DataFrame:
    calls = _load_jsonl(input_path)
    results = []
    for model in models:
        start = time.time()
        for call in tqdm(calls, desc=f"Evaluating {model}"):
            out = analyze_call(call, model=model)
            rec = out.model_dump()
            rec["_provider"] = out.provider_info.provider
            rec["_model"] = out.provider_info.model
            rec["_runtime_ms"] = out.provider_info.runtime_ms
            results.append(rec)
        print(model, "wall_clock_s=", round(time.time() - start, 2))
    df = pd.DataFrame(results)
    return df


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--models", nargs="+", default=["openai"])
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    df = evaluate(args.input, args.models)
    # Save per-model jsonl slices
    for prov in df["_provider"].unique():
        dfp = df[df["_provider"] == prov]
        path = f"{args.out}/analytics_{prov}.jsonl"
        with open(path, "w") as f:
            for _, row in dfp.iterrows():
                f.write(json.dumps(row.to_dict()) + "\n")
        print("wrote", path)


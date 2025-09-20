from __future__ import annotations

import os
import json
from typing import Optional

import typer
from rich import print
from rich.progress import track
from dotenv import load_dotenv

from .analysis import analyze_call


app = typer.Typer(add_completion=False)


@app.command()
def analyze(
    input: str = typer.Option(..., help="Path to JSONL input with calls"),
    out: str = typer.Option(..., help="Directory to write JSONL outputs"),
    model: str = typer.Option("openai", help="Model provider: baseline|openai|anthropic|mistral|gemini|qwen"),
    provider_model: Optional[str] = typer.Option(None, help="Override provider model name"),
):
    """Analyze calls and emit Amazon Post Call Analytics-style JSONL."""
    load_dotenv()
    os.makedirs(out, exist_ok=True)
    output_path = os.path.join(out, "analytics.jsonl")

    num = 0
    with open(input, "r") as f_in, open(output_path, "w") as f_out:
        for line in track(f_in, description="Analyzing calls"):
            if not line.strip():
                continue
            call = json.loads(line)
            result = analyze_call(call, model=model, provider_model=provider_model)
            f_out.write(result.model_dump_json() + "\n")
            num += 1

    print(f"Wrote {num} results to {output_path}")


if __name__ == "__main__":
    app()


"""
RFP Shredder — extract mandatory requirements from a solicitation (PDF or text)
into a compliance matrix, using the Claude API.

    python shred.py <solicitation.pdf|.txt> [--model MODEL] [--effort LEVEL] [--csv out.csv]

Prints a requirements matrix and writes a compliance-matrix CSV (with blank
"compliant?" / "proposal location" columns ready to fill).

The command line and the CSV columns are the same as the earlier Gemini version,
so crawler/intake.py calls this script without changes.

HUMAN-IN-THE-LOOP: this is a DRAFT extraction for your review. Verify against the
actual solicitation before using it in a proposal. Do not auto-submit anything.
"""
import argparse
import base64
import csv
import json
import os
import sys
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel, Field, ValidationError
from rich.console import Console
from rich.table import Table

load_dotenv()  # ANTHROPIC_API_KEY from .env next to this script (intake.py runs it from here)

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "high"          # completeness matters more than speed for a compliance matrix
MAX_TOKENS = 64000               # long solicitations can yield hundreds of rows; streamed, so no timeout
MAX_PDF_BYTES = 30 * 1024 * 1024  # API request limit is 32 MB; base64 adds ~33%, checked below
CATEGORIES = [
    "Performance/Scope",
    "Submission(L)",
    "Evaluation(M)",
    "Qualification/Eligibility",
    "Other",
]

console = Console()


class Requirement(BaseModel):
    section: str = Field(description="Section/clause it comes from, e.g. 'C.2.1', 'L.1', 'M.3'; 'Unknown' if none")
    obligation: str = Field(description="The binding word used: shall / must / will / required / responsible")
    requirement: str = Field(description="One requirement, quoted or tightly paraphrased — never invented")
    category: str = Field(description=" | ".join(CATEGORIES))
    reference: str = Field(description="Page/paragraph reference if identifiable, else empty string")


class Matrix(BaseModel):
    requirements: list[Requirement]


# Structured-output schema: the response is guaranteed to match this JSON shape.
OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "requirements": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "section": {"type": "string"},
                    "obligation": {"type": "string"},
                    "requirement": {"type": "string"},
                    "category": {"type": "string", "enum": CATEGORIES},
                    "reference": {"type": "string"},
                },
                "required": ["section", "obligation", "requirement", "category", "reference"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["requirements"],
    "additionalProperties": False,
}

INSTRUCTION = (
    "You are a federal proposal compliance analyst for a small business. "
    "From the attached solicitation, extract EVERY mandatory requirement — each clause "
    "using 'shall', 'must', 'will', 'is required to', or 'is responsible for'.\n"
    "Rules:\n"
    "- One requirement per row; do not merge multiple obligations.\n"
    "- Keep the original wording (quote or tight paraphrase). Do NOT invent requirements.\n"
    "- Capture the section/clause number when present; otherwise use 'Unknown'.\n"
    "- Give a page or paragraph reference when you can identify one; otherwise an empty string.\n"
    "- Category is one of: " + ", ".join(CATEGORIES) + ".\n"
    "- Focus on what the CONTRACTOR must do/provide/submit and how offers are evaluated."
)


def build_content(path: Path) -> list[dict]:
    """User message content: the solicitation (PDF document block or plain text), then the instruction."""
    if path.suffix.lower() == ".pdf":
        size = path.stat().st_size
        if size > MAX_PDF_BYTES * 3 // 4:
            sys.exit(
                f"PDF is {size / 1_048_576:.1f} MB, too large to send in one request "
                f"(limit about {MAX_PDF_BYTES * 3 // 4 / 1_048_576:.0f} MB before encoding). "
                "Split it, or extract the relevant sections to a .txt file."
            )
        data = base64.standard_b64encode(path.read_bytes()).decode("ascii")
        source_block = {
            "type": "document",
            "source": {"type": "base64", "media_type": "application/pdf", "data": data},
            "title": path.name,
        }
    else:
        text = path.read_text(encoding="utf-8", errors="ignore")
        if not text.strip():
            sys.exit(f"File is empty: {path}")
        source_block = {
            "type": "document",
            "source": {"type": "text", "media_type": "text/plain", "data": text},
            "title": path.name,
        }
    return [source_block, {"type": "text", "text": INSTRUCTION}]


def extract_requirements(client: anthropic.Anthropic, model: str, effort: str, path: Path) -> list[Requirement]:
    """Send the solicitation to Claude and return the validated list of requirements."""
    with client.beta.messages.stream(
        model=model,
        max_tokens=MAX_TOKENS,
        messages=[{"role": "user", "content": build_content(path)}],
        output_config={
            "effort": effort,
            "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
        },
        # If a safety classifier declines, the API re-runs the request on a fallback model.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        message = stream.get_final_message()

    if message.stop_reason == "refusal":
        details = getattr(message, "stop_details", None)
        sys.exit(f"Claude declined to process this document ({getattr(details, 'category', None) or 'no category'}).")
    if message.stop_reason == "max_tokens":
        sys.exit(
            f"Output hit the {MAX_TOKENS}-token limit before the matrix was complete. "
            "Split the solicitation into smaller files and shred each one."
        )

    text = "".join(block.text for block in message.content if block.type == "text")
    try:
        return Matrix.model_validate(json.loads(text)).requirements
    except (json.JSONDecodeError, ValidationError) as e:
        sys.exit(f"Failed to parse model response: {e}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Shred a solicitation into a compliance matrix.")
    ap.add_argument("source", help="Path to solicitation .pdf or .txt")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--effort", default=DEFAULT_EFFORT, choices=["low", "medium", "high", "xhigh", "max"])
    ap.add_argument("--csv", default=None, help="CSV output path (default: out/<name>_matrix.csv)")
    args = ap.parse_args()

    if not os.getenv("ANTHROPIC_API_KEY"):
        if not Path(".env").exists():
            console.print("[yellow]Warning: .env file not found.[/yellow]")
        sys.exit("Error: ANTHROPIC_API_KEY not found in environment or .env file.")

    path = Path(args.source)
    if not path.exists():
        sys.exit(f"File not found: {path}")

    client = anthropic.Anthropic(max_retries=4)  # SDK retries 429 / 5xx with backoff

    console.print(f"Shredding '[bold]{path.name}[/bold]' with [cyan]{args.model}[/cyan] ({args.effort}) ...\n")
    try:
        reqs = extract_requirements(client, args.model, args.effort, path)
    except anthropic.AuthenticationError:
        sys.exit("Error: ANTHROPIC_API_KEY was rejected. Check the key in .env.")
    except anthropic.PermissionDeniedError as e:
        sys.exit(f"Error: the API key lacks access: {e.message}")
    except anthropic.BadRequestError as e:
        sys.exit(f"Error: the request was rejected: {e.message}")
    except anthropic.RateLimitError:
        sys.exit("Error: still rate limited after retries. Try again later.")
    except anthropic.APIStatusError as e:
        sys.exit(f"Error: API returned {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        sys.exit("Error: could not reach the Claude API. Check the network connection.")

    table = Table(title=f"Extracted Requirements ({len(reqs)})")
    table.add_column("#", justify="right", style="cyan", no_wrap=True)
    table.add_column("Section", style="magenta")
    table.add_column("Oblig", style="green")
    table.add_column("Category", style="yellow")
    table.add_column("Requirement")
    for i, r in enumerate(reqs, 1):
        table.add_row(str(i), r.section, r.obligation, r.category, r.requirement)
    console.print(table)

    out_path = Path(args.csv) if args.csv else Path(f"out/{path.stem}_matrix.csv")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["#", "section", "obligation", "category", "requirement",
                    "reference", "compliant? (Y/N)", "proposal location"])
        for i, r in enumerate(reqs, 1):
            w.writerow([i, r.section, r.obligation, r.category, r.requirement, r.reference, "", ""])

    console.print(f"\nMatrix written: [bold green]{out_path}[/bold green]")
    console.print("\n[bold red][DRAFT — human review required before any proposal use. Do not auto-submit.][/bold red]")


if __name__ == "__main__":
    main()

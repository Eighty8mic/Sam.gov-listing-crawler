# RFP Shredder (Claude)

Turns a solicitation PDF or text file into a compliance-matrix CSV. The watcher
runs it automatically when a watched solicitation posts new documents
(`watch.shred_on_new_docs` / `watch.shredder_script` in `config.yaml`).

This replaces the earlier Gemini version. The command line and CSV columns are
unchanged, so `crawler/intake.py` needs no changes.

## Setup

```bash
cd rfp_shredder
python -m pip install -r requirements.txt
copy .env.example .env        # then put your ANTHROPIC_API_KEY in .env
```

The watcher runs `shred.py` from its own folder, so the `.env` must sit next to
`shred.py`.

## Run by hand

```bash
python shred.py path\to\solicitation.pdf --csv out\matrix.csv
```

Options: `--model` (default `claude-opus-5-5`), `--effort` (default `high`;
`medium` or `low` cost less on simple notices).

PDFs over about 22 MB must be split first (the API takes 32 MB per request, and
the file is base64-encoded).

Output is a DRAFT for human review. Verify against the solicitation before
using it in a proposal.

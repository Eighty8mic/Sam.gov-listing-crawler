"""
Document intake for watched solicitations: download SAM.gov attachments and run the
RFP shredder on any PDFs to produce a compliance matrix.

Used by watcher.py when a watched solicitation posts new documents. Designed to fail
soft — any download/shred error is logged and skipped; it never breaks the watch alert.
"""
import os
import re
import subprocess
import sys

import requests

DOWNLOAD_TIMEOUT = 60   # seconds per file
SHRED_TIMEOUT = 900     # seconds per PDF (Claude call; long solicitations at high effort can take several minutes)


def _filename_from_headers(headers, fallback):
    cd = headers.get("Content-Disposition", "") or ""
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^"\r\n;]+)"?', cd)
    name = (m.group(1).strip() if m else fallback) or fallback
    return re.sub(r'[\\/:*?"<>|]+', "_", name)  # sanitize for the filesystem


def download_resources(api_key, resource_links, dest_dir, logger):
    """Download each resourceLink to dest_dir. Returns the list of saved file paths."""
    os.makedirs(dest_dir, exist_ok=True)
    saved = []
    for i, link in enumerate(resource_links or []):
        sep = "&" if "?" in link else "?"
        url = f"{link}{sep}api_key={api_key}"
        try:
            r = requests.get(url, timeout=DOWNLOAD_TIMEOUT, stream=True)
            r.raise_for_status()
        except requests.RequestException as e:
            logger.error("Resource download failed: %s", str(e).replace(api_key, "***") if api_key else str(e))
            continue
        try:
            fname = _filename_from_headers(r.headers, f"resource_{i + 1}")
            path = os.path.join(dest_dir, fname)
            with open(path, "wb") as fh:
                for chunk in r.iter_content(chunk_size=8192):
                    fh.write(chunk)
            saved.append(path)
            logger.info("Downloaded %s", fname)
        finally:
            r.close()
    return saved


def shred_pdf(shredder_script, pdf_path, csv_out, logger):
    """Run shred.py (separate project) on a PDF. Returns csv_out on success, else None."""
    script = os.path.abspath(shredder_script)
    if not os.path.exists(script):
        logger.error("Shredder script not found: %s", script)
        return None
    cmd = [sys.executable, script, os.path.abspath(pdf_path), "--csv", os.path.abspath(csv_out)]
    try:
        proc = subprocess.run(
            cmd, cwd=os.path.dirname(script),  # so shred.py's load_dotenv() finds its own .env
            capture_output=True, text=True, timeout=SHRED_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        logger.error("Shredder timed out on %s", os.path.basename(pdf_path))
        return None
    if proc.returncode != 0:
        logger.error("Shredder failed on %s: %s",
                     os.path.basename(pdf_path), (proc.stderr or proc.stdout or "")[-300:])
        return None
    if os.path.exists(csv_out):
        logger.info("Shredded %s -> %s", os.path.basename(pdf_path), os.path.basename(csv_out))
        return csv_out
    return None


def process_new_documents(api_key, notice, dest_dir, shredder_script, logger):
    """Download a notice's attachments and shred each PDF. Returns {downloaded, matrices}."""
    downloaded = download_resources(api_key, notice.get("resourceLinks") or [], dest_dir, logger)
    matrices = []
    for path in downloaded:
        if path.lower().endswith(".pdf"):
            base = os.path.splitext(os.path.basename(path))[0]
            csv_out = os.path.join(dest_dir, f"{base}_matrix.csv")
            result = shred_pdf(shredder_script, path, csv_out, logger)
            if result:
                matrices.append(result)
    return {"downloaded": downloaded, "matrices": matrices}

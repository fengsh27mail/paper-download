---
name: paper-download
description: Batch-download academic paper PDFs by PMID or DOI from PubMed Central, Europe PMC, Unpaywall, and Sci-Hub. Use when the user wants to download papers/literature/PDFs, gives PMID numbers or DOI identifiers (e.g. 10.1038/..., doi:10.xxx/yyy, https://doi.org/...), asks to fetch a paper PDF, or wants a literature downloader. Supports mixed PMID+DOI lists, single IDs, or a list file.
---

# Paper Download (PMID + DOI)

Download academic paper PDFs given PMIDs and/or DOIs. Works on a plain laptop — no server, no institutional VPN required for open-access sources.

## When to use

Trigger this skill when the user:
- Gives one or more PMIDs (pure digits, e.g. `34997313`) or DOIs (e.g. `10.1038/s41586-021-03819-2`, `doi:10.xxx/yyy`, `https://doi.org/10.xxx/yyy`)
- Says "download this paper", "帮我下载文献", "下载这篇 PDF", "batch download these PMIDs/DOIs"
- Has a file of identifiers and wants PDFs fetched

Do NOT use for: fetching abstracts only, citation formatting, or searching for papers by title/keyword (that's a different task — search first, then come back here with IDs).

## Quick start

The downloader lives at `scripts/enhanced_download.py` relative to this SKILL.md.

### 1. Ensure dependencies

Only two packages. Check/install before first run:

```bash
python3 -c "import requests, bs4" 2>/dev/null || pip install requests beautifulsoup4
```

If `pip` is blocked (PEP 668 externally-managed), use:

```bash
pip install --user requests beautifulsoup4
# or
python3 -m venv .venv && .venv/bin/pip install requests beautifulsoup4
```

### 2. Run

```bash
# Single DOI
python3 scripts/enhanced_download.py "10.1038/s41586-021-03819-2"

# Mixed IDs on the command line
python3 scripts/enhanced_download.py 34997313 "10.1093/nar/gkaa1074"

# A list file (one ID per line, PMID and DOI can be mixed)
python3 scripts/enhanced_download.py my_ids.txt -o ./papers

# Custom output dir / parallelism / politeness delay
python3 scripts/enhanced_download.py my_ids.txt -o ~/Downloads/papers -w 2 -d 2.0
```

### 3. Collect results

Output lands in the directory given by `-o` (default `./enhanced_downloads`):

```
enhanced_downloads/
├── pdfs/                    # PMID_34997313.pdf  or  DOI_10.1038_s41586-....pdf
├── logs/                    # detailed run log
├── enhanced_results.csv     # per-paper status table
└── enhanced_report_*.txt    # summary + failure list
```

Always read `enhanced_results.csv` after the run and tell the user:
- how many succeeded / failed (with the percentage)
- which source each success came from (PMC / EuropePMC / Unpaywall / Sci-Hub)
- the failed IDs with reasons

## Input format

Auto-detected per line — no need to tell the tool which is which:

```
34997313                                      # PMID
10.1038/s41586-021-03819-2                    # DOI
doi:10.1093/nar/gkaa1074                      # DOI with prefix
https://doi.org/10.1016/j.cell.2021.04.001    # DOI as URL
# full-line comment
10.1186/s12864-020-07298-7   # trailing comment ok
```

- Blank lines and `#` comments are ignored
- Comma / semicolon / tab separated values on one line are also accepted
- Duplicates are auto-removed
- If the user pastes IDs into chat, just collect them and pass as CLI args (or write a temp file if > ~20)

## How the tool resolves sources

In priority order per paper:

1. **PMC** — if a PMCID can be resolved (from PMID or DOI via NCBI ID converter)
2. **Europe PMC** — same PMCID fallback
3. **Unpaywall** — needs a DOI; finds legal open-access PDFs
4. **Sci-Hub** — tries multiple mirrors with DOI first, then PMID

For a DOI with no PubMed record, it still downloads via Unpaywall / Sci-Hub, and gets metadata from Crossref. Filenames are `PMID_<id>.pdf` when a PMID exists, otherwise `DOI_<sanitized-doi>.pdf`.

## Options

| Flag | Default | Meaning |
|------|---------|---------|
| `-o, --output` | `./enhanced_downloads` | output directory |
| `-w, --workers` | `2` | parallel threads (keep 1–3) |
| `-d, --delay` | `2.0` | seconds between requests per thread |

For large batches (100+), recommend `-w 2 -d 2.0` and running in the background:

```bash
nohup python3 scripts/enhanced_download.py ids.txt -o ./papers > dl.log 2>&1 &
```

## Expected success rate

~40–60% overall. Higher for open-access / PMC-deposited papers. Common failure reasons:
- Paywalled and no OA copy exists
- Very new papers not yet in Sci-Hub
- Sci-Hub mirrors blocked in the user's region (user may need a VPN; say so, don't try to circumvent)

Report failures honestly — do not claim a download succeeded unless the CSV says so and the PDF exists on disk.

## Politeness & legality

- This is for personal academic research. Say this if the user seems to be doing bulk commercial harvesting.
- Do not raise `-w` above 3 or lower `-d` below 1.0 — that risks rate-limiting NCBI and everyone else.
- Prefer legitimate OA sources (PMC, Unpaywall) — the tool already tries those first.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| `No module named 'bs4'` | `pip install beautifulsoup4` |
| All Sci-Hub fail | mirrors change often; user may need VPN; see `scripts/enhanced_download.py` `scihub_mirrors` list |
| `无法识别的标识符` | not a PMID (digits) or DOI (`10.xxxx/...`) — check for typos / missing prefix |
| Very slow | lower `-w` to 1, raise `-d` to 3.0 |
| Output CSV empty successes | check `logs/` for the real error; often network blocked |

## Updating Sci-Hub mirrors

Edit `scihub_mirrors` near the top of `scripts/enhanced_download.py` if all mirrors fail. Check <https://sci-hub.now.sh/> for currently-live mirrors. Keep the change local unless the user asks to update the repo.

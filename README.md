# paper-download

A Claude Code skill + standalone script for batch-downloading academic paper PDFs by **PMID** and/or **DOI**.

No server needed. Works on a laptop. Sources, in priority order:

1. PubMed Central (PMC)
2. Europe PMC
3. Unpaywall (legal open-access)
4. Sci-Hub (multi-mirror fallback)

```
paper-download/
├── SKILL.md                 # Claude Code skill definition
├── scripts/
│   └── enhanced_download.py # the downloader
├── examples/
│   └── example_ids.txt
├── requirements.txt
└── README.md
```

---

## Install as a Claude Code skill

```bash
# personal skill (available in all your projects)
git clone https://github.com/<you>/paper-download ~/.claude/skills/paper-download

# or project-level skill (only in one project)
git clone https://github.com/<you>/paper-download /path/to/project/.claude/skills/paper-download
```

Then in Claude Code just say:

> 下载这些文献：10.1038/s41586-021-03819-2, 34997313
>
> or
>
> /paper-download my_ids.txt

Claude will install deps if needed, run the script, and report success/failure per paper.

---

## Standalone (no Claude Code)

```bash
pip install -r requirements.txt

# one DOI
python3 scripts/enhanced_download.py "10.1038/s41586-021-03819-2"

# mixed IDs
python3 scripts/enhanced_download.py 34997313 "doi:10.1093/nar/gkaa1074"

# a file of IDs
python3 scripts/enhanced_download.py examples/example_ids.txt -o ./papers
```

### Input file format

```
34997313                                      # PMID
10.1038/s41586-021-03819-2                    # DOI
doi:10.1093/nar/gkaa1074                      # DOI with prefix
https://doi.org/10.1016/j.cell.2021.04.001    # DOI as URL
# comments and blank lines are ignored
```

PMIDs and DOIs can be mixed freely. Duplicates are removed automatically.

### Options

| Flag | Default | Meaning |
|------|---------|---------|
| `-o, --output` | `./enhanced_downloads` | output directory |
| `-w, --workers` | `2` | parallel threads (keep 1–3) |
| `-d, --delay` | `2.0` | seconds between requests per thread |

### Output

```
papers/
├── pdfs/                     # PMID_34997313.pdf or DOI_10.1038_s41586-....pdf
├── logs/                     # run log
├── enhanced_results.csv      # per-paper status
└── enhanced_report_*.txt     # summary
```

`enhanced_results.csv` columns: `input_id, id_type, pmid, doi, title, authors, journal, pub_date, pmcid, success, source, filepath, error`

---

## Notes

- **Success rate** ~40–60%, depending on open-access status.
- **Rate limits**: defaults (`-w 2 -d 2.0`) respect NCBI's limits. Don't go faster.
- **Sci-Hub mirrors** change over time. If all fail, update `scihub_mirrors` in `scripts/enhanced_download.py` (see <https://sci-hub.now.sh/>) or use a VPN.
- **Legality**: for personal academic research only. Prefer legitimate OA channels (PMC, Unpaywall) — the tool already tries those first. Respect copyright.

## Requirements

- Python 3.7+
- `requests`, `beautifulsoup4` (see `requirements.txt`)
- Outbound HTTPS access

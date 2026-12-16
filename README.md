# ClauseCompass

Indonesian contract-clause risk agent traced with Sentry Agent Tracing.

The bug: `scan_clause_v1` read only the first 280 characters of a 476-character trap clause, so the agent rated it **RENDAH** (low risk) without seeing the dangerous second half. Version 2 scans in chunks, reads the full clause, and correctly rates it **TINGGI** (high risk) with a score of 16.

## Run

Set `SENTRY_DSN` in your environment, then run:

```bash
python run_eval.py
```

Article: https://dev.to/ilhamzjr/my-clause-agent-said-low-risk-sentrys-tool-span-showed-it-never-read-the-dangerous-half-22ll

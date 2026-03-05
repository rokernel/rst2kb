# Troubleshooting

## Upload returns `400` with `"[ERROR: Error uploading file]"`

Likely cause: empty text payload or backend parser rejection.

What to check:

1. File size in `output/txt/...`.
2. Matching `upload_report.json` entry.
3. Open WebUI container logs around request timestamp.

Current behavior:

- Empty files are skipped before upload (`status = "skipped"`, `error = "empty text content"`).

## Attach returns `400` duplicate content

Likely cause: two different source files produce identical normalized text.

Current behavior:

- Duplicate content in the same upload run is skipped before API calls.

Recommendation:

- Keep one canonical source page for repeated index placeholders.
- Enrich index pages so they are semantically unique when required.

## Missing API key

Error:

```text
ERROR: Missing API key in environment variable OPENWEBUI_API_KEY
```

Fix:

```bash
export OPENWEBUI_API_KEY="<token>"
```

Fish shell:

```fish
set -Ux OPENWEBUI_API_KEY "<token>"
```

## Polling timeout

Error:

```text
processing status polling timed out
```

Fix options:

- Increase `--poll-timeout`.
- Increase `--poll-interval` if API is rate-limited.
- Check Open WebUI and tika health.

## Manifest issues

- `manifest missing 'files' list`: regenerate export output.
- `text file not found for txt_rel`: verify `output/txt/` has expected layout.
- `txt_rel resolves outside txt root`: invalid or unsafe manifest path.

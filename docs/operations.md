# Operations Runbook

## Requirements

- Python 3.12+
- `uv`
- Running Open WebUI instance
- API key in environment (`OPENWEBUI_API_KEY`)
- Existing knowledge base ID

## 1) Install dependencies

```bash
uv sync
```

## 2) Export from RST source

```bash
uv run python rst2kb.py export \
  --source "$HOME/doc" \
  --output /tmp/owui-rag
```

Expected terminal output:

```text
DONE discovered=<n> converted=<n> skipped=<n> failed=<n>
```

## 3) Upload to Open WebUI knowledge base

```bash
export OPENWEBUI_API_KEY="<your-token>"
uv run python rst2kb.py upload \
  --output /tmp/owui-rag \
  --openwebui-url http://localhost:3000 \
  --knowledge-id <kb-id> \
  --poll-interval 0.2 \
  --poll-timeout 120
```

Expected terminal output:

```text
UPLOAD attached=<n> failed=<n>
```

## 4) Validate results

1. Check report file:
   - `/tmp/owui-rag/upload_report.json`
2. Verify summary:
   - `attached` should match expected non-empty, non-duplicate entries
   - `failed` should be `0` in a healthy run
3. Inspect skipped entries:
   - empty content: `error = "empty text content"`
   - duplicate content in batch: `error` contains `duplicate content in upload batch`

## 5) Test suite

```bash
uv run python -m unittest -v rst2kb_test
```

## Retry strategy

- If upload fails, keep `manifest.json` and `upload_report.json`.
- Retry only failed entries after inspecting their cause.
- If Open WebUI reports duplicate content at attach time, keep one canonical file and skip equivalent duplicates.

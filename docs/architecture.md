# Architecture

## Purpose

`rst2kb` converts a large RST tree into Open WebUI-ready text files, then uploads them to a knowledge base with processing-state polling and attach operations.

## Component diagram

```mermaid
flowchart LR
  A[RST source tree] --> B[export command]
  B --> C[preprocess RST\ninclude/literalinclude handling]
  C --> D[docutils text conversion]
  D --> E[output/txt/**/*.txt]
  D --> F[manifest.json]

  E --> G[upload command]
  F --> G

  G --> H[POST /api/v1/files/]
  H --> I[GET /api/v1/files/{id}/process/status]
  I --> J[POST /api/v1/knowledge/{kb_id}/file/add]
  J --> K[upload_report.json]
```

## Sequence diagram

```mermaid
sequenceDiagram
  participant U as User
  participant S as Script
  participant OW as Open WebUI API

  U->>S: export --source <rst_root> --output <out>
  S->>S: discover .rst files
  S->>S: preprocess + convert to plain text
  S->>S: write txt + manifest.json

  U->>S: upload --output <out> --knowledge-id <id>
  loop each manifest file entry
    S->>S: skip if manifest entry already has error
    S->>S: skip if txt content empty
    S->>S: skip if content hash already seen in this batch
    S->>OW: POST /api/v1/files/
    OW-->>S: file_id
    loop until complete/error/timeout
      S->>OW: GET /api/v1/files/{file_id}/process/status
      OW-->>S: status
    end
    S->>OW: POST /api/v1/knowledge/{id}/file/add
    OW-->>S: attach response
  end
  S->>S: write upload_report.json
```

## Design choices

- Upload is split into `upload -> poll -> attach` to avoid attaching before Open WebUI finishes processing.
- Empty text payloads are skipped because Open WebUI can reject them with upload `400`.
- Duplicate content in the same run is skipped to avoid duplicate-content attach failures.
- Per-file status is always persisted in `upload_report.json` for audit and retry workflows.

# Documentation

This folder contains operational and technical documentation for `rst2kb`.

## Files

- `architecture.md`: component model and data flow
- `operations.md`: end-to-end runbook, including validation steps
- `troubleshooting.md`: known errors and what to do next
- `changelog.md`: PR-ready change summary
- `diagrams/architecture.mmd`: Mermaid source diagram

## Quick path

1. Run export from your RST source tree.
2. Create or choose an Open WebUI knowledge base.
3. Run upload from the export output folder.
4. Validate `upload_report.json` and knowledge file count in Open WebUI.

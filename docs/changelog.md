# Changelog

## 2026-03-05

### Added

- Documentation set under `docs/`:
  - `docs/README.md`
  - `docs/architecture.md`
  - `docs/operations.md`
  - `docs/troubleshooting.md`
  - `docs/diagrams/architecture.mmd`

### Changed

- Upload flow now skips empty text payloads instead of failing the run.
- Upload flow now skips duplicate content within the same upload batch.
- Added upload tests for:
  - empty text file skip behavior
  - duplicate-content skip behavior

### Operational impact

- Full upload runs are more reliable against Open WebUI duplicate-content and empty-file API failures.
- Upload reports now explicitly include skipped entries for these two cases.

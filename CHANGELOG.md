# Changes

## 0.2.1

- Fixed YAML quoting for the Windows GUI dependency installation. The 0.2.0 workflow failed to parse before jobs started.
- Release preflight now parses the workflow with PyYAML. Branch pushes and pull requests run CI without a second tag-only run.

## 0.2.0

- Added a separate GPLv3 Windows dashboard with compact layouts, status filters, read-only quota lookup and receipt review handoff.
- Added local MCP and skill registration, safe reinstallation, a desktop shortcut and reproducible split source packages.
- Verified GUI navigation against a disposable real task database. Added a dependency-only cache for the Windows GUI CI job.
- Existing installations and private task data remain separate.

## 0.1.0

- Added a Windows-first Codex task queue with separate return and review, six MCP tools and an offline CLI demo.
- Added one-turn Hermes and DSH adapters with per-endpoint OpenCode Go quota checks. Text-only responses retain an explicit missing-evidence marker.
- Added named local download, Python and process-monitor recipes. Model calls are unnecessary while waiting.
- Added offline unit and integration coverage plus a staged-file privacy check for Windows and Linux CI.
- Preview limitations include default Windows profile layouts, no automatic project write-back, and provider-dependent response formatting.

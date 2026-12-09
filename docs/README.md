# Documentation Index

Start with the project [README](../README.md) for setup and usage.

## Architecture
- [architecture.md](architecture.md): system architecture, sites, rules, verdict logic and code layout.

## 3D soilworks pipelines
- [pipelines/huntington.md](pipelines/huntington.md): Huntington Apartments (Zone 4) pipeline.
- [pipelines/zone1.md](pipelines/zone1.md): Zone 1 civil dual-camera pipeline.
- [pipelines/depth-benchmark.md](pipelines/depth-benchmark.md): metric depth model benchmark and groundworks.

## Reports
- [reports/](reports/): curated benchmark reports referenced by the pipeline docs.

## Prompts
- [prompts/opencode-blender-mcp.md](prompts/opencode-blender-mcp.md): OpenCode + Blender MCP benchmark prompt.

## Archive
Superseded documents describing an earlier design. Kept for history only.
- [archive/ORIGINAL_REQUEST.md](archive/ORIGINAL_REQUEST.md)
- [archive/TEST_INFRA.md](archive/TEST_INFRA.md)
- [archive/agentic-workflow.md](archive/agentic-workflow.md): the earlier ADK agent design.
- [archive/agentic-workflow-simple.md](archive/agentic-workflow-simple.md)

## Maintenance
Check links in all markdown files:

```powershell
python scripts/tools/check_doc_links.py
```

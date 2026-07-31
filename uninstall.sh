#!/usr/bin/env bash
# experience-graph MCP 등록 해제. (repo/venv 는 남김 — 필요시 수동 삭제)
#   PROJECT_DIR=/home/ccc/el34/bastion ./uninstall.sh
set -euo pipefail
PROJECT_DIR=${PROJECT_DIR:-$(pwd)}
py=$(command -v python3)

"$py" - "$PROJECT_DIR" <<'PY'
import json, os, sys
proj = sys.argv[1]
# .mcp.json 에서 experience-graph 제거
mp = os.path.join(proj, ".mcp.json")
if os.path.isfile(mp):
    d = json.load(open(mp, encoding="utf-8"))
    if d.get("mcpServers", {}).pop("experience-graph", None) is not None:
        json.dump(d, open(mp, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
        print("  ✓ .mcp.json 에서 experience-graph 제거")
# settings.json 에서 inject_eg 훅 제거
sp = os.path.join(proj, ".claude", "settings.json")
if os.path.isfile(sp):
    d = json.load(open(sp, encoding="utf-8"))
    ups = d.get("hooks", {}).get("UserPromptSubmit", [])
    new = [g for g in ups if not any("inject_eg.py" in h.get("command","") for h in g.get("hooks",[]))]
    if len(new) != len(ups):
        d["hooks"]["UserPromptSubmit"] = new
        json.dump(d, open(sp, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
        print("  ✓ settings.json 에서 EG 훅 제거")
print("완료. (CLAUDE.md 는 수동 확인)")
PY

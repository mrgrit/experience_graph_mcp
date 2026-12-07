#!/usr/bin/env python3
"""Claude Code UserPromptSubmit 훅 — Experience Graph 자동 주입.

bastion 의 "모든 LLM 호출은 KG 사전참조를 받는다" 규칙을 Claude Code 에서 재현한다.
사용자 프롬프트를 받아 EG 를 검색하고, 관련 과거 경험/정책/플레이북을 컨텍스트에 추가한다.
실패 시 조용히 통과(프롬프트를 막지 않음) — bastion 의 silent fallback 과 동일.

.claude/settings.json 에 아래처럼 등록:
  "hooks": { "UserPromptSubmit": [ { "hooks": [
    { "type": "command", "command": "python3 /ABS/PATH/experience_graph_mcp/hooks/inject_eg.py" }
  ] } ] }
"""
from __future__ import annotations

import json
import os
import sys

# repo 루트를 path 에 추가 (eg_mcp 패키지 import 용)
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    prompt = (payload or {}).get("prompt", "") or ""
    if not prompt.strip():
        return 0

    eg_mode = os.environ.get("EG_MODE", "full")  # off|playbook|experience|full (ablation)
    if eg_mode == "off":
        return 0

    try:
        from eg_mcp.bootstrap import bootstrap
        bootstrap()
        from bastion.kg_context import get_builder, KGContextBuilder  # type: ignore

        result = get_builder().build(prompt, eg_mode=eg_mode)
        if result and result.get("anchors"):
            result["anchors"] = [a for a in result["anchors"] if not str(a.get("label", "")).startswith("verified:")]
        md = KGContextBuilder.format(result, char_budget=2800)
        hits = (result or {}).get("_metrics", {}).get("hits", 0)
    except Exception:
        return 0  # silent fallback

    try:   # 검증된 경험(통과한 실행의 절차)을 앞에 둔다
        from eg_mcp import verified
        from eg_mcp.bootstrap import graph_db_path
        found = verified.search_verified(graph_db_path(), query=prompt, limit=2) if eg_mode in ("full", "experience") else []
        proven = verified.format_verified(found, char_budget=4000)
        hits += len(found)
    except Exception:
        proven = ""
    md = "\n\n".join(part for part in (proven, md) if part)

    if md:
        # UserPromptSubmit 훅의 stdout 은 그대로 컨텍스트에 추가된다.
        print(f"## Experience Graph 사전참조 (hits={hits})\n{md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

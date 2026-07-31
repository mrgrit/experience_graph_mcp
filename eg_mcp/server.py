"""Experience Graph MCP 서버.

bastion 의 Experience Graph(장기 메모리, EG)와 11개 보안 Skill 을 MCP 도구로 노출한다.
Claude Code(또는 임의의 MCP 클라이언트)가 하네스가 되고, EG 는 대화 밖에 지속되는
장기 컨텍스트로서 그대로 유지된다.

도구:
  EG      : eg_search, eg_record_task, eg_record_finding, eg_record_observation, eg_stats
  Skill   : skill_list, skill_preview, skill_run

실행:  python -m eg_mcp.server   (stdio transport)
"""
from __future__ import annotations

from typing import Any

# ── mcp SDK 버전 호환 (1.x FastMCP / 2.x MCPServer 모두 지원) ──
try:
    from mcp.server import MCPServer as _Server   # mcp>=2.0
except ImportError:                                # pragma: no cover
    from mcp.server.fastmcp import FastMCP as _Server  # mcp 1.x

try:
    from mcp.types import ToolAnnotations
except Exception:  # pragma: no cover
    ToolAnnotations = None  # type: ignore

from .bootstrap import bootstrap, graph_db_path

bootstrap()  # PYTHONPATH + 더미 env

mcp = _Server("experience-graph")


def tool(*, readonly: bool = False, destructive: bool = False):
    """버전 무관 tool 데코레이터. 지원되면 read-only/destructive 힌트를 붙여
    Claude Code 승인 UX 가 위험 도구(skill_run)를 구분하도록 한다."""
    kw: dict = {}
    if ToolAnnotations is not None:
        kw["annotations"] = ToolAnnotations(
            readOnlyHint=readonly, destructiveHint=destructive
        )
    try:
        return mcp.tool(**kw)
    except TypeError:  # 이 버전이 annotations 미지원
        return mcp.tool()


# ─────────────────────────── Experience Graph ───────────────────────────
@tool(readonly=True)
def eg_search(query: str, eg_mode: str = "full", char_budget: int = 2800) -> str:
    """Experience Graph(장기 메모리)를 조회해 관련 과거 경험/정책/플레이북/자산/앵커를
    system-prompt 에 넣기 좋은 markdown 으로 반환한다. 새 작업 착수 전에 먼저 호출할 것.

    eg_mode: off | playbook | experience | full (bastion ablation 과 동일, 운영 기본 full)
    """
    from bastion.kg_context import get_builder, KGContextBuilder  # type: ignore

    result = get_builder().build(query, eg_mode=eg_mode)
    md = KGContextBuilder.format(result, char_budget=char_budget)
    hits = (result or {}).get("_metrics", {}).get("hits", 0)
    if not md:
        return f"(Experience Graph 히트 없음 · query={query!r})"
    return f"<!-- EG hits={hits} mode={eg_mode} -->\n{md}"


@tool()
def eg_record_task(task_message: str, skills_used: list[str] | None = None,
                   mitre_ids: list[str] | None = None, success: bool = True,
                   score: float = 0.0, evidence_excerpt: str = "",
                   session_id: str = "", asset_ids: list[str] | None = None) -> str:
    """완료된 작업의 결과를 Experience Graph 에 장기 보존한다(다음 세션에서 재사용됨)."""
    from bastion.kg_recorder import get_recorder  # type: ignore

    node_id = get_recorder().record_task_outcome(
        task_message=task_message, skills_used=skills_used or [],
        mitre_ids=mitre_ids or [], success=success, score=score,
        evidence_excerpt=evidence_excerpt, source="claude-code",
        session_id=session_id, asset_ids=asset_ids or [],
    )
    return node_id or "(기록 안 됨: task_message 비어있음)"


@tool()
def eg_record_finding(category: str, severity: str, evidence: str,
                      mitre_id: str = "", suggested_action: str = "") -> str:
    """탐지/취약점 등 finding 을 Experience Graph 에 기록한다."""
    from bastion.kg_recorder import get_recorder  # type: ignore

    node_id = get_recorder().record_finding(
        category=category, severity=severity, evidence=evidence,
        mitre_id=mitre_id, suggested_action=suggested_action, source="claude-code",
    )
    return node_id or "(기록 안 됨: category 비어있음)"


@tool()
def eg_record_observation(asset_id: str, observation_type: str, evidence: str) -> str:
    """자산에 대한 관찰(observation)을 Experience Graph 에 기록한다."""
    from bastion.kg_recorder import get_recorder  # type: ignore

    node_id = get_recorder().record_observation(
        asset_id=asset_id, observation_type=observation_type,
        evidence=evidence, source="claude-code",
    )
    return node_id or "(기록 안 됨: asset_id/observation_type 비어있음)"


@tool(readonly=True)
def eg_stats() -> dict:
    """Experience Graph 의 노드/엣지 통계와 DB 경로를 반환한다."""
    from bastion.graph import get_graph  # type: ignore

    db = graph_db_path()
    try:
        s = get_graph(db).stats()
    except Exception as e:  # noqa: BLE001
        s = {"error": str(e)}
    return {"db_path": db, "stats": s}


# ─────────────────────────────── Skills ─────────────────────────────────
@tool(readonly=True)
def skill_list() -> list[dict]:
    """bastion 의 보안 Skill 목록(이름·설명·대상·승인필요 여부)을 반환한다."""
    from bastion.skills import SKILLS  # type: ignore

    return [
        {
            "name": name,
            "description": s.get("description", ""),
            "target_vm": s.get("target_vm", "auto"),
            "requires_approval": bool(s.get("requires_approval")),
        }
        for name, s in SKILLS.items()
    ]


@tool(readonly=True)
def skill_preview(name: str, params: dict[str, Any] | None = None) -> dict:
    """Skill 을 실행하지 않고 실제 명령·대상·위험도(LOW/MEDIUM/HIGH)를 미리 본다.
    파괴적 Skill(configure_nftables/deploy_rule/shell) 실행 전 반드시 확인할 것."""
    from bastion import INTERNAL_IPS  # type: ignore
    from bastion.skills import preview_skill  # type: ignore

    return preview_skill(name, params or {}, INTERNAL_IPS)


@tool(destructive=True)
def skill_run(name: str, params: dict[str, Any] | None = None) -> dict:
    """bastion Skill 을 실제 실행한다(SubAgent A2A/SSH 경유). 위험 Skill 은 skill_preview 로
    먼저 검토하라. LLM 이 필요한 Skill(analyze_logs 등)은 이 래퍼에선 동작하지 않는다 —
    분석은 Claude 가 직접 수행하고, 여기선 인프라 Skill(probe/scan/check_*/nftables/shell)을 쓴다."""
    from bastion import INTERNAL_IPS  # type: ignore
    from bastion.skills import execute_skill  # type: ignore

    return execute_skill(name, params or {}, INTERNAL_IPS)


def main() -> None:
    mcp.run()  # stdio


if __name__ == "__main__":
    main()

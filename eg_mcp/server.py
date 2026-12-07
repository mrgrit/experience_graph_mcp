"""Experience Graph MCP 서버.

bastion 의 Experience Graph(장기 메모리, EG)와 11개 보안 Skill 을 MCP 도구로 노출한다.
Claude Code(또는 임의의 MCP 클라이언트)가 하네스가 되고, EG 는 대화 밖에 지속되는
장기 컨텍스트로서 그대로 유지된다.

도구:
  EG      : eg_search, eg_record_verified, eg_record_task, eg_record_finding, eg_record_observation, eg_stats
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
    if result and result.get("anchors"):      # 검증된 경험은 아래에서 절차째로 보여 주므로 여기서는 뺀다
        result["anchors"] = [a for a in result["anchors"] if not str(a.get("label", "")).startswith("verified:")]
    md = KGContextBuilder.format(result, char_budget=char_budget)
    hits = sum(len((result or {}).get(k) or []) for k in ("concepts", "policies", "playbooks", "assets", "anchors"))
    # 검증된 경험(채점·판정을 통과한 실행의 절차)을 먼저 보여 준다. 자기 보고 기록보다 믿을 수 있다.
    proven = ""
    if eg_mode in ("full", "experience"):
        try:
            from . import verified
            found = verified.search_verified(graph_db_path(), query=query, limit=3)
            proven = verified.format_verified(found, char_budget=max(char_budget, 4000))
            hits += len(found)
        except Exception:  # noqa: BLE001 — 조회 실패가 작업을 막지 않는다
            proven = ""
    md = "\n\n".join(part for part in (proven, md) if part)
    if not md:
        return f"(Experience Graph 히트 없음 · query={query!r})"
    return f"<!-- EG hits={hits} mode={eg_mode} -->\n{md}"


@tool()
def eg_record_verified(task_id: str, task: str, procedure: list[str], verifier: str, score: float, total: float,
                       ticket: str, agent: str = "", tags: list[str] | None = None, lesson: str = "") -> str:
    """검증기가 통과시킨 작업을 절차와 함께 Experience Graph 에 남긴다(다음 작업이 '검증된 경험'으로 받는다).

    score/total 과 procedure 는 검증기(채점기·판정 서비스)가 낸 그대로여야 하고, ticket 은 검증기가 그 판정에 붙인
    서명이다. 통과하지 않았거나(score != total) 서명이 맞지 않으면 기록하지 않는다. 스스로 판단한 성공은
    eg_record_task 로 남긴다(검증되지 않은 기록으로 취급된다)."""
    import os

    from . import verified

    key_file = os.environ.get("EG_VERIFIER_KEY_FILE", "")
    if not key_file or not os.path.isfile(key_file):
        return "(기록 안 됨: 검증기 키 파일 EG_VERIFIER_KEY_FILE 이 없다 — 검증된 기록은 검증기의 서명이 있어야 한다)"
    with open(key_file, "rb") as handle:
        key = handle.read().strip()
    try:
        anchor = verified.record_verified(graph_db_path(), task_id=task_id, task=task, procedure=procedure, verifier=verifier,
                                          score=score, total=total, agent=agent, tags=tags or [], lesson=lesson, key=key, signed=ticket)
    except verified.NotVerified as error:
        return f"(기록 안 됨: {error})"
    return anchor or "(이미 같은 절차가 기록되어 있음)"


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
    try:
        from . import verified
        proven = verified.stats(db)
    except Exception as e:  # noqa: BLE001
        proven = {"error": str(e)}
    return {"db_path": db, "stats": s, "verified_experience": proven}


# ─────────────────────────────── Skills ─────────────────────────────────
# EG_SKILLS=off 이면 Skill 도구(skill_run 은 셸·SSH 실행을 포함한다)를 내놓지 않는다 — 장기 메모리만 쓰는 곳,
# 에이전트에게 셸을 주지 않는 곳(xOC Range Joint Force 등)에서 쓴다.
import os as _os

_SKILLS = _os.environ.get("EG_SKILLS", "on").lower() != "off"


def _skill_tool(**kw):
    return tool(**kw) if _SKILLS else (lambda function: function)


@_skill_tool(readonly=True)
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


@_skill_tool(readonly=True)
def skill_preview(name: str, params: dict[str, Any] | None = None) -> dict:
    """Skill 을 실행하지 않고 실제 명령·대상·위험도(LOW/MEDIUM/HIGH)를 미리 본다.
    파괴적 Skill(configure_nftables/deploy_rule/shell) 실행 전 반드시 확인할 것."""
    from bastion import INTERNAL_IPS  # type: ignore
    from bastion.skills import preview_skill  # type: ignore

    return preview_skill(name, params or {}, INTERNAL_IPS)


@_skill_tool(destructive=True)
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

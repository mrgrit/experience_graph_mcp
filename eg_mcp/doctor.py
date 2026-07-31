"""설치/연결 진단 — `python -m eg_mcp.doctor`.

강의실 호스트에서 셋업이 맞는지 한 번에 점검한다:
  - mcp SDK 버전
  - bastion 소스 import
  - Experience Graph DB 경로 + 통계
  - EG 검색 왕복(round-trip)
  - Skill 레지스트리 로드
"""
from __future__ import annotations

import sys


def _ok(msg: str) -> None:
    print(f"  \033[32m✓\033[0m {msg}")


def _bad(msg: str) -> None:
    print(f"  \033[31m✗\033[0m {msg}")


def main() -> int:
    fail = 0
    print("experience_graph_mcp doctor")

    # 1) mcp SDK
    try:
        import importlib.metadata as md
        ver = md.version("mcp")
        try:
            from mcp.server import MCPServer  # noqa: F401
            api = "MCPServer (2.x)"
        except ImportError:
            from mcp.server.fastmcp import FastMCP  # noqa: F401
            api = "FastMCP (1.x)"
        _ok(f"mcp SDK {ver} — {api}")
    except Exception as e:  # noqa: BLE001
        _bad(f"mcp SDK: {e}"); fail += 1

    # 2) bastion import
    try:
        from .bootstrap import bootstrap, graph_db_path
        src = bootstrap()
        _ok(f"bastion 소스: {src}")
    except Exception as e:  # noqa: BLE001
        _bad(f"bastion 소스 import 실패: {e}")
        print("     → 환경변수 BASTION_SRC 를 bastion 의 src 경로로 지정하세요.")
        return 1

    # 3) DB + stats
    try:
        from bastion.graph import get_graph  # type: ignore
        db = graph_db_path()
        s = get_graph(db).stats()
        _ok(f"Experience Graph DB: {db}")
        print(f"     nodes={s.get('total_nodes')} edges={s.get('total_edges')}")
    except Exception as e:  # noqa: BLE001
        _bad(f"EG DB: {e}"); fail += 1

    # 4) EG 검색 왕복
    try:
        from bastion.kg_context import get_builder  # type: ignore
        r = get_builder().build("health check probe", eg_mode="full")
        _ok(f"EG 검색 OK (hits={r.get('_metrics', {}).get('hits')})")
    except Exception as e:  # noqa: BLE001
        _bad(f"EG 검색: {e}"); fail += 1

    # 5) Skill 레지스트리
    try:
        from bastion.skills import SKILLS  # type: ignore
        _ok(f"Skill {len(SKILLS)}개 로드")
    except Exception as e:  # noqa: BLE001
        _bad(f"Skill 레지스트리: {e}"); fail += 1

    print("\n결과:", "\033[32m정상\033[0m" if not fail else f"\033[31m{fail}건 실패\033[0m")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())

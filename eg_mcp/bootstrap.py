"""bastion 소스 재사용을 위한 부트스트랩.

experience_graph_mcp 는 bastion 코드를 **무수정** 으로 import 한다.
- BASTION_SRC 로 bastion 의 `src` 디렉터리(=packages 상위)를 가리킨다.
- bastion/__init__.py 가 LLM_* 환경변수를 강제하므로, 우리는 LLM 을 쓰지 않지만
  import 통과를 위해 더미 값을 채운다(Claude Code 가 두뇌이므로 실제로 호출되지 않음).
- BASTION_GRAPH_DB 를 설정하면 그 Experience Graph DB 를 공유한다.
"""
from __future__ import annotations

import os
import sys

_DONE = False


def _guess_bastion_src() -> str | None:
    # 개발 환경 기본값: el34/bastion/src (이 repo 가 el34 하위에 있을 때)
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.environ.get("BASTION_SRC", ""),
        os.path.normpath(os.path.join(here, "..", "..", "bastion", "src")),          # el34/experience_graph_mcp/eg_mcp/.. → el34/bastion/src
        os.path.normpath(os.path.join(here, "..", "..", "..", "bastion", "src")),
        "/home/ccc/el34/bastion/src",
        "/opt/ccc-src",  # bastion Dockerfile 의 COPY 대상
    ]
    for c in candidates:
        if c and os.path.isdir(os.path.join(c, "packages", "bastion")):
            return c
    return None


def bootstrap() -> str:
    """PYTHONPATH + 더미 env 를 설정하고 bastion src 경로를 반환한다."""
    global _DONE
    src = _guess_bastion_src()
    if not src:
        raise RuntimeError(
            "bastion 소스를 못 찾음. 환경변수 BASTION_SRC 에 bastion 의 src 디렉터리 경로를 지정하세요 "
            "(예: /home/ccc/el34/bastion/src)."
        )
    pkgs = os.path.join(src, "packages")
    if pkgs not in sys.path:
        sys.path.insert(0, pkgs)

    # bastion/__init__.py import 통과용 더미 (실제 LLM 호출 없음)
    os.environ.setdefault("LLM_BASE_URL", "http://unused.invalid")
    os.environ.setdefault("LLM_MANAGER_MODEL", "unused")
    os.environ.setdefault("LLM_SUBAGENT_MODEL", "unused")

    _DONE = True
    return src


def graph_db_path() -> str:
    """공유 Experience Graph DB 경로 (bastion 의 해석 로직 재사용)."""
    if not _DONE:
        bootstrap()
    from bastion.graph import _resolve_db_path  # type: ignore
    return _resolve_db_path(os.environ.get("BASTION_GRAPH_DB", ""))

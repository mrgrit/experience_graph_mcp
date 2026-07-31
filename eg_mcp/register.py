"""Claude Code 프로젝트에 experience-graph MCP 를 등록한다(idempotent).

  python -m eg_mcp.register --project /home/ccc/el34/bastion \
      --install-dir /home/ccc/el34/experience_graph_mcp \
      --bastion-src /home/ccc/el34/bastion/src [--eg-mode full] [--no-hook]

- <project>/.mcp.json         : mcpServers["experience-graph"] 추가/갱신
- <project>/.claude/settings.json : UserPromptSubmit 훅 추가(중복 방지)
- <project>/CLAUDE.md         : EG 사용 가이드(없을 때만 생성)

기존 파일의 다른 키는 보존한다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys


def _load(path: str) -> dict:
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f) or {}
        except Exception:
            bak = path + ".bak"
            os.replace(path, bak)
            print(f"  ! {path} 파싱 실패 → {bak} 로 백업하고 새로 생성")
    return {}


def _save(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def register(project: str, install_dir: str, bastion_src: str,
             eg_mode: str = "full", with_hook: bool = True) -> None:
    py = os.path.join(install_dir, ".venv", "bin", "python")
    hook = os.path.join(install_dir, "hooks", "inject_eg.py")

    # 1) .mcp.json
    mcp_path = os.path.join(project, ".mcp.json")
    mcp = _load(mcp_path)
    mcp.setdefault("mcpServers", {})["experience-graph"] = {
        "command": py,
        "args": ["-m", "eg_mcp.server"],
        "cwd": install_dir,
        "env": {"BASTION_SRC": bastion_src, "EG_MODE": eg_mode},
    }
    _save(mcp_path, mcp)
    print(f"  ✓ {mcp_path} (mcpServers.experience-graph)")

    # 2) .claude/settings.json — UserPromptSubmit 훅
    if with_hook:
        st_path = os.path.join(project, ".claude", "settings.json")
        st = _load(st_path)
        hooks = st.setdefault("hooks", {}).setdefault("UserPromptSubmit", [])
        cmd = f"{py} {hook}"
        already = any(
            cmd in h.get("command", "")
            for group in hooks for h in group.get("hooks", [])
        )
        if already:
            print(f"  = {st_path} (EG 훅 이미 등록됨)")
        else:
            hooks.append({"hooks": [{"type": "command", "command": cmd}]})
            _save(st_path, st)
            print(f"  ✓ {st_path} (UserPromptSubmit → inject_eg.py)")

    # 3) CLAUDE.md
    md_path = os.path.join(project, "CLAUDE.md")
    tmpl = os.path.join(install_dir, "templates", "CLAUDE.eg.md")
    if os.path.isfile(md_path):
        print(f"  = {md_path} 이미 존재 → 아래 내용을 직접 추가하세요: {tmpl}")
    elif os.path.isfile(tmpl):
        with open(tmpl, encoding="utf-8") as f:
            body = f.read()
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(body)
        print(f"  ✓ {md_path} (EG 사용 가이드 생성)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Claude Code 프로젝트에 EG MCP 등록")
    ap.add_argument("--project", required=True, help="Claude Code 실행 디렉터리(.mcp.json 위치)")
    ap.add_argument("--install-dir", required=True, help="experience_graph_mcp 체크아웃 경로")
    ap.add_argument("--bastion-src", required=True, help="bastion 의 src 경로")
    ap.add_argument("--eg-mode", default="full", choices=["off", "playbook", "experience", "full"])
    ap.add_argument("--no-hook", action="store_true", help="EG 자동주입 훅 등록 생략")
    a = ap.parse_args(argv)
    register(a.project, a.install_dir, a.bastion_src, a.eg_mode, not a.no_hook)
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env bash
# experience_graph_mcp — 바닥부터 설치 스크립트 (fresh Linux 대응)
#
# 하는 일:
#   1) 시스템 prereq 확인/설치(python3, venv, git)  — apt 있으면 자동, 없으면 안내
#   2) 이 repo 확보(스크립트가 repo 안에 있으면 그걸, 아니면 clone)
#   3) bastion 소스 확보(BASTION_SRC 자동탐색, 없으면 clone)
#   4) venv 생성(+python3-venv 미설치 환경 fallback) 및 의존성 설치
#   5) Claude Code 프로젝트에 .mcp.json / 훅 / CLAUDE.md 등록
#   6) doctor 진단 실행
#
# 사용:
#   ./install.sh                     # 대화형 기본값
#   PROJECT_DIR=/home/ccc/el34/bastion ./install.sh
#   curl -fsSL https://raw.githubusercontent.com/mrgrit/experience_graph_mcp/main/install.sh | bash
#
# 환경변수(override):
#   INSTALL_DIR   experience_graph_mcp 설치 경로 (기본: 스크립트 위치 또는 ~/experience_graph_mcp)
#   REPO_URL      이 repo git URL
#   BASTION_SRC   bastion 의 src 경로 (미지정 시 자동탐색/clone)
#   BASTION_REPO  bastion clone URL (자동탐색 실패 시)
#   PROJECT_DIR   Claude Code 실행 디렉터리(.mcp.json 위치, 기본: bastion 루트)
#   EG_MODE       off|playbook|experience|full (기본 full)
#   WITH_HOOK     1|0  EG 자동주입 훅 등록 여부 (기본 1)
set -euo pipefail

REPO_URL=${REPO_URL:-https://github.com/mrgrit/experience_graph_mcp.git}
BASTION_REPO=${BASTION_REPO:-https://github.com/mrgrit/bastion.git}
EG_MODE=${EG_MODE:-full}
WITH_HOOK=${WITH_HOOK:-1}

say()  { printf '\033[36m▶ %s\033[0m\n' "$*"; }
ok()   { printf '  \033[32m✓ %s\033[0m\n' "$*"; }
warn() { printf '  \033[33m! %s\033[0m\n' "$*"; }
die()  { printf '\033[31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

SUDO=""; if [ "$(id -u)" != 0 ]; then command -v sudo >/dev/null 2>&1 && SUDO="sudo"; fi

# ── 1) 시스템 prereq ──────────────────────────────────────────────
say "1/6 시스템 prereq 확인"
PYVER=$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])' 2>/dev/null || true)
[ -n "$PYVER" ] || die "python3 가 없습니다. 먼저 python3 를 설치하세요."
ok "python3 $PYVER"
if command -v apt-get >/dev/null 2>&1; then
  need=""
  command -v git >/dev/null 2>&1 || need="$need git"
  python3 -c 'import ensurepip' >/dev/null 2>&1 || need="$need python3-venv python3.${PYVER#*.}-venv"
  if [ -n "$need" ]; then
    warn "설치 시도:$need"
    $SUDO apt-get update -qq && $SUDO apt-get install -y -qq $need 2>/dev/null || warn "apt 설치 일부 실패 — venv fallback 로 진행"
  fi
fi
command -v git >/dev/null 2>&1 || warn "git 없음 — repo/bastion clone 이 필요하면 실패할 수 있음"

# ── 2) 이 repo 확보 ───────────────────────────────────────────────
say "2/6 experience_graph_mcp 확보"
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
if [ -n "$SELF_DIR" ] && [ -f "$SELF_DIR/requirements.txt" ] && [ -d "$SELF_DIR/eg_mcp" ]; then
  INSTALL_DIR=${INSTALL_DIR:-$SELF_DIR}
else
  INSTALL_DIR=${INSTALL_DIR:-$HOME/experience_graph_mcp}
  if [ ! -d "$INSTALL_DIR/.git" ]; then
    git clone "$REPO_URL" "$INSTALL_DIR" || die "repo clone 실패: $REPO_URL"
  else
    git -C "$INSTALL_DIR" pull --ff-only || warn "pull 실패 — 기존 체크아웃 사용"
  fi
fi
ok "INSTALL_DIR=$INSTALL_DIR"

# ── 3) bastion 소스 확보 ─────────────────────────────────────────
say "3/6 bastion 소스 확보"
if [ -z "${BASTION_SRC:-}" ]; then
  for c in "$INSTALL_DIR/../bastion/src" "$HOME/el34/bastion/src" "/home/ccc/el34/bastion/src" "/opt/ccc-src"; do
    if [ -d "$c/packages/bastion" ]; then BASTION_SRC="$(cd "$c" && pwd)"; break; fi
  done
fi
if [ -z "${BASTION_SRC:-}" ]; then
  warn "bastion 소스 자동탐색 실패 → clone"
  BCLONE="$INSTALL_DIR/../bastion"
  git clone "$BASTION_REPO" "$BCLONE" || die "bastion clone 실패: $BASTION_REPO"
  BASTION_SRC="$(cd "$BCLONE/src" && pwd)"
fi
[ -d "$BASTION_SRC/packages/bastion" ] || die "BASTION_SRC 가 올바르지 않음: $BASTION_SRC"
ok "BASTION_SRC=$BASTION_SRC"
PROJECT_DIR=${PROJECT_DIR:-$(cd "$BASTION_SRC/.." && pwd)}
ok "PROJECT_DIR=$PROJECT_DIR (Claude Code 를 여기서 실행)"

# ── 4) venv + 의존성 ─────────────────────────────────────────────
say "4/6 venv + 의존성 설치"
cd "$INSTALL_DIR"
if [ ! -x ".venv/bin/python" ]; then
  if python3 -m venv .venv 2>/dev/null && [ -x ".venv/bin/pip" ]; then
    ok "venv 생성(표준)"
    .venv/bin/pip install -q -U pip
    .venv/bin/pip install -q -r requirements.txt
  else
    warn "python3-venv 미설치 → --without-pip fallback (호스트 pip 사용)"
    rm -rf .venv; python3 -m venv --without-pip .venv || die "venv 생성 실패"
    python3 -m pip --python .venv/bin/python install -q -r requirements.txt \
      || die "의존성 설치 실패 (호스트에 pip 필요: python3 -m ensurepip --user 또는 apt install python3-pip)"
  fi
else
  ok "venv 이미 존재 — 의존성 갱신"
  .venv/bin/pip install -q -r requirements.txt 2>/dev/null \
    || python3 -m pip --python .venv/bin/python install -q -r requirements.txt
fi
.venv/bin/python -c "import mcp,httpx,pydantic,yaml" || die "의존성 import 실패"
ok "의존성 OK"

# ── 5) Claude Code 프로젝트 등록 ─────────────────────────────────
say "5/6 Claude Code 등록 (.mcp.json / 훅 / CLAUDE.md)"
HOOK_FLAG=""; [ "$WITH_HOOK" = "1" ] || HOOK_FLAG="--no-hook"
BASTION_SRC="$BASTION_SRC" .venv/bin/python -m eg_mcp.register \
  --project "$PROJECT_DIR" --install-dir "$INSTALL_DIR" \
  --bastion-src "$BASTION_SRC" --eg-mode "$EG_MODE" $HOOK_FLAG

# ── 6) 진단 ──────────────────────────────────────────────────────
say "6/6 doctor 진단"
BASTION_SRC="$BASTION_SRC" .venv/bin/python -m eg_mcp.doctor || warn "doctor 경고 있음(위 로그 확인)"

cat <<EOF

\033[32m설치 완료.\033[0m
다음 단계:
  cd "$PROJECT_DIR"
  claude                 # 이 디렉터리에서 실행해야 .mcp.json 이 로드됨
  /mcp                   # experience-graph 서버 승인
EG ablation 평가: $PROJECT_DIR/.mcp.json 의 env.EG_MODE 를 off/playbook/experience/full 로 바꾼 뒤 재시작.
EOF

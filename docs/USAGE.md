# USAGE — experience_graph_mcp 상세 가이드

## 목차
1. [개념/아키텍처](#1-개념아키텍처)
2. [설치 (자동 / 수동)](#2-설치)
3. [Claude Code 연결](#3-claude-code-연결)
4. [도구 레퍼런스](#4-도구-레퍼런스)
5. [일상 사용 흐름](#5-일상-사용-흐름)
6. [EG ablation 평가 절차](#6-eg-ablation-평가-절차)
7. [트러블슈팅](#7-트러블슈팅)
8. [설계 노트/한계](#8-설계-노트한계)

---

## 1. 개념/아키텍처

bastion 은 자연어로 보안 인프라를 운영하는 에이전트다. 원래는 자체 ReAct 루프가
`gpt-oss:120b`(Ollama `/api/chat`)를 호출했지만 속도·품질 문제가 있었다.

이 래퍼는 **두뇌만 Claude 로 교체**한다:

| 계층 | 원래(bastion) | 여기(이 래퍼) |
|------|---------------|---------------|
| 하네스/루프 | bastion ReAct (`agent.py`) | **Claude Code** |
| 두뇌(LLM) | gpt-oss:120b | **Claude** |
| 장기 메모리 | Experience Graph | **동일 EG (무수정 재사용)** |
| 손발(Skill) | 33 Skill | **동일 Skill (무수정 재사용)** |

EG(Experience Graph) = KG 기반 장기 메모리. tier(Concept/Policy/Playbook/Asset/Anchor)별
검색 결과를 프롬프트에 주입하고(`kg_context.py`), 작업 결과를 기록한다(`kg_recorder.py`).
DB 는 SQLite(`bastion_graph.db`), anchor 는 `history_anchors` 테이블.

**import 통과 트릭**: `bastion/__init__.py` 가 `LLM_BASE_URL/LLM_MANAGER_MODEL/LLM_SUBAGENT_MODEL`
을 강제하므로, `bootstrap.py` 가 더미 값을 채운다. 실제 LLM 호출은 일어나지 않는다(추론은 Claude 담당).

---

## 2. 설치

### 2.1 자동 (권장)

```bash
git clone https://github.com/mrgrit/experience_graph_mcp.git
cd experience_graph_mcp
PROJECT_DIR=/home/ccc/el34/bastion ./install.sh
```

환경변수로 조정:

| 변수 | 기본값 | 의미 |
|------|--------|------|
| `INSTALL_DIR` | 스크립트 위치 | 이 repo 설치 경로 |
| `BASTION_SRC` | 자동탐색 | bastion 의 `src` 경로 |
| `BASTION_REPO` | github mrgrit/bastion | 탐색 실패 시 clone URL |
| `PROJECT_DIR` | bastion 루트 | **Claude Code 실행 디렉터리**(.mcp.json 위치) |
| `EG_MODE` | `full` | ablation 초기값 |
| `WITH_HOOK` | `1` | EG 자동주입 훅 등록 여부 |

### 2.2 수동

```bash
# venv (python3-venv 있는 경우)
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# python3-venv 없는 최소 설치 환경 (강의실 등)
python3 -m venv --without-pip .venv
python3 -m pip --python .venv/bin/python install -r requirements.txt

# 등록
BASTION_SRC=/home/ccc/el34/bastion/src .venv/bin/python -m eg_mcp.register \
  --project /home/ccc/el34/bastion \
  --install-dir "$PWD" \
  --bastion-src /home/ccc/el34/bastion/src --eg-mode full

# 진단
BASTION_SRC=/home/ccc/el34/bastion/src .venv/bin/python -m eg_mcp.doctor
```

---

## 3. Claude Code 연결

`install.sh`/`register.py` 가 `PROJECT_DIR` 에 아래를 생성/병합한다(기존 키 보존):

**`.mcp.json`**
```json
{ "mcpServers": { "experience-graph": {
  "command": "<INSTALL_DIR>/.venv/bin/python",
  "args": ["-m", "eg_mcp.server"],
  "cwd": "<INSTALL_DIR>",
  "env": { "BASTION_SRC": "<...>/bastion/src", "EG_MODE": "full" }
}}}
```

**`.claude/settings.json`** (EG 자동주입 훅)
```json
{ "hooks": { "UserPromptSubmit": [ { "hooks": [
  { "type": "command", "command": "<INSTALL_DIR>/.venv/bin/python <INSTALL_DIR>/hooks/inject_eg.py" }
] } ] } }
```

> ⚠️ **Claude Code 는 실행한 디렉터리의 `.mcp.json` 만 로드**한다. 반드시 `PROJECT_DIR`
> (기본 `/home/ccc/el34/bastion`)에서 `claude` 를 실행할 것. 실행 후 `/mcp` 로 승인.

---

## 4. 도구 레퍼런스

### EG
- `eg_search(query, eg_mode="full", char_budget=2800)` → markdown. 관련 과거 경험을 조회.
- `eg_record_task(task_message, skills_used=[], mitre_ids=[], success=True, score=0.0, evidence_excerpt="", session_id="", asset_ids=[])` → node id.
- `eg_record_finding(category, severity, evidence, mitre_id="", suggested_action="")` → node id.
- `eg_record_observation(asset_id, observation_type, evidence)` → node id.
- `eg_stats()` → `{db_path, stats:{total_nodes,total_edges,...}}`.

### Skill
- `skill_list()` → `[{name, description, target_vm, requires_approval}]`.
- `skill_preview(name, params={})` → `{command, target_ip, risk, ...}` (실행 안 함).
- `skill_run(name, params={})` → 실제 실행 결과. **destructive** — 위험 Skill 은 preview 먼저.

대상 VM 키: `attacker / secu / web / siem / manager / windows / bastion` (Skill `target` 파라미터).

---

## 5. 일상 사용 흐름

1. `claude` (PROJECT_DIR 에서) → 프롬프트 입력. 훅이 EG 사전참조를 자동 주입.
2. Claude 가 필요 시 `eg_search` 로 추가 조회, `skill_list`/`skill_preview` 로 계획.
3. 인프라 작업은 `skill_run`(위험 Skill 은 승인 후).
4. 완료 후 `eg_record_task`/`eg_record_finding` 으로 경험 축적 → 다음 세션에서 재사용.

`CLAUDE.md`(템플릿 `templates/CLAUDE.eg.md`)에 위 규칙이 명시돼 있어 하네스가 자동 준수한다.

---

## 6. EG ablation 평가 절차

Claude Code 하네스를 고정한 채 `EG_MODE` 만 바꿔 EG 기여도를 측정한다.

| 모드 | 의미 |
|------|------|
| `off` | EG 사전참조/주입 없음 (No-EG baseline) |
| `playbook` | 정적 playbook 만 |
| `experience` | 과거 경험 anchor 만 |
| `full` | 전체 (운영 기본) |

절차:
1. `.mcp.json` 의 `env.EG_MODE` (와 훅용 `.claude/settings.json` 실행 시 `EG_MODE` env) 변경.
2. Claude Code 재시작(`/mcp` 재로드).
3. 동일 태스크셋 실행 → 결과 비교.

> 팁: 모드별로 `PROJECT_DIR` 을 복제하거나, `env.EG_MODE` 만 스위치하는 래퍼 스크립트를 두면
> A/B 전환이 편하다.

---

## 7. 트러블슈팅

| 증상 | 원인/해결 |
|------|-----------|
| `doctor`: bastion import 실패 | `BASTION_SRC` 가 `.../bastion/src` (하위에 `packages/bastion`)인지 확인 |
| `LLM_BASE_URL is not set` | `bootstrap.py` 를 거치지 않고 직접 import. 항상 `eg_mcp.*` 경유로 실행 |
| `ModuleNotFoundError: httpx/mcp` | venv 의존성 미설치 — `install.sh` 재실행 |
| venv 생성 실패(ensurepip) | `python3-venv` 미설치 → `install.sh` 가 `--without-pip` fallback 처리 |
| Claude Code 에 도구가 안 보임 | `.mcp.json` 이 있는 디렉터리에서 `claude` 실행했는지, `/mcp` 승인했는지 확인 |
| EG 자동주입이 안 됨 | `.claude/settings.json` 훅 경로/권한 확인. `EG_MODE=off` 면 의도적으로 skip |
| 검색 hits=0 | DB 가 비었을 수 있음(신규). 작업하며 `eg_record_*` 로 축적되면 늘어남 |

---

## 8. 설계 노트/한계

- **무수정 재사용**: bastion 코드는 `PYTHONPATH` import 만. bastion 갱신 시 그대로 반영됨.
- **LLM 기반 Skill 제외**: `analyze_logs`/`ollama_query` 등은 gpt-oss 를 전제 → 이 환경에선
  분석을 Claude 가 직접 수행하므로 사용하지 않는다.
- **DB 공유 주의**: bastion 컨테이너와 동일 `bastion_graph.db` 를 쓰면 경험이 합쳐진다.
  평가를 격리하려면 `BASTION_GRAPH_DB` 로 별도 DB 를 지정하라.
- **원격 실행**: `skill_run` 은 SubAgent A2A/SSH 로 대상 VM 에서 명령을 수행한다. 대상 VM 온보딩·
  네트워크가 준비돼 있어야 한다.
- **비용 0 방향**: Claude Code 구독을 하네스로 사용(별도 API 과금 없음). bastion 에 Claude 를
  raw 백엔드로 꽂는 방식(Anthropic API)은 토큰 과금이라 여기선 채택하지 않았다.

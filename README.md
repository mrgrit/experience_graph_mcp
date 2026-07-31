# experience_graph_mcp

**bastion 의 Experience Graph(EG, 장기 메모리)와 보안 Skill 을 MCP 로 노출하는 얇은 래퍼.**

목적: bastion 을 gpt-oss:120b 대신 **Claude Code 를 하네스로** 테스트할 때, bastion 의
핵심 차별점인 **장기 컨텍스트(Experience Graph)** 를 그대로 유지한다. bastion 자체 ReAct 루프는
Claude Code 가 대체하고, EG 와 33개 Skill 은 이 MCP 서버를 통해 재사용한다.

```
Claude Code (하네스/루프)
   │  ├─ UserPromptSubmit 훅 → inject_eg.py → EG 사전참조 자동주입 (bastion 규칙 재현)
   │  └─ MCP 도구 호출
   ▼
experience-graph MCP  ──import(무수정)──▶  bastion.kg_context / kg_recorder / graph / skills
   │                                              │
   └── eg_search / eg_record_* / eg_stats         └── 공유 Experience Graph DB (bastion_graph.db)
   └── skill_list / skill_preview / skill_run
```

bastion 소스는 **한 줄도 수정하지 않는다.** `PYTHONPATH` 로 `bastion` 패키지를 import 하고,
`bastion/__init__.py` 가 강제하는 `LLM_*` 환경변수는 더미로 채운다(LLM 은 Claude 가 담당하므로
실제 호출되지 않음). EG DB 는 `BASTION_GRAPH_DB` 로 bastion 과 공유한다.

## 도구

| 도구 | 설명 |
|------|------|
| `eg_search(query, eg_mode, char_budget)` | EG 조회 → 과거 경험/정책/플레이북/자산/앵커를 markdown 으로. **작업 착수 전 호출** |
| `eg_record_task(...)` | 완료된 작업 결과를 EG 에 장기 보존 |
| `eg_record_finding(...)` | 탐지/취약점 finding 기록 |
| `eg_record_observation(...)` | 자산 관찰 기록 |
| `eg_stats()` | EG 노드/엣지 통계 + DB 경로 |
| `skill_list()` | bastion Skill 목록 |
| `skill_preview(name, params)` | 실행 없이 명령·대상·위험도 미리보기 |
| `skill_run(name, params)` | Skill 실제 실행(SubAgent A2A/SSH) |

> LLM 이 필요한 Skill(`analyze_logs`, `ollama_query` 등)은 이 래퍼에서 동작하지 않는다 —
> 분석·추론은 Claude 가 직접 수행하고, 여기선 인프라 Skill(`probe_*`/`scan_ports`/`check_*`/
> `configure_nftables`/`shell` 등)을 사용한다.

## 설치

`python3-venv` 가 없으면(강의실 호스트 등) 호스트 pip 로 venv 에 직접 설치:

```bash
git clone https://github.com/mrgrit/experience_graph_mcp.git
cd experience_graph_mcp
python3 -m venv --without-pip .venv
python3 -m pip --python .venv/bin/python install -r requirements.txt
cp .env.example .env   # BASTION_SRC 등 확인
```

## Claude Code 연결

1) MCP 서버 등록 — 프로젝트 루트에 `.mcp.json` (예시: `examples/mcp.json`, 절대경로로 치환):

```json
{ "mcpServers": { "experience-graph": {
  "command": "/ABS/experience_graph_mcp/.venv/bin/python",
  "args": ["-m", "eg_mcp.server"],
  "cwd": "/ABS/experience_graph_mcp",
  "env": { "BASTION_SRC": "/home/ccc/el34/bastion/src", "EG_MODE": "full" }
}}}
```

2) EG 자동주입 훅 — `.claude/settings.json` (예시: `examples/settings.json`):

```json
{ "hooks": { "UserPromptSubmit": [ { "hooks": [
  { "type": "command",
    "command": "/ABS/experience_graph_mcp/.venv/bin/python /ABS/experience_graph_mcp/hooks/inject_eg.py" }
] } ] } }
```

훅은 매 프롬프트마다 EG 를 검색해 관련 과거 경험을 컨텍스트에 붙인다(bastion 의 "모든 LLM 호출은
KG 사전참조를 받는다" 규칙 재현). 실패 시 조용히 통과한다.

## EG ablation (평가용)

bastion 과 동일하게 `EG_MODE` 로 EG 기여도를 측정한다: `off | playbook | experience | full`.
`off` 로 두면 훅이 주입을 건너뛰므로 **No-EG 조건**을 그대로 재현할 수 있다 —
Claude Code 하네스를 고정한 채 EG on/off 만 바꿔 A/B 평가가 가능하다.

## 검증됨

- bastion 소스 무수정 import (33개 Skill 로드)
- EG **기록→검색 왕복** 확인: `eg_record_finding` → `eg_search` 에서 hits=1 로 복원
- 공유 DB: `bastion_graph.db` (anchor 는 `history_anchors` 테이블)

# bastion + Experience Graph (Claude Code 하네스)

이 프로젝트는 **Claude Code 를 에이전트 하네스**로 사용하고, bastion 의
**Experience Graph(EG, 장기 메모리)** 와 보안 Skill 을 `experience-graph` MCP 서버로
재사용한다. (bastion 의 gpt-oss ReAct 루프는 Claude Code 가 대체한다.)

## 작업 규칙

1. **착수 전 — 과거 경험 우선 조회.**
   매 프롬프트에 EG 사전참조가 자동 주입된다(UserPromptSubmit 훅). 필요하면 `eg_search`
   를 직접 호출해 관련 Anchor/Playbook/정책을 더 가져온다. **과거 검증된 절차가 있으면
   직관보다 우선 적용**하고, 적용 후 효과를 재검증한다.

2. **인프라 작업 — Skill 사용.**
   자산 점검/스캔/탐지엔진 확인/방화벽 등은 `skill_list` 로 후보를 보고 실행한다.
   - 파괴적 Skill(`configure_nftables`, `deploy_rule`, `shell`)은 **먼저 `skill_preview`**
     로 명령·대상·위험도를 확인하고, 사용자 승인 후 `skill_run`.
   - 분석·추론은 네가(Claude) 직접 수행한다. LLM 기반 Skill(`analyze_logs`,
     `ollama_query` 등)은 이 환경에서 쓰지 않는다.

3. **완료 후 — 경험을 EG 에 남긴다.**
   의미 있는 결과는 다음 세션이 재사용하도록 반드시 기록한다:
   - 작업 결과 → `eg_record_task`
   - 탐지/취약점 → `eg_record_finding`
   - 자산 상태/관찰 → `eg_record_observation`

## EG ablation (평가)

`EG_MODE` 로 EG 기여도를 A/B 평가한다: `off | playbook | experience | full`.
`off` 면 자동주입/사전참조가 비활성화되어 **No-EG 조건**을 재현한다.
(변경: `.mcp.json` 의 `env.EG_MODE` 수정 후 Claude Code 재시작.)

## 대상 VM (bastion INTERNAL_IPS)

attacker / secu / web / siem / manager / windows / bastion — Skill 의 `target` 파라미터로 지정.

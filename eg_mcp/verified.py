"""검증된 경험 — 검증기가 통과시킨 작업만 절차와 함께 Experience Graph 에 남기고, 다음 작업 전에 찾아 준다.

왜 필요한가
  기존 기록(`eg_record_task`)은 성공 여부·점수를 에이전트가 스스로 적는다. 약한 모델이 틀린 결과를 "성공"으로
  적으면 그대로 장기 메모리에 들어가고, 다음 작업이 그것을 "검증된 절차"로 받는다. 또 기록에는 작업 문장과
  500자 발췌만 남아 정작 **어떻게 했는지(절차)** 가 없다. 검색도 anchor 는 라벨의 앞 60자를 LIKE 로 찾는다.

여기서 바꾼 것
  1. 통과한 것만 기록한다: `score == total` 이 아니면 저장하지 않는다. 점수는 에이전트가 아니라 검증기
     (실습 채점기, 판정 서비스)가 낸 것이어야 하며, 에이전트를 거쳐 들어오는 기록은 검증기의 서명(ticket)을 요구한다.
  2. 절차를 남긴다: 검증기가 통과시킨 그 실행의 단계(명령·호출)를 순서대로 저장한다.
  3. 출처를 남긴다: 어느 에이전트(모델)가 했는지, 무엇이 검증했는지, 몇 점이었는지.
  4. 본문까지 찾는다: 작업 식별자 일치 > 주제(tags) 겹침 > 낱말 겹침 순으로 고르고, 무관한 것은 버린다.

저장 위치는 bastion 과 같은 DB 의 `history_anchors` 테이블(kind=`task_outcome`)이다. 본문은 bastion 의
task_outcome 형식(schema_version, task_message, outcome, evidence_excerpt …)을 지키면서 `verification`,
`procedure`, `agent`, `tags` 를 더한다. 그래서 bastion 의 기존 조회(kg_context)에도 그대로 보인다.

이 모듈은 bastion 을 import 하지 않는다(sqlite3 만 쓴다). 다른 프로그램(예: 도구 서버)이 이 파일만 불러
검증된 경험을 기록·조회할 수 있다.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone

KIND = "task_outcome"
SCHEMA_VERSION = 1
LABEL_PREFIX = "verified:"
STEP_LIMIT, STEPS_LIMIT = 4000, 200
_WORD = re.compile(r"[A-Za-z0-9가-힣][A-Za-z0-9가-힣._/+-]{1,}")
_ANCHORS = """
CREATE TABLE IF NOT EXISTS history_anchors (
    id          TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    label       TEXT NOT NULL,
    body        TEXT NOT NULL,
    related_ids TEXT DEFAULT '[]',
    created_at  TEXT DEFAULT (datetime('now')),
    valid_from  TEXT,
    valid_until TEXT,
    immune      INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_anc_kind  ON history_anchors(kind);
CREATE INDEX IF NOT EXISTS idx_anc_label ON history_anchors(label);
"""


class NotVerified(ValueError):
    """통과하지 않았거나 검증기의 서명이 맞지 않아 기록하지 않았다."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript(_ANCHORS)
    return conn


def _words(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text or "")}


def procedure_sha256(procedure: list[str]) -> str:
    return hashlib.sha256("\n".join(procedure).encode()).hexdigest()


def ticket(key: bytes, *, task_id: str, score: float, total: float, procedure: list[str]) -> str:
    """검증기가 자기 판정에 붙이는 서명. 에이전트가 점수나 절차를 바꾸면 맞지 않는다."""
    message = json.dumps({"task_id": task_id, "score": float(score), "total": float(total),
                          "procedure_sha256": procedure_sha256(procedure)}, sort_keys=True).encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def record_verified(db_path: str, *, task_id: str, task: str, procedure: list[str], verifier: str, score: float, total: float,
                    agent: str = "", tags: list[str] | None = None, environment: str = "", lesson: str = "",
                    key: bytes | None = None, signed: str | None = None) -> str | None:
    """통과한 작업을 절차와 함께 남긴다. 저장한 anchor id, 같은 것이 이미 있으면 None.

    key 를 주면 signed(검증기의 ticket)가 맞아야 한다. 검증기 자신이 직접 부를 때(에이전트를 거치지 않을 때)만
    key 없이 부른다.
    """
    procedure = [str(step)[:STEP_LIMIT] for step in procedure if str(step).strip()][:STEPS_LIMIT]
    if not task_id or not task or not procedure or not verifier:
        raise NotVerified("task_id, task, procedure, verifier 가 모두 있어야 한다")
    if not (float(total) > 0 and float(score) == float(total)):
        raise NotVerified(f"통과하지 않은 결과는 기록하지 않는다 ({score}/{total})")
    if key is not None and not hmac.compare_digest(ticket(key, task_id=task_id, score=score, total=total, procedure=procedure), str(signed or "")):
        raise NotVerified("검증기의 서명이 맞지 않는다")
    tags = sorted({str(t).strip() for t in (tags or []) if str(t).strip()})
    digest = procedure_sha256(procedure)
    dedup = hashlib.sha256(f"verified|{task_id}|{digest}".encode()).hexdigest()[:16]
    body = {
        "schema_version": SCHEMA_VERSION, "task_message": task[:400], "skills_used": [], "mitre_ids": [],
        "outcome": {"success": True, "score": float(score)},
        "evidence_excerpt": f"{verifier} {score:g}/{total:g}"[:500], "source": agent or "unknown", "session_id": "", "asset_ids": [],
        "created_at": _now(), "dedup_key": dedup,
        # 검증된 경험이 더하는 것
        "task_id": task_id, "tags": tags, "agent": agent, "environment": environment, "lesson": lesson[:1500],
        "verification": {"verifier": verifier, "score": float(score), "total": float(total), "signed": key is not None,
                         "procedure_sha256": digest},
        "procedure": procedure,
    }
    with _connect(db_path) as conn:
        if conn.execute("SELECT 1 FROM history_anchors WHERE kind=? AND body LIKE ? LIMIT 1", (KIND, f'%"dedup_key": "{dedup}"%')).fetchone():
            return None
        anchor = f"anc-{uuid.uuid4().hex[:12]}"
        conn.execute("INSERT INTO history_anchors (id, kind, label, body, related_ids, valid_from, valid_until, immune) VALUES (?,?,?,?,?,?,?,1)",
                     (anchor, KIND, f"{LABEL_PREFIX}{task_id} {task}"[:160], json.dumps(body, ensure_ascii=False),
                      json.dumps([f"task:{task_id}"] + [f"tag:{t}" for t in tags], ensure_ascii=False), _now(), None))
        conn.commit()
    return anchor


def search_verified(db_path: str, *, query: str = "", task_id: str = "", tags: list[str] | None = None, limit: int = 3,
                    exclude_task_id: str = "") -> list[dict]:
    """검증된 경험을 찾는다. 같은 작업 > 주제 겹침 > 낱말 겹침. 아무것도 겹치지 않으면 내놓지 않는다."""
    wanted_tags, wanted_words = {t.lower() for t in (tags or [])}, _words(query)
    found = []
    with _connect(db_path) as conn:
        rows = conn.execute("SELECT id, label, body, created_at FROM history_anchors WHERE kind=? AND label LIKE ? ORDER BY created_at DESC LIMIT 2000",
                            (KIND, LABEL_PREFIX + "%")).fetchall()
    for row in rows:
        try:
            body = json.loads(row["body"])
        except ValueError:
            continue
        if not body.get("procedure") or not body.get("verification"):
            continue
        if exclude_task_id and body.get("task_id") == exclude_task_id:
            continue
        same = bool(task_id) and body.get("task_id") == task_id
        shared_tags = wanted_tags & {t.lower() for t in body.get("tags", [])}
        shared_words = wanted_words & _words(body.get("task_message", "") + " " + " ".join(body.get("tags", [])) + " " + body.get("lesson", ""))
        score = (100 if same else 0) + 10 * len(shared_tags) + min(len(shared_words), 9)
        if not same and not shared_tags and len(shared_words) < 2:
            continue
        found.append({"id": row["id"], "rank": score, "same_task": same, "task_id": body.get("task_id"), "task": body.get("task_message"),
                      "tags": body.get("tags", []), "shared_tags": sorted(shared_tags), "agent": body.get("agent"),
                      "verification": body["verification"], "lesson": body.get("lesson", ""), "procedure": body["procedure"],
                      "created_at": body.get("created_at") or row["created_at"]})
    found.sort(key=lambda item: (-item["rank"], item["created_at"]), reverse=False)
    return found[:limit]


def format_verified(items: list[dict], *, char_budget: int = 6000) -> str:
    """모델에 건넬 글. 절차가 잘리지 않게 한 건씩 예산 안에서 넣는다."""
    if not items:
        return ""
    head = ("# 검증된 경험 (채점·판정을 통과한 실행의 절차)\n"
            "아래 절차는 검증기가 통과시킨 실제 실행이다. 같은 작업이면 그대로, 비슷한 작업이면 이름·주소를 지금 작업에 맞게 바꿔 적용하라.\n"
            "적용한 뒤에는 반드시 다시 검증하라.\n")
    parts, used = [head], len(head)
    for item in items:
        check = item["verification"]
        lines = [f"\n## {'같은 작업' if item['same_task'] else '비슷한 작업'}: {item['task_id']} — {item['task']}",
                 f"검증: {check['verifier']} {check['score']:g}/{check['total']:g} · 수행: {item.get('agent') or '알 수 없음'}"
                 + (f" · 겹치는 주제: {', '.join(item['shared_tags'])}" if item["shared_tags"] else "")]
        if item.get("lesson"):
            lines.append("주의할 점: " + item["lesson"])
        lines.append("절차:")
        lines += [f"{n}. {step}" for n, step in enumerate(item["procedure"], 1)]
        text = "\n".join(lines) + "\n"
        if used + len(text) > char_budget:
            room = char_budget - used
            if room < 400:
                break
            text = text[:room - 20] + "\n… (잘림)\n"
        parts.append(text)
        used += len(text)
    return "".join(parts) if len(parts) > 1 else ""


def stats(db_path: str) -> dict:
    with _connect(db_path) as conn:
        rows = conn.execute("SELECT body FROM history_anchors WHERE kind=? AND label LIKE ?", (KIND, LABEL_PREFIX + "%")).fetchall()
    agents: dict = {}
    for row in rows:
        try:
            agent = json.loads(row["body"]).get("agent") or "unknown"
        except ValueError:
            continue
        agents[agent] = agents.get(agent, 0) + 1
    return {"verified": len(rows), "by_agent": agents}

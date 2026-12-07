"""검증된 경험: 통과한 것만, 절차와 함께, 검증기의 서명으로. bastion 없이 돈다."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eg_mcp import verified as v  # noqa: E402

STEPS = ["HQ-D1: configure terminal; interface vlan 10; standby version 2; standby 10 ip 10.10.10.1", "HQ-D1: show standby"]


def record(db, **changes):
    values = dict(task_id="nb-07a-hsrp", task="HSRP로 기본 게이트웨이 이중화", procedure=STEPS, verifier="netsim-grader", score=20, total=20,
                  agent="claude-sonnet", tags=["HSRP v2", "preempt"])
    return v.record_verified(str(db), **(values | changes))


def test_only_a_passed_run_is_recorded_and_with_its_procedure(tmp_path):
    db = tmp_path / "eg.db"
    anchor = record(db)
    assert anchor.startswith("anc-") and record(db) is None                       # 같은 절차는 한 번만
    for bad in ({"score": 19}, {"total": 0, "score": 0}, {"procedure": []}, {"verifier": ""}, {"task_id": ""}):
        with pytest.raises(v.NotVerified):
            record(db, **bad)
    row = sqlite3.connect(db).execute("SELECT kind, label, body, related_ids FROM history_anchors").fetchall()
    assert len(row) == 1 and row[0][0] == "task_outcome" and row[0][1].startswith("verified:nb-07a-hsrp ")
    body = json.loads(row[0][2])
    assert body["procedure"] == STEPS and body["verification"] == {"verifier": "netsim-grader", "score": 20.0, "total": 20.0, "signed": False,
                                                                 "procedure_sha256": v.procedure_sha256(STEPS)}
    # bastion 의 task_outcome 을 읽는 쪽이 기대하는 칸이 그대로 있다
    assert body["schema_version"] == 1 and body["outcome"] == {"success": True, "score": 20.0} and body["task_message"] and "dedup_key" in body
    assert json.loads(row[0][3]) == ["task:nb-07a-hsrp", "tag:HSRP v2", "tag:preempt"]
    assert v.stats(str(db)) == {"verified": 1, "by_agent": {"claude-sonnet": 1}}


def test_a_record_that_comes_through_an_agent_needs_the_verifiers_signature(tmp_path):
    db, key = tmp_path / "eg.db", b"verifier-key"
    good = v.ticket(key, task_id="nb-07a-hsrp", score=20, total=20, procedure=STEPS)
    with pytest.raises(v.NotVerified, match="서명"):
        record(db, key=key, signed=None)
    with pytest.raises(v.NotVerified, match="서명"):
        record(db, key=key, signed=good, procedure=STEPS + ["HQ-D1: no standby 10 preempt"])     # 절차를 바꾸면 맞지 않는다
    with pytest.raises(v.NotVerified, match="서명"):
        record(db, key=key, signed=v.ticket(key, task_id="nb-07a-hsrp", score=19, total=20, procedure=STEPS))   # 19점짜리 판정으로 20점을 주장
    with pytest.raises(v.NotVerified, match="서명"):
        record(db, key=key, signed=v.ticket(b"other", task_id="nb-07a-hsrp", score=20, total=20, procedure=STEPS))
    assert record(db, key=key, signed=good) and json.loads(sqlite3.connect(db).execute("SELECT body FROM history_anchors").fetchone()[0])["verification"]["signed"]


def test_search_prefers_the_same_task_then_shared_topics_and_drops_the_unrelated(tmp_path):
    db = tmp_path / "eg.db"
    record(db)
    record(db, task_id="nb-07b-hsrp-svi", task="분배 스위치 HSRP", tags=["HSRP v2", "SVI HSRP"], procedure=STEPS + ["HQ-D2: standby 10 priority 90"])
    record(db, task_id="nh-06a-ipsec", task="IPsec 사이트 간 VPN", tags=["IPsec", "crypto map"], procedure=["R1: crypto isakmp policy 10"])
    sqlite3.connect(db).execute("INSERT INTO history_anchors (id, kind, label, body) VALUES ('anc-x', 'task_outcome', 'task:HSRP 수동 기록', ?)",
                                (json.dumps({"task_message": "HSRP 자기 보고", "outcome": {"success": True}}),)).connection.commit()
    found = v.search_verified(str(db), task_id="nb-07b-hsrp-svi", tags=["HSRP v2", "SVI HSRP"], query="분배 스위치 HSRP")
    assert [item["task_id"] for item in found] == ["nb-07b-hsrp-svi", "nb-07a-hsrp"] and found[0]["same_task"] and not found[1]["same_task"]
    assert found[1]["shared_tags"] == ["hsrp v2"]
    # 같은 작업을 빼고(다른 작업의 경험만으로 되는지 재는 조건)
    assert [item["task_id"] for item in v.search_verified(str(db), task_id="nb-07b-hsrp-svi", tags=["HSRP v2"], exclude_task_id="nb-07b-hsrp-svi")] == ["nb-07a-hsrp"]
    assert v.search_verified(str(db), tags=["OSPF"], query="OSPF 인접") == []            # 겹치는 것이 없으면 내놓지 않는다
    assert v.search_verified(str(db), query="IPsec 사이트 VPN 구성")[0]["task_id"] == "nh-06a-ipsec"   # 주제가 없어도 낱말로
    text = v.format_verified(found)
    assert "같은 작업: nb-07b-hsrp-svi" in text and "비슷한 작업: nb-07a-hsrp" in text and "3. HQ-D2: standby 10 priority 90" in text
    assert "netsim-grader 20/20" in text and "claude-sonnet" in text and "자기 보고" not in text
    assert v.format_verified([]) == "" and len(v.format_verified(found, char_budget=700)) <= 700

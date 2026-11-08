"""Deterministic teaching transitions and evidence accounting."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from .agents import Team, log
from .curriculum import BY_ID, ITEMS, TOPICS, validate_scope
from .models import Command, DomainError
from .store import Store


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ident() -> str:
    return uuid4().hex


PRACTICE_IDS = {next(item.id for item in ITEMS if item.topic == topic) for topic in TOPICS}


class Controller:
    def __init__(self, store: Store, team: Team, clock=utcnow, review_days: int = 7):
        if review_days < 1:
            raise ValueError("review_days must be at least 1")
        self.store, self.team, self.clock, self.review_days = store, team, clock, review_days

    def trace(self, state: dict, entry: dict):
        state["trace"].append({**entry, "at": self.clock().isoformat()})

    def start(self, scope: list[str]) -> dict:
        try:
            scope = validate_scope(scope)
        except ValueError as error:
            raise DomainError(str(error)) from None
        now = self.clock().isoformat()
        state = {"id": ident(), "version": 0, "created_at": now, "scope": scope,
                 "scope_source": "learner_report", "study_session": 1,
                 "active": None, "archive": [], "reviews": [], "trace": []}
        self.assign_practice(state)
        self.store.create(state)
        return self.public(state)

    @staticmethod
    def tasks(state: dict) -> list[dict]:
        return state["archive"] + ([state["active"]] if state["active"] else [])

    def seen_ids(self, state: dict) -> set[str]:
        return {task["item_id"] for task in self.tasks(state)}

    def evidence(self, state: dict) -> list[dict]:
        result = []
        for task in self.tasks(state):
            for attempt in task["attempts"]:
                judgment = attempt["reviews"][-1]
                label = "待核实" if judgment["verdict"] == "uncertain" else "需修补"
                if judgment["verdict"] == "pass":
                    if attempt["independent_eligible"]:
                        label = "延迟无提示通过" if task["review_kind"] == "delayed" else "首次独立通过"
                    elif attempt["previously_seen"]:
                        label = "重复题完成"
                    else:
                        label = "辅助或反馈后完成"
                result.append({"attempt_id": attempt["id"], "task_id": task["id"],
                               "item_id": task["item_id"], "topic": BY_ID[task["item_id"]].topic,
                               "submitted_at": attempt["submitted_at"], "label": label,
                               "independent_eligible": attempt["independent_eligible"],
                               "hint_level": attempt["hint_level"], "solution_seen": attempt["solution_seen"],
                               "previously_seen": attempt["previously_seen"],
                               "first_verdict": attempt["reviews"][0]["verdict"],
                               "latest_verdict": judgment["verdict"], "review_count": len(attempt["reviews"]),
                               "dimensions": judgment["dimensions"] if judgment["verdict"] == "pass" else [],
                               "methods": judgment["methods"] if judgment["verdict"] == "pass" else []})
        return result

    def archive_current(self, state: dict):
        task = state["active"]
        if not task:
            return
        if task["status"] != "passed":
            task["status"] = "set_aside" if task["attempts"] else "skipped"
        if task["review_id"]:
            review = next(r for r in state["reviews"] if r["id"] == task["review_id"])
            if review["status"] == "active":
                review["status"] = "unfinished"
        state["archive"].append(task)
        state["active"] = None

    def assign(self, state: dict, item, review: dict | None = None):
        self.archive_current(state)
        state["active"] = {
            "id": ident(), "item_id": item.id, "assigned_at": self.clock().isoformat(),
            "mode": "assessment" if review else "practice", "status": "awaiting",
            "previously_seen": item.id in self.store.previously_seen(state["id"]),
            "hint_level": 0, "solution_seen": False, "attempts": [], "messages": [],
            "review_id": review["id"] if review else None,
            "review_kind": review["kind"] if review else None,
        }
        state["active"]["messages"].append({"kind": "intro", "text": "先独立尝试这一个问题。需要时可以主动要提示、概念解释或完整解答。", "at": self.clock().isoformat()})
        self.trace(state, log("tutor", "呈现一个问题并等待作答", "rule"))
        if review:
            review.update(status="active", task_id=state["active"]["id"])

    def assign_practice(self, state: dict):
        candidates = [item for item in ITEMS if item.id in PRACTICE_IDS
                      and item.topic in state["scope"] and item.id not in self.seen_ids(state)]
        if not candidates:
            raise DomainError("本范围的示例练习已用完。剩余题目保留作复测；可查看复测队列，或以新的学习记录选择更广的已学范围。")
        item, entry = self.team.designer.choose(candidates, self.evidence(state))
        self.trace(state, entry)
        self.assign(state, item)

    def due(self, state: dict, review: dict) -> bool:
        return (review["status"] == "pending"
                and state["study_session"] >= review["earliest_session"]
                and self.clock() >= datetime.fromisoformat(review["due_at"]))

    def assign_review(self, state: dict):
        due = sorted((r for r in state["reviews"] if self.due(state, r)), key=lambda r: r["due_at"])
        if not due:
            raise DomainError("暂时没有可开始的复测。下一次学习复测需要开启新的学习会话；延迟复测还需要到达预定日期。")
        for review in due:
            all_seen = self.seen_ids(state) | self.store.previously_seen(state["id"])
            candidates = [item for item in ITEMS if item.topic == review["topic"]
                          and item.id not in PRACTICE_IDS and item.id not in all_seen]
            if candidates:
                item, entry = self.team.assessor.choose(candidates, self.evidence(state), review["kind"])
                self.trace(state, entry)
                self.assign(state, item, review)
                return
        raise DomainError("这组复测没有剩余的未见题。需要扩充并核验题库；不会把看过的题当作新复测。")

    def schedule_reviews(self, state: dict, topic: str, source: str):
        # One pair per topic in this finite pilot. Additional adaptive scheduling is future work.
        if any(r["topic"] == topic for r in state["reviews"]):
            return
        for kind, due_at in (("next_session", self.clock()),
                             ("delayed", self.clock() + timedelta(days=self.review_days))):
            state["reviews"].append({"id": ident(), "topic": topic, "kind": kind,
                                      "due_at": due_at.isoformat(), "earliest_session": state["study_session"] + 1,
                                      "status": "pending", "source": source, "task_id": None})
        self.trace(state, log("assessor", "建立下一次学习与延迟复测队列", "rule"))

    def review_attempt(self, state: dict, attempt: dict):
        active = state["active"]
        item = BY_ID[active["item_id"]]
        judgment, entry = self.team.reviewer.review(item, attempt["answer"], state["scope"])
        attempt["reviews"].append({**judgment.model_dump(), "at": self.clock().isoformat(), "mode": self.team.mode})
        self.trace(state, entry)
        active["status"] = {"pass": "passed", "gap": "needs_repair", "uncertain": "pending"}[judgment.verdict]
        active["mode"] = "unresolved" if judgment.verdict == "uncertain" else (
            "assessment" if active["review_id"] and not active["hint_level"] and not active["solution_seen"] else "practice")
        active["messages"].append({"kind": "feedback", "text": self.team.tutor.feedback(judgment),
                                   "at": self.clock().isoformat(), "attempt_id": attempt["id"]})
        self.trace(state, log("tutor", "呈现审查结论并保留原答", "rule"))
        if active["review_id"]:
            review = next(r for r in state["reviews"] if r["id"] == active["review_id"])
            review["status"] = ("passed" if attempt["independent_eligible"] else "assisted") if judgment.verdict == "pass" else "active"

    def execute(self, session_id: str, command: Command) -> dict:
        raw = command.model_dump()
        fingerprint = self.store.fingerprint(raw)
        cached = self.store.cached(session_id, command.request_id, fingerprint)
        if cached is not None:
            return cached
        state = self.store.get(session_id)
        if command.version != state["version"]:
            raise DomainError("学习记录已更新。请刷新后继续，当前输入仍可保留。", 409)
        active = state["active"]
        item = BY_ID[active["item_id"]]
        action = command.action
        if action == "submit":
            answer = command.answer.strip()
            if not answer:
                raise DomainError("请先写下你的证明。")
            if active["status"] == "passed":
                raise DomainError("本题已有通过记录。请选择新题，或重新审查原答。")
            active["previously_seen"] = active["previously_seen"] or item.id in self.store.previously_seen(state["id"])
            attempt = {"id": ident(), "answer": answer, "submitted_at": self.clock().isoformat(),
                       "hint_level": active["hint_level"], "solution_seen": active["solution_seen"],
                       "previously_seen": active["previously_seen"],
                       "independent_eligible": not active["attempts"] and active["hint_level"] == 0 and not active["solution_seen"] and not active["previously_seen"],
                       "reviews": []}
            active["attempts"].append(attempt)
            self.review_attempt(state, attempt)
            self.schedule_reviews(state, item.topic, attempt["id"])
        elif action == "recheck":
            if not active["attempts"]:
                raise DomainError("还没有可重新审查的原答。")
            self.review_attempt(state, active["attempts"][-1])
        elif action in ("hint", "solution", "explain"):
            if action == "hint":
                if active["hint_level"] >= 3 or active["solution_seen"]:
                    raise DomainError("本题的分级提示已经展示完毕。")
                active["hint_level"] += 1
                content = item.hints[active["hint_level"] - 1]
                entry = log("tutor", f"按请求给出 H{active['hint_level']} 提示", "reference")
            elif action == "solution":
                if active["solution_seen"]:
                    raise DomainError("完整解答已经显示在本题记录中。")
                active["solution_seen"] = True
                content = item.solution
                entry = log("tutor", "按请求直接展示完整解答", "reference")
            else:
                # Even general explanation can affect performance on this task.
                active["hint_level"] = max(2, active["hint_level"])
                content, entry = self.team.tutor.explain(item.topic)
            active["mode"] = "practice"
            active["messages"].append({"kind": action, "text": content, "at": self.clock().isoformat()})
            self.trace(state, entry)
            self.schedule_reviews(state, item.topic, "help:" + active["id"])
        elif action == "next":
            self.assign_practice(state)
        elif action == "review":
            self.assign_review(state)
        elif action == "new_session":
            state["study_session"] += 1
            self.trace(state, log("controller", "开启下一次学习，保留当前任务和原始证据", "rule"))
        elif action == "resume":
            target = next((task for task in state["archive"] if task["id"] == command.task_id), None)
            if target is None:
                raise DomainError("找不到可恢复的题目。")
            state["archive"].remove(target)
            self.archive_current(state)
            state["active"] = target
            if target["attempts"]:
                target["status"] = {"pass": "passed", "gap": "needs_repair", "uncertain": "pending"}[target["attempts"][-1]["reviews"][-1]["verdict"]]
            else:
                target["status"] = "awaiting"
            if target["review_id"]:
                review = next(r for r in state["reviews"] if r["id"] == target["review_id"])
                if review["status"] == "unfinished":
                    review["status"] = "active"
            self.trace(state, log("controller", "恢复之前的题目与原有帮助记录", "rule"))
        state["version"] += 1
        result = self.public(state)
        return self.store.commit(state, command.version, raw, result, self.clock().isoformat())

    def public_task(self, task: dict) -> dict:
        return {**task, "problem": BY_ID[task["item_id"]].public()}

    def public(self, state: dict) -> dict:
        evidence = self.evidence(state)
        dimensions = {}
        for dimension in ("definitions", "tool_selection", "proof_construction", "transfer", "delayed_recall"):
            matching = [e for e in evidence if e["latest_verdict"] == "pass"
                        and ((dimension in e["dimensions"]) if dimension != "delayed_recall" else e["label"] == "延迟无提示通过")]
            dimensions[dimension] = {"independent": sum(e["independent_eligible"] for e in matching),
                                     "assisted": sum(not e["independent_eligible"] and not e["previously_seen"] for e in matching),
                                     "repeated": sum(e["previously_seen"] for e in matching)}
        return {"id": state["id"], "version": state["version"], "mode": self.team.mode,
                "created_at": state["created_at"], "scope": state["scope"], "scope_source": state["scope_source"],
                "study_session": state["study_session"], "active": self.public_task(state["active"]),
                "archive": [self.public_task(task) for task in state["archive"]],
                "reviews": [{**review, "due": self.due(state, review)} for review in state["reviews"]],
                "evidence": evidence, "dimensions": dimensions, "trace": state["trace"],
                "practice_remaining": sum(item.id in PRACTICE_IDS and item.topic in state["scope"]
                                          and item.id not in self.seen_ids(state) for item in ITEMS)}

    def get(self, session_id: str) -> dict:
        return self.public(self.store.get(session_id))

    def export(self, session_id: str) -> dict:
        return {"format": "proof-learning-evidence-v1", "exported_at": self.clock().isoformat(),
                "record": self.get(session_id), "events": self.store.events(session_id)}

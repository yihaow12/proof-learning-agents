"""Four bounded roles. Only the controller may commit learning state."""

from .curriculum import CONVENTIONS, TOPICS, Item
from .models import Choice, Explanation, ProviderError, Review


def log(role: str, action: str, status: str, metadata: dict | None = None) -> dict:
    return {"role": role, "action": action, "status": status, **(metadata or {})}


class TeachingDesigner:
    def __init__(self, provider=None):
        self.provider = provider

    def choose(self, candidates: list[Item], evidence: list[dict]) -> tuple[Item, dict]:
        if not self.provider:
            return candidates[0], log("designer", "选择范围内的新题", "rule")
        try:
            choice, metadata = self.provider.complete(
                "teaching_designer",
                "Select exactly one suitable proof exercise from the allowed candidates. Use the learner's actual evidence. Do not infer mastery from missing data or assisted completion. Prefer the first candidate when there is no evidence. Never invent an item id. Reason in Chinese.",
                {"candidates": [item.public() for item in candidates], "evidence": evidence[-12:]}, Choice,
            )
            selected = next((item for item in candidates if item.id == choice.item_id), None)
            if selected is None:
                raise ProviderError("Invalid candidate.")
            return selected, log("designer", "选择范围内的新题", "model", metadata)
        except ProviderError:
            return candidates[0], log("designer", "模型选题失败，按已验证题单顺序选择", "fallback")


class ProofReviewer:
    def __init__(self, provider=None):
        self.provider = provider

    def review(self, item: Item, answer: str, scope: list[str]) -> tuple[Review, dict]:
        if not self.provider:
            return Review(verdict="uncertain", summary="原答已保存。离线演示无法审查任意证明，未记为通过。",
                          first_gap="", valid_steps=[], dimensions=[], methods=[]), log("reviewer", "保存原答，等待真实审查", "demo")
        try:
            result, metadata = self.provider.complete(
                "proof_reviewer",
                "Independently review the student's submitted proof, not an imagined completed proof. Check quantifiers, signs, zero cases, hypotheses, circularity, and every essential inference. Accept any correct route permitted by the problem, even if different from a conventional solution. A correct conclusion without a proof is not pass. Do not treat the student's self-assessment as evidence. Return pass only when all requested parts are established; use uncertain if you cannot reliably decide. In Chinese, give a short verdict and at most the first essential gap, WITHOUT completing the proof, revealing a solution, or proposing a next step. valid_steps must refer to the submitted text. dimensions may only include supported dimensions from the supplied list and must be empty unless pass. methods name only methods actually demonstrated. Do not assume the tutor's opinion; none is provided.",
                {"problem": item.public(), "student_proof": answer, "conventions": CONVENTIONS,
                 "allowed_dimensions": item.dimensions, "self_reported_scope": scope}, Review,
            )
            if result.verdict != "pass":
                result.dimensions = []
            else:
                result.dimensions = [d for d in dict.fromkeys(result.dimensions) if d in item.dimensions]
                result.first_gap = ""
            return result, log("reviewer", "独立审查原证明", "model", metadata)
        except ProviderError as error:
            return Review(verdict="uncertain", summary=str(error), first_gap="", valid_steps=[],
                          dimensions=[], methods=[]), log("reviewer", "审查未完成，保留不确定性", "failed")


class AssessmentAgent:
    def __init__(self, provider=None):
        self.provider = provider

    def choose(self, candidates: list[Item], evidence: list[dict], kind: str) -> tuple[Item, dict]:
        if not self.provider:
            return candidates[0], log("assessor", "选择未见过的复测题", "rule")
        try:
            result, metadata = self.provider.complete(
                "assessment_agent",
                "Choose exactly one unseen assessment item from the candidates, focusing on the evidence gap and conceptual transfer. Do not choose an item outside the list. This is an assessment, so do not give hints. Candidate eligibility and due dates are enforced by the controller. Reason in Chinese.",
                {"candidates": [item.public() for item in candidates], "evidence": evidence[-12:], "kind": kind}, Choice,
            )
            selected = next((item for item in candidates if item.id == result.item_id), None)
            if selected is None:
                raise ProviderError("Invalid candidate.")
            return selected, log("assessor", "选择未见过的复测题", "model", metadata)
        except ProviderError:
            return candidates[0], log("assessor", "模型选题失败，使用范围内未见题", "fallback")


class MainTutor:
    def __init__(self, provider=None):
        self.provider = provider

    def explain(self, topic: str) -> tuple[str, dict]:
        lesson = TOPICS[topic]["lesson"]
        if not self.provider:
            return lesson, log("tutor", "按请求解释概念", "reference")
        try:
            output, metadata = self.provider.complete(
                "main_tutor",
                "Explain the supplied mathematical concept clearly in Chinese with one small example. Stay within the supplied reference and prerequisites. Do not invent textbook citations. Do not introduce a new exercise or ask any questions; the learner already has one active exercise. No current exercise or its answer is provided to you.",
                {"topic": TOPICS[topic]["label"], "reference": lesson}, Explanation,
            )
            return output.text, log("tutor", "按请求解释概念", "model", metadata)
        except ProviderError:
            return lesson, log("tutor", "模型讲解失败，使用已核对的概念说明", "fallback")

    @staticmethod
    def feedback(review: Review) -> str:
        # Render the review without another model rewriting the mathematical judgment.
        labels = {"pass": "这份证明通过本次审查。", "gap": "这份证明还有需要补足的部分。", "uncertain": "本次暂不作通过判断。"}
        parts = [labels[review.verdict], review.summary]
        if review.first_gap:
            parts.append("首个关键缺口：" + review.first_gap)
        return "\n\n".join(part for part in parts if part)


class Team:
    def __init__(self, provider=None):
        self.designer = TeachingDesigner(provider)
        self.reviewer = ProofReviewer(provider)
        self.assessor = AssessmentAgent(provider)
        self.tutor = MainTutor(provider)
        self.mode = "live" if provider else "demo"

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
            return candidates[0], log("designer", "Select a new item within scope", "rule")
        try:
            choice, metadata = self.provider.complete(
                "teaching_designer",
                "Select exactly one suitable proof exercise from the allowed candidates. Use the learner's actual evidence. Do not infer mastery from missing data or assisted completion. Prefer the first candidate when there is no evidence. Never invent an item id. Give the reason in English.",
                {"candidates": [item.public() for item in candidates], "evidence": evidence[-12:]}, Choice,
            )
            selected = next((item for item in candidates if item.id == choice.item_id), None)
            if selected is None:
                raise ProviderError("Invalid candidate.")
            return selected, log("designer", "Select a new item within scope", "model", metadata)
        except ProviderError:
            return candidates[0], log("designer", "Model selection failed; use the verified item order", "fallback")


class ProofReviewer:
    def __init__(self, provider=None):
        self.provider = provider

    def review(self, item: Item, answer: str, scope: list[str]) -> tuple[Review, dict]:
        if not self.provider:
            return Review(verdict="uncertain", summary="The submitted answer has been saved. Offline demo mode cannot review arbitrary proofs; no pass has been recorded.",
                          first_gap="", valid_steps=[], dimensions=[], methods=[]), log("reviewer", "Save the original answer; await a live review", "demo")
        try:
            result, metadata = self.provider.complete(
                "proof_reviewer",
                "Independently review the student's submitted proof, not an imagined completed proof. Check quantifiers, signs, zero cases, hypotheses, circularity, and every essential inference. Accept any correct route permitted by the problem, even if different from a conventional solution. A correct conclusion without a proof is not pass. Do not treat the student's self-assessment as evidence. Return pass only when all requested parts are established; use uncertain if you cannot reliably decide. In English, give a short verdict and at most the first essential gap, WITHOUT completing the proof, revealing a solution, or proposing a next step. valid_steps must refer to the submitted text. dimensions may only include supported dimensions from the supplied list and must be empty unless pass. methods name only methods actually demonstrated. Do not assume the tutor's opinion; none is provided.",
                {"problem": item.public(), "student_proof": answer, "conventions": CONVENTIONS,
                 "allowed_dimensions": item.dimensions, "self_reported_scope": scope}, Review,
            )
            if result.verdict != "pass":
                result.dimensions = []
            else:
                result.dimensions = [d for d in dict.fromkeys(result.dimensions) if d in item.dimensions]
                result.first_gap = ""
            return result, log("reviewer", "Independently review the submitted proof", "model", metadata)
        except ProviderError as error:
            return Review(verdict="uncertain", summary=str(error), first_gap="", valid_steps=[],
                          dimensions=[], methods=[]), log("reviewer", "Review incomplete; retain uncertainty", "failed")


class AssessmentAgent:
    def __init__(self, provider=None):
        self.provider = provider

    def choose(self, candidates: list[Item], evidence: list[dict], kind: str) -> tuple[Item, dict]:
        if not self.provider:
            return candidates[0], log("assessor", "Select an unseen assessment item", "rule")
        try:
            result, metadata = self.provider.complete(
                "assessment_agent",
                "Choose exactly one unseen assessment item from the candidates, focusing on the evidence gap and conceptual transfer. Do not choose an item outside the list. This is an assessment, so do not give hints. Candidate eligibility and due dates are enforced by the controller. Give the reason in English.",
                {"candidates": [item.public() for item in candidates], "evidence": evidence[-12:], "kind": kind}, Choice,
            )
            selected = next((item for item in candidates if item.id == result.item_id), None)
            if selected is None:
                raise ProviderError("Invalid candidate.")
            return selected, log("assessor", "Select an unseen assessment item", "model", metadata)
        except ProviderError:
            return candidates[0], log("assessor", "Model selection failed; use an unseen item within scope", "fallback")


class MainTutor:
    def __init__(self, provider=None):
        self.provider = provider

    def explain(self, topic: str) -> tuple[str, dict]:
        lesson = TOPICS[topic]["lesson"]
        if not self.provider:
            return lesson, log("tutor", "Explain the concept as requested", "reference")
        try:
            output, metadata = self.provider.complete(
                "main_tutor",
                "Explain the supplied mathematical concept clearly in English with one small example. Stay within the supplied reference and prerequisites. Do not invent textbook citations. Do not introduce a new exercise or ask any questions; the learner already has one active exercise. No current exercise or its answer is provided to you.",
                {"topic": TOPICS[topic]["label"], "reference": lesson}, Explanation,
            )
            return output.text, log("tutor", "Explain the concept as requested", "model", metadata)
        except ProviderError:
            return lesson, log("tutor", "Model explanation failed; use the checked concept reference", "fallback")

    @staticmethod
    def feedback(review: Review) -> str:
        # Render the review without another model rewriting the mathematical judgment.
        labels = {"pass": "This proof passes the current review.", "gap": "This proof has a gap that needs repair.", "uncertain": "No pass judgment is made at this time."}
        parts = [labels[review.verdict], review.summary]
        if review.first_gap:
            parts.append("First essential gap: " + review.first_gap)
        return "\n\n".join(part for part in parts if part)


class Team:
    def __init__(self, provider=None):
        self.designer = TeachingDesigner(provider)
        self.reviewer = ProofReviewer(provider)
        self.assessor = AssessmentAgent(provider)
        self.tutor = MainTutor(provider)
        self.mode = "live" if provider else "demo"

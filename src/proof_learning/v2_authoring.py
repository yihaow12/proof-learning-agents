"""Local, offline pilot authoring and review console. No learner route invokes it."""

import argparse
import hashlib
import json
from uuid import uuid4

from .models import DomainError
from .store import Store, encode
from .v2_catalog import (BANK_VERSION, FIXTURE_REVIEWER, RUBRIC_REVISION, blind_packet, create_revision,
                         get_manifest, has_approval_decision, install_catalog, practice_lineage_clear, private_packet,
                         record_first_solution, release_fixture_manifest, transition)
from .v2_common import open_pilot_store
from .v2_fixtures import install_fixtures


TEMPLATE = "synthetic-practice-template-r1"
DIFFICULTIES = {
    "common-divisors-linear-combinations": "missing-linear-combination",
    "coprimality-divisibility": "missing-coprimality-condition",
}


def authoring_input(db, sequence_id, revision_id, difficulty):
    """Only pinned, approved public practice can enter the template input."""
    manifest = get_manifest(db, sequence_id)
    if difficulty != DIFFICULTIES.get(sequence_id):
        raise DomainError("Unknown difficulty for this sequence.")
    pinned = {manifest["initial"], *manifest["supplemental"]}
    if revision_id not in pinned or not practice_lineage_clear(db, revision_id):
        raise DomainError("This source is ineligible for practice authoring.", 409)
    pending = [revision_id]
    checked = set()
    while pending:
        rid = pending.pop()
        if rid in checked:
            continue
        checked.add(rid)
        row = db.execute("""SELECT revision_id, origin_json, content_hash, intended_use,
             approval_version, approval_state, json_extract(origin_json, '$.practice_role') AS practice_role,
             json_extract(private_json, '$.rubric_revision') AS rubric_revision FROM item_revisions r
             WHERE revision_id=? AND family_id=? AND intended_use='practice' AND reserved_lineage=0
             AND approval_state='approved' AND NOT EXISTS (
               SELECT 1 FROM item_revisions s WHERE s.reserved_lineage=1
               AND (s.item_id=r.item_id OR s.novelty_group_id=r.novelty_group_id))""",
                         (rid, sequence_id)).fetchone()
        if (not row or json.loads(row["origin_json"]).get("evidence_kind") != "synthetic"
                or row["rubric_revision"] != manifest["rubric_revision"]
                or not has_approval_decision(db, row)):
            raise DomainError("This source is ineligible for practice authoring.", 409)
        role = "initial" if rid == manifest["initial"] else "supplemental"
        if rid == revision_id and (row["content_hash"] != manifest["revision_hashes"][rid]
                                   or row["practice_role"] != role):
            raise DomainError("The source revision no longer matches the binding.", 409)
        pending.extend(json.loads(row["origin_json"])["parent_revision_ids"])
    public = json.loads(db.execute("SELECT public_json FROM item_revisions WHERE revision_id=?",
                                   (revision_id,)).fetchone()[0])
    return {"template_revision": TEMPLATE, "sequence_id": sequence_id, "difficulty": difficulty,
            "source_revision_id": revision_id, "source_hash": manifest["revision_hashes"][revision_id],
            "public_practice": public, "evidence_kind": "synthetic"}


def draft_variant(payload, variant_number):
    """An offline test double for one bounded drafting call."""
    n = variant_number
    if payload["difficulty"] == "missing-linear-combination":
        prompt = f"If d divides a and d divides {n}a+b, show that d divides b."
        step = f"Subtract {n}a from {n}a+b."
        solution = f"Write a=du and {n}a+b=dv. Then b=d(v-{n}u), an integer multiple of d."
    else:
        prompt = f"If a positive integer divides both {n} and {n+1}, determine it and justify your answer."
        step = "Consider the difference of the two given multiples."
        solution = f"A common divisor divides {n+1}-{n}=1, so the positive divisor must be 1."
    public = {"title": "Synthetic practice variation", "prompt": prompt,
              "conventions": payload["public_practice"]["conventions"], "source": "Synthetic offline draft"}
    private = {"reference_proof": solution, "alternatives": ["Any valid argument is acceptable."],
               "hints": [{"text": "Restate the hypotheses.", "method_cue": False, "substantive_answer": False},
                         {"text": step, "method_cue": True, "substantive_answer": True},
                         {"text": solution, "method_cue": True, "substantive_answer": True}],
               "rubric_revision": RUBRIC_REVISION, "method_prescribed": False,
               "rubric": {"measures_method_choice": True,
                          "criteria": [{"criterion_id": "proof", "description": "Justify the conclusion."}]}}
    return public, private


def draft(store, request_id, sequence_id, revision_id, difficulty):
    if not request_id.strip() or len(request_id) > 128:
        raise DomainError("Supply a nonempty authoring request ID of at most 128 characters.")
    identity = hashlib.sha256(request_id.encode()).hexdigest()
    output_id = "synthetic-draft-" + identity + "-r1"
    fingerprint = Store.fingerprint([sequence_id, revision_id, difficulty])
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        found = db.execute("SELECT origin_json FROM item_revisions WHERE revision_id=?", (output_id,)).fetchone()
        if found:
            origin = json.loads(found[0])
            if origin["request_fingerprint"] != fingerprint:
                raise DomainError("Authoring request ID conflict.", 409)
            return origin["authoring_receipt"]
        payload = authoring_input(db, sequence_id, revision_id, difficulty)
        variant = 2 + int(identity[:4], 16) % 39
        public, private = draft_variant(payload, variant)
        receipt = {"revision_id": output_id, "authoring_run_id": uuid4().hex, "request_id": request_id,
                   "initial_state": "in_review", "evidence_kind": "synthetic"}
        origin = {"kind": "project_authored", "evidence_kind": "synthetic", "source": BANK_VERSION,
                  "generator": "offline-template", "provider": None, "model": None, "variant_number": variant,
                  "template_revision": TEMPLATE, "authoring_run_id": receipt["authoring_run_id"],
                  "parent_revision_ids": [revision_id], "input_hash": Store.fingerprint(payload),
                  "output_hash": Store.fingerprint([public, private]), "request_fingerprint": fingerprint,
                  "difficulty": difficulty, "authoring_receipt": receipt}
        r = create_revision(db, revision_id=output_id, item_id="synthetic-draft-" + identity,
                            revision_no=1, family_id=sequence_id,
                            novelty_group_id=f"synthetic-template:{difficulty}", intended_use="practice",
                            practice_role="supplemental", origin=origin, public_content=public,
                            private_content=private)
        transition(db, output_id, action="in_review", expected_version=0, content_hash=r["content_hash"],
                   actor="offline-authoring-tool", request_id=f"authoring:{identity}",
                   reason="Synthetic practice variation submitted for review.")
        return receipt


def bind_extra(store, sequence_id, base_revision, revision_id, content_hash):
    """Append one reviewed practice pin in the next immutable sequence revision."""
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        current = get_manifest(db, sequence_id)
        if current["sequence_revision_id"] != base_revision:
            raise DomainError("The sequence has a newer revision. Check the current binding.", 409)
        if revision_id in current["supplemental"]:
            raise DomainError("This revision is already bound.", 409)
        number = current["revision_no"] + 1
        new_revision_id = f"{sequence_id}@r{number}"
        updated = {**current, "revision_no": number, "sequence_revision_id": new_revision_id,
                   "supersedes": base_revision, "supplemental": [*current["supplemental"], revision_id],
                   "revision_hashes": {**current["revision_hashes"], revision_id: content_hash}}
        release_fixture_manifest(db, updated)
        return {"sequence_revision_id": new_revision_id, "sequence_hash": Store.fingerprint(updated),
                "revision_id": revision_id, "content_hash": content_hash, "evidence_kind": "synthetic"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="Dedicated synthetic pilot database.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed", help="Seed or upgrade the isolated synthetic pilot bank.")
    draft_cmd = sub.add_parser("draft", help="Generate a synthetic variation and submit it for review.")
    draft_cmd.add_argument("--request-id", required=True)
    draft_cmd.add_argument("--sequence", required=True, choices=DIFFICULTIES)
    draft_cmd.add_argument("--source", required=True)
    draft_cmd.add_argument("--difficulty", required=True, choices=DIFFICULTIES.values())
    blind = sub.add_parser("blind", help="Open the anonymous first packet.")
    blind.add_argument("--revision", required=True)
    solve = sub.add_parser("solve", help="Record the first independent result.")
    solve.add_argument("--blind-id", required=True)
    solve.add_argument("--solution", required=True)
    packet = sub.add_parser("packet", help="Open the exact private packet after solving.")
    packet.add_argument("--blind-id", required=True)
    decide = sub.add_parser("decide", help="Record an attributable synthetic decision.")
    decide.add_argument("action", choices=("approved", "rejected", "withdrawn"))
    decide.add_argument("--revision", required=True)
    decide.add_argument("--hash", required=True)
    decide.add_argument("--version", required=True, type=int)
    decide.add_argument("--request-id", required=True)
    decide.add_argument("--reason", required=True)
    decide.add_argument("--decision-ref")
    decide.add_argument("--math-finding")
    decide.add_argument("--use-finding")
    decide.add_argument("--disposition", choices=("revise", "discard"))
    bind = sub.add_parser("bind-extra", help="Append an approved exact revision to a new sequence version.")
    bind.add_argument("--sequence", required=True, choices=DIFFICULTIES)
    bind.add_argument("--base-revision", required=True)
    bind.add_argument("--revision", required=True)
    bind.add_argument("--hash", required=True)
    args = parser.parse_args()
    try:
        store = open_pilot_store(args.db)
        install_catalog(store)
        if args.command == "seed":
            install_fixtures(store)
            result = {"bank_version": BANK_VERSION, "evidence_kind": "synthetic"}
        elif args.command == "draft":
            result = draft(store, args.request_id, args.sequence, args.source, args.difficulty)
        elif args.command == "bind-extra":
            result = bind_extra(store, args.sequence, args.base_revision, args.revision, args.hash)
        else:
            with store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                if args.command == "blind":
                    row = db.execute("SELECT blind_id FROM blind_reviews WHERE revision_id=?",
                                     (args.revision,)).fetchone()
                    if not row:
                        raise DomainError("Review packet unavailable.", 404)
                    result = blind_packet(db, row[0])
                elif args.command == "solve":
                    record_first_solution(db, args.blind_id, args.solution)
                    result = {"first_solution_recorded": True}
                elif args.command == "packet":
                    result = private_packet(db, args.blind_id)
                else:
                    result = transition(db, args.revision, action=args.action, expected_version=args.version,
                                        content_hash=args.hash, actor=FIXTURE_REVIEWER, request_id=args.request_id,
                                        reason=args.reason, decision_ref=args.decision_ref,
                                        math_finding=args.math_finding, use_finding=args.use_finding,
                                        disposition=args.disposition)
    except (DomainError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

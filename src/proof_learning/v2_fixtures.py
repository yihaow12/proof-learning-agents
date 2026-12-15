"""Explicitly synthetic content and review decisions for isolated integration runs."""

import hashlib
import logging

from .models import DomainError
from .v2_catalog import (FIXTURE_REVIEWER, LEGACY_BANK_VERSION, RELEASE_POLICY, RUBRIC_REVISION,
                         SEQUENCES, SKILL_MAP_REVISION, create_revision, get_revision, install_catalog,
                         private_packet, record_first_solution, release_fixture_manifest, transition,
                         upgrade_fixture_manifest)


# These short, synthetic problems exercise content transport. No suitability or
# mathematical approval by a project reviewer is represented.
EXAMPLES = {
    "LC": {
        "INITIAL": ("Show that every common divisor of 42 and 55 divides 13.",
                    "If d divides 42 and 55, it divides their difference 13."),
        "EXTRA-A": ("Show that 8n+3 and 5n+2 have no positive common divisor greater than 1.",
                    "Every common divisor divides 8(5n+2)-5(8n+3)=1."),
        "EXTRA-B": ("If d divides 2x+3y and 3x+4y, show that d divides y.",
                    "The difference 3(2x+3y)-2(3x+4y)=y is divisible by d."),
        "IMMEDIATE": ("Can 8u+12v equal 6 for integers u and v? Justify your answer.",
                      "Four divides every possible left side and does not divide 6."),
        "DELAYED": ("Find the least positive integer among the numbers 15u+27v.",
                    "Every such expression is divisible by 3 and 15(2)+27(-1)=3.")},
    "CD": {
        "INITIAL": ("Use the definition of coprimality to show that if gcd(a,b)=1 "
                    "and d is a positive divisor of both a and b, then d=1.",
                    "The largest positive common divisor is 1, so 1 <= d <= 1."),
        "EXTRA-A": ("Given gcd(m,n)=1, can a prime divide both m+n and n? Explain.",
                    "Such a prime would divide (m+n)-n=m as well as n, contrary to coprimality."),
        "EXTRA-B": ("Find two positive integers with gcd 1 whose sum is divisible by 6.",
                    "One example is 1 and 5. Their only positive common divisor is 1, and 6 divides 6."),
        "IMMEDIATE": ("If x and y are coprime positive integers and x divides y, determine x.",
                      "Then x is a common divisor of x and y, so x must equal 1."),
        "DELAYED": ("If a,b are coprime, can 7 divide both 3a and 5b? Explain.",
                    "Since 7 is prime and divides neither coefficient, it would divide a and b.")}}


def bundle(group, name, *, revision_no=1, example=None, **overrides):
    slot = name if name in EXAMPLES[group] else "INITIAL"
    prompt, solution = example or EXAMPLES[group][slot]
    revision_id = f"SYN-{group}-{name}-r{revision_no}"
    marker = hashlib.sha256(revision_id.encode()).hexdigest()[:10]
    use = {"IMMEDIATE": "reserved_immediate", "DELAYED": "reserved_delayed",
           "NEAR-COPY": "reserved_delayed"}.get(name, "practice")
    role = ("initial" if name == "INITIAL" else "supplemental") if use == "practice" else None
    hints = [{"text": f"Hint {i} ({marker}). {s}", "method_cue": i > 1, "substantive_answer": i == 3}
             for i, s in enumerate(("State the goal in your own words.", "Use the definition of divisibility.",
                                    solution), 1)]
    private = {"rubric_revision": RUBRIC_REVISION, "reference_proof": f"Solution {marker}. {solution}",
               "alternatives": ["Any complete argument establishing the same conclusion."],
               "hints": hints, "method_prescribed": group == "CD" and slot == "INITIAL",
               "rubric": {"measures_method_choice": True,
                          "criteria": [{"criterion_id": "proof",
                                        "description": "Support the conclusion with a valid argument."}]}}
    return dict(revision_id=revision_id, item_id=f"SYN-{group}-{name}", revision_no=revision_no,
                family_id=SEQUENCES[group], novelty_group_id=f"syn-{group}-{name}",
                intended_use=use, practice_role=role,
                origin={"kind": "project_authored", "evidence_kind": "synthetic",
                        "source": LEGACY_BANK_VERSION, "parent_revision_ids": []},
                public_content={"title": f"Synthetic exercise {marker}", "prompt": f"[Q-{marker}] {prompt}",
                                "conventions": "All variables are integers unless specified otherwise.",
                                "source": "Synthetic integration fixture"},
                private_content=private) | overrides


def seed_decision(db, r, state):
    rid = r["revision_id"]

    def move(action, version, **fields):
        return transition(db, rid, action=action, content_hash=r["content_hash"],
                          expected_version=version, actor=FIXTURE_REVIEWER,
                          request_id=f"seed:{rid}:{action}", reason="Synthetic lifecycle fixture.", **fields)
    if state == "draft":
        return
    blind_id = move("in_review", 0)["blind_id"]
    if state == "in_review":
        return
    record_first_solution(db, blind_id, "Synthetic test-double response to the blind packet.")
    private_packet(db, blind_id)
    action = "rejected" if state == "rejected" else "approved"
    move(action, 1, decision_ref=f"fixture-decision:{rid}", math_finding="Synthetic mathematical check.",
         use_finding="Synthetic purpose-specific check.", disposition="revise" if action == "rejected" else None)
    if state == "withdrawn":
        move("withdrawn", 2)


def install_fixtures(store):
    """Seed the opted-in synthetic pilot once, atomically."""
    install_catalog(store)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM sequence_revisions LIMIT 1").fetchone():
            for group in SEQUENCES:
                # Quarantine a broken history in place. Reopening must never repair
                # it by guessing a parent or fall back to an older release.
                db.execute("SAVEPOINT upgrade_family")
                try:
                    upgrade_fixture_manifest(db, group)
                except DomainError as error:
                    db.execute("ROLLBACK TO upgrade_family")
                    logging.getLogger(__name__).warning(
                        "Cannot upgrade synthetic sequence %s. History preserved for inspection. %s",
                        group, error.message)
                finally:
                    db.execute("RELEASE upgrade_family")
            return
        if db.execute("SELECT 1 FROM item_revisions LIMIT 1").fetchone():
            raise ValueError("Install these fixtures in an empty pilot bank.")
        for group, family_id in SEQUENCES.items():
            ids = {}
            hashes = {}
            for name in EXAMPLES[group]:
                revision = create_revision(db, **bundle(group, name))
                seed_decision(db, revision, "approved")
                ids[name] = revision["revision_id"]
                hashes[ids[name]] = revision["content_hash"]
            initial = get_revision(db, ids["INITIAL"])
            updated = bundle(group, "INITIAL", revision_no=2)
            updated["public_content"]["prompt"] += " Explain the conclusion explicitly."
            updated["origin"]["parent_revision_ids"] = [initial["revision_id"]]
            create_revision(db, **updated)
            for name, state in [("DRAFT", "draft"), ("REJECTED", "rejected"), ("WITHDRAWN", "withdrawn"),
                                ("NEAR-COPY", "draft"), ("FOREIGN", "approved")]:
                options = bundle(group, name)
                if name == "NEAR-COPY":
                    delayed = get_revision(db, ids["DELAYED"])
                    options["origin"]["parent_revision_ids"] = [ids["DELAYED"]]
                    options["novelty_group_id"] = delayed["novelty_group_id"]
                    options["public_content"]["prompt"] = delayed["public_content"]["prompt"] + " Supply details."
                    options["private_content"] = delayed["private_content"]
                if name == "FOREIGN":
                    options["family_id"] = "synthetic-unrelated-family"
                seed_decision(db, create_revision(db, **options), state)
            release_fixture_manifest(db, {
                "sequence_id": family_id, "sequence_revision_id": f"SYN-{group}-rc2-r1",
                "revision_no": 1, "family_id": family_id, "initial": ids["INITIAL"],
                "supplemental": [ids["EXTRA-A"], ids["EXTRA-B"]],
                "immediate": ids["IMMEDIATE"], "delayed": ids["DELAYED"], "revision_hashes": hashes,
                "evidence_kind": "synthetic", **RELEASE_POLICY,
                "related_skill_map_revision": SKILL_MAP_REVISION, "rubric_revision": RUBRIC_REVISION})

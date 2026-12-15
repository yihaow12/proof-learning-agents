"""Round 2 regressions for repeat exposure, session boundaries and content isolation."""

import unittest
from tempfile import TemporaryDirectory

from proof_learning.models import DomainError
from proof_learning.store import encode
from proof_learning.v2_authoring import DIFFICULTIES, authoring_input
from proof_learning.v2_catalog import (SEQUENCES, create_revision, eligible_revisions, get_manifest,
                                       get_revision, release_fixture_manifest)
from proof_learning.v2_common import V2Error
from proof_learning.v2_fixtures import bundle, seed_decision
from tests.helpers import Clock
from tests.test_v2_integration import FixtureGrader, Journey, REPAIR, make_app
from tests.test_v2_release import insert_unchecked, successor


def replace_pin(db, manifest, slot, options):
    """Create a separately reviewed candidate at the next release number."""
    revision = create_revision(db, **options)
    seed_decision(db, revision, "approved")
    hashes = manifest["revision_hashes"].copy()
    del hashes[manifest[slot]]
    hashes[revision["revision_id"]] = revision["content_hash"]
    return successor(manifest, revision_hashes=hashes, **{slot: revision["revision_id"]})


class ExposureTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.clock = Clock()
        self.app = make_app(directory.name, self.clock, FixtureGrader())
        self.flow = self.app.state.pilot

    def test_stable_item_cannot_fill_two_assessments_even_with_new_group(self):
        with self.flow.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for group, family in SEQUENCES.items():
                base = get_manifest(db, family)
                immediate = get_revision(db, base["immediate"])
                options = bundle(group, "REPEAT", revision_no=3, item_id=immediate["item_id"],
                                 intended_use="reserved_delayed", practice_role=None,
                                 public_content=immediate["public_content"],
                                 private_content=immediate["private_content"])
                options["origin"]["parent_revision_ids"] = [base["immediate"]]
                bad = replace_pin(db, base, "delayed", options)
                with self.assertRaises(DomainError) as error:
                    release_fixture_manifest(db, bad)
                self.assertEqual(error.exception.status, 409)
                self.assertEqual(get_manifest(db, family), base)
                insert_unchecked(db, bad)
                self.assertEqual(eligible_revisions(db, bad, "delayed", set()), [])

    def test_relabeling_a_seen_item_does_not_reset_exposure_across_records(self):
        for group, family in SEQUENCES.items():
            original = self.flow.start(family)
            with self.flow.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                base = get_manifest(db, family)
                options = bundle(group, "RELABELED", revision_no=3, practice_role="initial",
                                 item_id=original["active"]["item_id"])
                options["origin"]["parent_revision_ids"] = [base["initial"]]
                release_fixture_manifest(db, replace_pin(db, base, "initial", options))
            with self.assertRaises(V2Error) as error:
                self.flow.start(family)
            self.assertEqual(error.exception.code, "no_eligible_practice")
            self.assertEqual(self.flow.get(original["id"]), original)

    def test_prior_assignment_discovered_at_receipt_is_excluded_without_losing_proof(self):
        for group, match in (("LC", "item_id"), ("CD", "novelty_group_id")):
            pilot = Journey(self, self.app, group)
            pilot.submit(REPAIR, "valid")
            pilot.act("close_initial")
            pilot.act("assign_immediate")
            pilot.submit(REPAIR, "valid")
            pilot.act("close_episode", immediate_outcome="completed")
            self.clock.advance(7)
            pilot.act("assign_delayed")
            # Model an older record where a repeated display was already assigned.
            record = self.flow.store.get(pilot.state["id"])
            record["archive"][-1][match] = record["active"][match]
            with self.flow.store.connect() as db:
                db.execute("UPDATE sessions SET state=? WHERE id=?", (encode(record), record["id"]))
            attempt = pilot.submit(REPAIR, "valid")
            snapshot = attempt["help_snapshot"]
            self.assertEqual(snapshot["first_novel_attempt"], "no")
            self.assertIn("repeated", snapshot["measurement_eligibility"])
            self.assertNotIn("eligible", snapshot["measurement_eligibility"])
            self.assertIsNone(snapshot["retention_interpretation"])
            self.assertEqual(attempt["reviews"][0]["independent_method_choice"], "not_assessable")
            self.assertEqual(attempt["original_answer"], REPAIR)

    def assert_switch_refused(self, pilot):
        before = pilot.refresh()
        self.assertNotIn("new_session", before["allowed_actions"])
        export = self.flow.export(before["id"])
        response = pilot.send("new_session")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "review_in_progress")
        self.assertEqual(pilot.refresh(), before)
        self.assertEqual(self.flow.export(before["id"]), export)

    def test_pending_review_holds_session_while_help_and_exact_replay_still_work(self):
        for group in SEQUENCES:
            pilot = Journey(self, self.app, group)
            pilot.submit(REPAIR, "valid")
            pilot.act("close_initial")
            pilot.act("assign_immediate")
            original_id = pilot.state["study_session_id"]
            body = pilot.body("submit", answer=REPAIR, **pilot.target())
            receipt = pilot.client.post(pilot.url + "/commands", json=body)
            self.assertEqual(receipt.status_code, 202)
            self.assert_switch_refused(pilot)
            pilot.act("hint", **pilot.target())
            worker = self.app.state.receipts
            claim = worker._claim()
            self.assert_switch_refused(pilot)
            self.assertEqual(pilot.client.post(pilot.url + "/commands", json=body).json(), receipt.json())
            pilot.act("close_episode", immediate_outcome="incomplete")
            self.assert_switch_refused(pilot)
            worker._finish(claim, *worker._grade(claim["snapshot"]))
            self.assertEqual(pilot.refresh()["study_session_id"], original_id)
            self.assertNotEqual(pilot.act("new_session")["study_session_id"], original_id)

    def test_archived_recheck_cannot_cancel_same_session_transfer(self):
        for group in SEQUENCES:
            pilot = Journey(self, self.app, group)
            attempt = pilot.submit(REPAIR, "valid")
            pilot.act("close_initial")
            fields = {k: attempt[k] for k in ("attempt_id", "task_id", "job_id")}
            self.assertEqual(pilot.send("recheck", **fields).status_code, 202)
            self.assert_switch_refused(pilot)
            self.app.state.receipts.run_next()
            self.assertIn("assign_immediate", pilot.refresh()["allowed_actions"])
            self.assertEqual(pilot.act("assign_immediate")["stage"], "immediate")

    def test_reserved_copies_and_unsupported_origins_cannot_be_published_or_used(self):
        with self.flow.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for group, family in SEQUENCES.items():
                other = "CD" if group == "LC" else "LC"
                base = get_manifest(db, family)
                for source in (group, other):
                    delayed = get_revision(db, get_manifest(db, SEQUENCES[source])["delayed"])
                    private = delayed["private_content"]
                    for place, text in (
                            ("title", private["reference_proof"]),
                            ("source", private["hints"][2]["text"]),
                            ("conventions", delayed["public_content"]["prompt"]),
                            ("hint", private["reference_proof"]),
                            ("solution", private["hints"][1]["text"]),
                            ("criterion", private["hints"][2]["text"]),
                            ("origin", delayed["revision_id"]),
                            ("kind", "ai_draft"),
                            ("kind", "unsupported")):
                        with self.subTest(group=group, source=source, place=place):
                            db.execute("SAVEPOINT incorrect_approval")
                            options = bundle(group, "REPLACEMENT", practice_role="initial")
                            copied = "Additional text: " + text.upper().replace(" ", "  \n")
                            if place == "hint":
                                options["private_content"]["hints"][0]["text"] = copied
                            elif place == "solution":
                                options["private_content"]["reference_proof"] = copied
                            elif place == "criterion":
                                options["private_content"]["rubric"]["criteria"][0]["description"] = copied
                            elif place in ("kind", "origin"):
                                options["origin"]["kind" if place == "kind" else "source"] = text
                            else:
                                options["public_content"][place] = copied
                            bad = replace_pin(db, base, "initial", options)
                            with self.assertRaises(DomainError) as error:
                                release_fixture_manifest(db, bad)
                            self.assertEqual(error.exception.status, 409)
                            self.assertEqual(get_manifest(db, family), base)
                            insert_unchecked(db, bad)
                            self.assertEqual(eligible_revisions(db, bad, "initial", set()), [])
                            with self.assertRaises(DomainError):
                                authoring_input(db, family, bad["initial"], DIFFICULTIES[family])
                            db.execute("ROLLBACK TO incorrect_approval")
                            db.execute("RELEASE incorrect_approval")

    def test_immediate_display_cannot_expose_the_delayed_solution(self):
        with self.flow.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for group, family in SEQUENCES.items():
                base = get_manifest(db, family)
                delayed = get_revision(db, base["delayed"])
                options = bundle(group, "EARLY", intended_use="reserved_immediate", practice_role=None)
                options["public_content"]["title"] = delayed["private_content"]["reference_proof"]
                bad = replace_pin(db, base, "immediate", options)
                with self.assertRaises(DomainError):
                    release_fixture_manifest(db, bad)
                self.assertEqual(get_manifest(db, family), base)

    def test_incomplete_reserved_draft_does_not_disable_the_other_family(self):
        with self.flow.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            options = bundle("LC", "DELAYED", revision_no=11)
            del options["private_content"]["hints"]
            with self.assertRaises(DomainError):
                create_revision(db, **options)
            self.assertIsNone(db.execute("SELECT 1 FROM item_revisions WHERE revision_id=?",
                                         (options["revision_id"],)).fetchone())
            for family in SEQUENCES.values():
                current = get_manifest(db, family)
                self.assertEqual(len(eligible_revisions(db, current, "initial", set())), 1)

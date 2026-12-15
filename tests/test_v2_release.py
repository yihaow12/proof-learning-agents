"""Synthetic release, assignment and preflight upgrade regressions."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from proof_learning.agents import Team
from proof_learning.controller import Controller
from proof_learning.models import DomainError
from proof_learning.store import Store, encode
from proof_learning.v2_authoring import DIFFICULTIES, authoring_input
from proof_learning.v2_catalog import (LEGACY_POLICY, RELEASE_POLICY, SEQUENCES, SLOT_USES,
                                       create_revision, eligible_revisions, get_manifest, get_revision,
                                       read_manifest, release_fixture_manifest, transition)
from proof_learning.v2_common import V2Error, open_pilot_store
from proof_learning.v2_fixtures import bundle, install_fixtures, seed_decision
from proof_learning.v2_flow import FlowService
from tests.helpers import Clock


def insert_unchecked(db, manifest, content_hash=None):
    """Simulate a database written before the release gate was installed."""
    db.execute("INSERT INTO sequence_revisions VALUES (?,?,?,?,?,'released',1)",
               (manifest["sequence_revision_id"], manifest["sequence_id"], manifest["revision_no"],
                encode(manifest), content_hash or Store.fingerprint(manifest)))


def successor(base, **changes):
    return {**base, "sequence_revision_id": base["sequence_id"] + "@r2", "revision_no": 2, **changes}


def invalid_bindings(base):
    for key, value in (
            ("ready_for_assignment", False), ("rubric_revision", "wrong-rubric"),
            ("timing_policy_revision", "unsupported"), ("related_skill_map_revision", None),
            ("sequence_id", "unrelated-sequence"), ("evidence_kind", "production"),
            ("revision_hashes", {}), ("supplemental", [base["immediate"], base["delayed"]]),
            ("ready_for_assignment", 1), ("ready_for_assignment", "true"),
            ("family_id", "other"), ("related_skill_map_revision", "unknown-map"),
            ("immediate_anchor_event", "episode_closed"), ("delayed_anchor_event", "initial_phase_closed"),
            ("contract_version", "0.2.0-rc1"), ("bank_version", "preflight-fixtures-0.1"),
            ("revision_hashes", {**base["revision_hashes"], base["delayed"]: "0" * 64}),
            ("revision_hashes", {**base["revision_hashes"], "unused": "0" * 64}),
            ("supplemental", [base["supplemental"][0]] * 2),
            ("supplemental", None), ("unknown_field", "unexpected")):
        yield key, successor(base, **{key: value})
    missing = successor(base)
    del missing["ready_for_assignment"]
    yield "missing readiness", missing
    yield "swapped uses", successor(base, immediate=base["delayed"], delayed=base["immediate"])


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = open_pilot_store(str(Path(directory.name) / "bank.db"))
        install_fixtures(self.store)

    def test_invalid_releases_leave_last_valid_version_assignable(self):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for family in SEQUENCES.values():
                base = get_manifest(db, family)
                for label, invalid in invalid_bindings(base):
                    with self.subTest(family=family, field=label), self.assertRaises(DomainError) as exc:
                        release_fixture_manifest(db, invalid)
                    self.assertEqual(exc.exception.status, 409)
                    self.assertEqual(get_manifest(db, family), base)
                    self.assertEqual(db.execute("SELECT count(*) FROM sequence_revisions WHERE sequence_id=?",
                                                (family,)).fetchone()[0], 1)
                self.assertEqual(eligible_revisions(db, base, "initial", set())[0]["revision_id"], base["initial"])
                # A positive control with the same ID and number rules out rejecting every successor.
                valid = successor(base)
                release_fixture_manifest(db, valid)
                self.assertEqual(get_manifest(db, family), valid)
                with self.assertRaises(DomainError):
                    release_fixture_manifest(db, valid)
                self.assertEqual(get_manifest(db, family, base["sequence_revision_id"]), base)

    def test_start_keeps_prior_release_and_fails_closed_on_an_unchecked_disabled_row(self):
        flow = FlowService(Controller(self.store, Team(), Clock()))
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            original = get_manifest(db, SEQUENCES["CD"])
            with self.assertRaises(DomainError):
                release_fixture_manifest(db, successor(original, ready_for_assignment=False))
            # Catch the refusal inside the transaction so an accidental insertion would commit.
        session = flow.start(SEQUENCES["CD"])
        self.assertEqual(session["sequence_revision_id"], original["sequence_revision_id"])
        self.assertEqual(session["active"]["revision_id"], original["initial"])

        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            insert_unchecked(db, successor(get_manifest(db, SEQUENCES["LC"]), ready_for_assignment=False))
            sessions = db.execute("SELECT * FROM sessions").fetchall()
            events = db.execute("SELECT * FROM events").fetchall()
        with self.assertRaises(V2Error) as refused:
            flow.start(SEQUENCES["LC"])
        self.assertEqual(refused.exception.code, "sequence_unavailable")
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT * FROM sessions").fetchall(), sessions)
            self.assertEqual(db.execute("SELECT * FROM events").fetchall(), events)

    def test_assignment_revalidates_stored_headers_hashes_and_purposes(self):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for family in SEQUENCES.values():
                base = get_manifest(db, family)
                for label, invalid in invalid_bindings(base):
                    with self.subTest(family=family, field=label):
                        db.execute("SAVEPOINT previous_writer")
                        insert_unchecked(db, invalid)
                        for slot in SLOT_USES:
                            self.assertEqual(eligible_revisions(db, invalid, slot, set()), [])
                        db.execute("ROLLBACK TO previous_writer")
                        db.execute("RELEASE previous_writer")
                insert_unchecked(db, successor(base), "f" * 64)
                with self.assertRaises(DomainError):
                    get_manifest(db, family)
                self.assertEqual(eligible_revisions(db, successor(base), "initial", set()), [])

    def test_approval_flag_and_wrong_item_rubric_cannot_authorize_a_pin(self):
        family = SEQUENCES["LC"]
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            base = get_manifest(db, family)
            options = bundle("LC", "OTHER-RUBRIC")
            options["private_content"]["rubric_revision"] = "other-rubric"
            other = create_revision(db, **options)
            seed_decision(db, other, "approved")
            draft = get_revision(db, "SYN-LC-DRAFT-r1")
            db.execute("UPDATE item_revisions SET approval_state='approved' WHERE revision_id=?",
                       (draft["revision_id"],))
            for index, revision in enumerate((other, draft), start=2):
                rid = revision["revision_id"]
                candidate = successor(base, revision_no=index, sequence_revision_id=f"test-{index}",
                                      supplemental=[*base["supplemental"], rid],
                                      revision_hashes={**base["revision_hashes"], rid: revision["content_hash"]})
                with self.assertRaises(DomainError):
                    release_fixture_manifest(db, candidate)
                insert_unchecked(db, candidate)
                self.assertEqual(eligible_revisions(db, candidate, "supplemental", set()), [])
                with self.assertRaises(DomainError):
                    authoring_input(db, family, rid, DIFFICULTIES[family])

    def test_current_decision_version_is_rechecked_after_publication(self):
        family = SEQUENCES["CD"]
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            base = get_manifest(db, family)
            db.execute("UPDATE item_revisions SET approval_version=approval_version+1 WHERE revision_id=?",
                       (base["initial"],))
            self.assertEqual(eligible_revisions(db, base, "initial", set()), [])
            with self.assertRaises(DomainError):
                release_fixture_manifest(db, successor(base))


class UpgradeTests(unittest.TestCase):
    original_hashes = {
        "LC": "a67942669a78dfe5cd6f564e6f9222b461b618a6c0fc3104875ddaceca6fb2c6",
        "CD": "906d8f76b7b70e7e87b8b813ec8852498a9613b38cd5eff14cb2f7fca5cc32eb",
    }

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = open_pilot_store(str(Path(directory.name) / "old.db"))

        def legacy_writer(db, manifest):
            group = manifest["sequence_revision_id"].split("-")[1]
            legacy = {k: v for k, v in manifest.items() if k not in RELEASE_POLICY}
            legacy.update(LEGACY_POLICY, sequence_revision_id=f"SYN-{group}-sequence-r1")
            self.assertEqual(Store.fingerprint(legacy), self.original_hashes[group])
            insert_unchecked(db, legacy)

        with patch("proof_learning.v2_fixtures.release_fixture_manifest", legacy_writer):
            install_fixtures(self.store)

    def test_preflight_upgrade_retains_immutable_history_and_exact_pins(self):
        install_fixtures(self.store)
        install_fixtures(self.store)
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sequence_revisions").fetchone()[0], 4)
            for group, family in SEQUENCES.items():
                current = get_manifest(db, family)
                legacy = read_manifest(db, family, current["supersedes"])
                self.assertEqual(Store.fingerprint(legacy), self.original_hashes[group])
                self.assertEqual(current["revision_hashes"], legacy["revision_hashes"])
                self.assertEqual(current["revision_no"], 2)
                self.assertTrue(RELEASE_POLICY.items() <= current.items())
                self.assertEqual(eligible_revisions(db, legacy, "initial", set()), [])
                self.assertEqual(len(eligible_revisions(db, current, "initial", set())), 1)

    def test_upgrade_does_not_publish_withdrawn_items_or_disable_other_family(self):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            revision = get_revision(db, "SYN-LC-EXTRA-A-r1")
            transition(db, revision["revision_id"], action="withdrawn", expected_version=2,
                       content_hash=revision["content_hash"], actor="fixture-maintainer",
                       request_id="withdraw-before-migration", reason="Synthetic withdrawal.")
        install_fixtures(self.store)
        with self.store.connect() as db:
            with self.assertRaises(DomainError):
                get_manifest(db, SEQUENCES["LC"])
            self.assertEqual(Store.fingerprint(read_manifest(db, SEQUENCES["LC"])), self.original_hashes["LC"])
            self.assertEqual(get_manifest(db, SEQUENCES["CD"])["revision_no"], 2)

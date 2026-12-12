"""Local synthetic catalog, batch authoring and review checks."""

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

from proof_learning.agents import Team
from proof_learning.controller import Controller
from proof_learning.models import DomainError
from proof_learning.store import Store
from proof_learning.v2_authoring import DIFFICULTIES, authoring_input, bind_extra, draft, draft_variant
from proof_learning.v2_catalog import (FIXTURE_REVIEWER, blind_packet, create_revision, eligible_revisions,
                                       get_manifest, get_revision, private_packet, record_first_solution,
                                       release_fixture_manifest, transition)
from proof_learning.v2_common import open_pilot_store
from proof_learning.v2_fixtures import SEQUENCES, bundle, install_fixtures, seed_decision
from proof_learning.v2_flow import FlowService
from proof_learning.v2_receipts import ReceiptService, Submit
from tests.helpers import Clock


class CatalogTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = open_pilot_store(str(Path(directory.name) / "pilot.db"))
        self.family = SEQUENCES["LC"]
        install_fixtures(self.store)

    def test_only_intended_approved_pinned_revisions_can_be_selected(self):
        with self.store.connect() as db:
            manifest = get_manifest(db, self.family)
            self.assertEqual(len(eligible_revisions(db, manifest, "supplemental", set())), 2)
            for name in ("DRAFT", "REJECTED", "WITHDRAWN", "NEAR-COPY", "FOREIGN", "IMMEDIATE", "DELAYED"):
                r = get_revision(db, f"SYN-LC-{name}-r1")
                tampered = copy.deepcopy(manifest)
                tampered["supplemental"] = [r["revision_id"]]
                tampered["revision_hashes"][r["revision_id"]] = r["content_hash"]
                self.assertEqual(eligible_revisions(db, tampered, "supplemental", set()), [])
            seen = {r["novelty_group_id"] for r in eligible_revisions(db, manifest, "supplemental", set())}
            self.assertEqual(eligible_revisions(db, manifest, "supplemental", seen), [])
            tampered = copy.deepcopy(manifest)
            tampered["revision_hashes"][tampered["initial"]] = "f" * 64
            self.assertEqual(eligible_revisions(db, tampered, "initial", set()), [])

    def test_withdrawal_preserves_bytes_and_seed_does_not_resurrect(self):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            r = get_revision(db, "SYN-LC-INITIAL-r1")
            args = dict(action="withdrawn", expected_version=2, content_hash=r["content_hash"],
                        actor="test-operator", request_id="withdraw-01", reason="Synthetic withdrawal.")
            original = transition(db, r["revision_id"], **args)
            self.assertEqual(transition(db, r["revision_id"], **args), original)
            with self.assertRaises(DomainError):
                transition(db, r["revision_id"], **(args | {"reason": "Changed reason."}))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE item_revisions SET public_json='{}' WHERE revision_id=?", (r["revision_id"],))
        install_fixtures(self.store)
        with self.store.connect() as db:
            self.assertEqual(get_revision(db, r["revision_id"])["public_content"], r["public_content"])
            self.assertEqual(get_revision(db, "SYN-LC-INITIAL-r2")["approval_state"], "draft")
            self.assertEqual(eligible_revisions(db, get_manifest(db, self.family), "initial", set()), [])

    def test_batch_payload_and_lineage_isolation(self):
        diff = DIFFICULTIES[self.family]
        source = "SYN-LC-INITIAL-r1"
        with self.store.connect() as db:
            reserved = [get_revision(db, f"SYN-LC-{name}-r1") for name in ("IMMEDIATE", "DELAYED")]
            with self.assertRaises(DomainError):
                create_revision(db, **bundle("LC", "ALIAS", origin={"parent_revision_ids":
                                             [reserved[1]["revision_id"]], "evidence_kind": "synthetic"}))
            with self.assertRaises(DomainError):
                create_revision(db, **bundle("LC", "ALIAS", novelty_group_id=reserved[0]["novelty_group_id"]))
        with patch("proof_learning.v2_authoring.draft_variant", wraps=draft_variant) as generate:
            for source_id in ("SYN-LC-IMMEDIATE-r1", "SYN-LC-DELAYED-r1", "SYN-LC-NEAR-COPY-r1",
                              "SYN-LC-REJECTED-r1", "SYN-LC-FOREIGN-r1", "note-derived-from-test"):
                with self.assertRaises(DomainError):
                    draft(self.store, "bad", self.family, source_id, diff)
            generate.assert_not_called()
            receipt = draft(self.store, "valid", self.family, source, diff)
            self.assertEqual(draft(self.store, "valid", self.family, source, diff), receipt)
            with self.assertRaises(DomainError):
                draft(self.store, "valid", self.family, "SYN-LC-EXTRA-A-r1", diff)
            generate.assert_called_once()
            payload = generate.call_args.args[0]
        self.assertEqual(set(payload), {"template_revision", "difficulty", "sequence_id", "source_revision_id",
                                        "source_hash", "public_practice", "evidence_kind"})
        for r in reserved:
            for sentinel in [r["public_content"]["prompt"], r["private_content"]["reference_proof"],
                             *[h["text"] for h in r["private_content"]["hints"]]]:
                self.assertNotIn(sentinel, json.dumps(payload, ensure_ascii=False))
        with self.store.connect() as db:
            r = get_revision(db, receipt["revision_id"])
            self.assertEqual(r["origin"]["input_hash"], Store.fingerprint(payload))
            self.assertEqual(r["origin"]["parent_revision_ids"], [source])
            self.assertEqual(r["approval_state"], "in_review")
            self.assertNotIn(receipt["revision_id"], get_manifest(db, self.family)["supplemental"])

    def test_transitive_restriction_checked_before_generation(self):
        # Create a practice source with a practice parent, then register that
        # parent's novelty group as reserved in a later release.
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            ancestor = create_revision(db, **bundle("LC", "ANCESTOR"))
            seed_decision(db, ancestor, "approved")
            source = create_revision(db, **bundle("LC", "CHILD", origin={
                "kind": "project_authored", "parent_revision_ids": [ancestor["revision_id"]],
                "evidence_kind": "synthetic"}))
            seed_decision(db, source, "approved")
            manifest = get_manifest(db, self.family)
            manifest.update(revision_no=2, sequence_revision_id="SYN-LC-sequence-r2")
            del manifest["revision_hashes"][manifest["supplemental"][0]]
            manifest["supplemental"][0] = source["revision_id"]
            manifest["revision_hashes"][source["revision_id"]] = source["content_hash"]
            release_fixture_manifest(db, manifest)
            authoring_input(db, self.family, source["revision_id"], DIFFICULTIES[self.family])
            create_revision(db, **bundle("LC", "NEW-RESERVE", intended_use="reserved_delayed",
                                         practice_role=None, novelty_group_id=ancestor["novelty_group_id"]))
            with self.assertRaises(DomainError):
                authoring_input(db, self.family, source["revision_id"], DIFFICULTIES[self.family])

    def test_blind_review_and_concurrent_decision(self):
        r_id = draft(self.store, "race", self.family, "SYN-LC-INITIAL-r1",
                     DIFFICULTIES[self.family])["revision_id"]
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            blind_id = db.execute("SELECT blind_id FROM blind_reviews WHERE revision_id=?", (r_id,)).fetchone()[0]
            self.assertEqual(set(blind_packet(db, blind_id)), {"blind_id", "prompt", "conventions"})
            with self.assertRaises(DomainError):
                private_packet(db, blind_id)
            record_first_solution(db, blind_id, "Synthetic independent response.")
            r = private_packet(db, blind_id)
            with self.assertRaises(DomainError):
                record_first_solution(db, blind_id, "Changed after opening.")
        barrier = threading.Barrier(2)

        def decide(action):
            args = dict(action=action, actor=FIXTURE_REVIEWER, request_id=action, reason="Fixture decision.",
                        expected_version=1, content_hash=r["content_hash"], decision_ref="fixture-01",
                        math_finding="Synthetic finding.", use_finding="Synthetic purpose finding.",
                        disposition="revise" if action == "rejected" else None)
            barrier.wait(timeout=5)
            with self.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    transition(db, r_id, **args)
                    return 200
                except DomainError as error:
                    return error.status
        with ThreadPoolExecutor(2) as executor:
            self.assertEqual(sorted(executor.map(decide, ["approved", "rejected"])), [200, 409])
        with self.store.connect() as db:
            self.assertEqual(get_revision(db, r_id)["approval_version"], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM content_events WHERE revision_id=?",
                                        (r_id,)).fetchone()[0], 2)

    def test_release_requires_reviewed_use_and_synthetic_hashes(self):
        with self.store.connect() as db:
            m = get_manifest(db, self.family)
            for tamper in [{"evidence_kind": "curriculum"}, {"initial": "SYN-LC-INITIAL-r2"},
                           {"delayed": m["immediate"]}, {"supplemental": [m["initial"]]}]:
                with self.assertRaises(DomainError):
                    release_fixture_manifest(db, m | tamper)

    def test_new_episode_consumes_the_newly_reviewed_bound_revision(self):
        rid = draft(self.store, "append-reviewed", self.family, "SYN-LC-INITIAL-r1",
                    DIFFICULTIES[self.family])["revision_id"]
        base_id = "SYN-LC-rc2-r1"
        with self.store.connect() as db:
            r = get_revision(db, rid)
        for invalid in ("SYN-LC-REJECTED-r1", "SYN-CD-EXTRA-A-r1", "SYN-LC-IMMEDIATE-r1", rid):
            with self.store.connect() as db:
                invalid_hash = get_revision(db, invalid)["content_hash"]
            with self.assertRaises(DomainError):
                bind_extra(self.store, self.family, base_id, invalid, invalid_hash)
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            blind_id = db.execute("SELECT blind_id FROM blind_reviews WHERE revision_id=?", (rid,)).fetchone()[0]
            record_first_solution(db, blind_id, "Synthetic reviewer first response.")
            private_packet(db, blind_id)
            transition(db, rid, action="approved", expected_version=1, content_hash=r["content_hash"],
                       actor=FIXTURE_REVIEWER, request_id="approve-01", reason="Fixture decision.",
                       decision_ref="fixture-review", math_finding="Synthetic finding.",
                       use_finding="Synthetic purpose review.")
        with self.assertRaises(DomainError):
            bind_extra(self.store, self.family, base_id, rid, "0" * 64)
        binding = bind_extra(self.store, self.family, base_id, rid, r["content_hash"])
        with self.assertRaises(DomainError):
            bind_extra(self.store, self.family, base_id, rid, r["content_hash"])
        with self.store.connect() as db:
            self.assertNotIn(rid, get_manifest(db, self.family, base_id)["supplemental"])
        controller = Controller(self.store, Team(), Clock())
        flow = FlowService(controller)
        receipts = ReceiptService(controller, flow)
        state = flow.start(self.family)
        self.assertEqual(state["sequence_revision_id"], binding["sequence_revision_id"])
        for expected in ("SYN-LC-EXTRA-A-r1", "SYN-LC-EXTRA-B-r1", rid):
            receipts.execute(state["id"], Submit(protocol_version=2, version=state["version"],
                             request_id=uuid4().hex, action="submit", task_id=state["active"]["task_id"],
                             revision_id=state["active"]["revision_id"], answer="Synthetic attempt."))
            receipts.run_next()
            state = flow.get(state["id"])
            state = flow.execute(state["id"], dict(protocol_version=2, version=state["version"],
                                 request_id=uuid4().hex, action="extra_practice"))
            self.assertEqual(state["active"]["revision_id"], expected)

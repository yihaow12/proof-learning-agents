"""R5. A valid leaf cannot rehabilitate an invalid release history."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from proof_learning.agents import Team
from proof_learning.controller import Controller
from proof_learning.models import DomainError
from proof_learning.v2_catalog import (LEGACY_POLICY, RELEASE_POLICY, SEQUENCES, SLOT_USES,
                                       eligible_revisions, get_manifest, read_manifest,
                                       release_fixture_manifest)
from proof_learning.v2_common import V2Error, open_pilot_store
from proof_learning.v2_fixtures import install_fixtures
from proof_learning.v2_flow import FlowService
from tests.helpers import Clock
from tests.test_v2_release import insert_unchecked


def successor(base, **changes):
    number = base["revision_no"] + 1
    return {**base, "revision_no": number, "sequence_revision_id": f"{base['sequence_id']}@{number}",
            "supersedes": base["sequence_revision_id"], **changes}


def legacy_seed(db, manifest):
    legacy = {k: v for k, v in manifest.items() if k not in RELEASE_POLICY}
    insert_unchecked(db, {**legacy, **LEGACY_POLICY})


class ReleaseHistoryTests(unittest.TestCase):
    def store(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return open_pilot_store(str(Path(directory.name) / "catalog.db"))

    def test_quarantine_blocks_assignment_and_publication_through_a_broken_link(self):
        store = self.store()
        install_fixtures(store)
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for family in SEQUENCES.values():
                first = get_manifest(db, family)
                for change in ({"revision_no": 3}, {"supersedes": "missing"},
                               {"supersedes": "SYN-CD-rc2-r1" if family == SEQUENCES["LC"] else "SYN-LC-rc2-r1"}):
                    with self.subTest(family=family, change=change):
                        db.execute("SAVEPOINT previous_writer")
                        broken = successor(first, **change)
                        insert_unchecked(db, broken)
                        # The latest row has a correct hash, number and parent.
                        leaf = successor(broken)
                        insert_unchecked(db, leaf)
                        for manifest in (broken, leaf):
                            with self.assertRaises(DomainError):
                                read_manifest(db, family, manifest["sequence_revision_id"])
                            for slot in SLOT_USES:
                                self.assertEqual(eligible_revisions(db, manifest, slot, set()), [])
                        self.assertEqual(get_manifest(db, family, first["sequence_revision_id"]), first)
                        with self.assertRaises(DomainError) as unavailable:
                            get_manifest(db, family)
                        self.assertEqual(unavailable.exception.status, 409)
                        with self.assertRaises(DomainError):
                            release_fixture_manifest(db, successor(leaf))
                        db.execute("ROLLBACK TO previous_writer")
                        db.execute("RELEASE previous_writer")
                valid = successor(first)
                release_fixture_manifest(db, valid)
                release_fixture_manifest(db, successor(valid))
                self.assertEqual(get_manifest(db, family), successor(valid))

    def test_history_rejects_a_skipped_parent_and_a_policy_downgrade(self):
        store = self.store()
        install_fixtures(store)
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for family in SEQUENCES.values():
                first = get_manifest(db, family)
                second = successor(first)
                release_fixture_manifest(db, second)
                skipped = successor(second, supersedes=first["sequence_revision_id"])
                with self.assertRaises(DomainError):
                    release_fixture_manifest(db, skipped)
                db.execute("SAVEPOINT skipped")
                insert_unchecked(db, skipped)
                with self.assertRaises(DomainError):
                    get_manifest(db, family)
                db.execute("ROLLBACK TO skipped")
                db.execute("RELEASE skipped")
                legacy_seed(db, successor(second))
                with self.assertRaises(DomainError):
                    read_manifest(db, family)

    def test_broken_legacy_history_does_not_block_a_healthy_family(self):
        for group, family in SEQUENCES.items():
            other = SEQUENCES["LC" if group == "CD" else "CD"]
            for change in ({"revision_no": 3}, {"supersedes": "missing"}, {"ready_for_assignment": False},
                           {"rubric_revision": "unknown"}, {"timing_policy_revision": "unknown"},
                           {"related_skill_map_revision": None}):
                with self.subTest(group=group, change=change):
                    store = self.store()
                    with patch("proof_learning.v2_fixtures.release_fixture_manifest", legacy_seed):
                        install_fixtures(store)
                    with store.connect() as db:
                        db.execute("BEGIN IMMEDIATE")
                        insert_unchecked(db, successor(read_manifest(db, family), **change))
                        before = db.execute("SELECT * FROM sequence_revisions ORDER BY rowid").fetchall()
                    with self.assertLogs("proof_learning.v2_fixtures", level="WARNING"):
                        install_fixtures(store)
                        install_fixtures(store)
                    flow = FlowService(Controller(store, Team(), Clock()))
                    with self.assertRaises(V2Error) as refused:
                        flow.start(family)
                    self.assertEqual(refused.exception.code, "sequence_unavailable")
                    with store.connect() as db:
                        after = db.execute("SELECT * FROM sequence_revisions ORDER BY rowid").fetchall()
                        self.assertEqual(after[:-1], before)
                        self.assertEqual(after[-1]["sequence_id"], other)
                        self.assertEqual(after[-1]["revision_no"], 2)
                        self.assertFalse(db.execute("SELECT 1 FROM sessions").fetchone())
                        self.assertFalse(db.execute("SELECT 1 FROM events").fetchone())
                    self.assertEqual(flow.start(other)["sequence_revision_id"], after[-1]["sequence_revision_id"])

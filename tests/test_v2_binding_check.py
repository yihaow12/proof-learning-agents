"""Synthetic private handoff for the offline r1/r2 consistency checker."""

import contextlib
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from proof_learning import v2_binding_check as check
from proof_learning.store import Store, encode
from proof_learning.v2_catalog import CONTRACT_VERSION, SEQUENCES, TIMING_POLICY_REVISION
from proof_learning.v2_fixtures import EXAMPLES, bundle


def sha(data):
    return hashlib.sha256(data).hexdigest()


def synthetic_handoff(directory):
    """Build synthetic LF-delimited packets and a separately pinned candidate."""
    files = {f"support-{n}.txt": b"Synthetic evidence" for n in range(5)}
    approvals, returned, items = [], [], {}
    for number, count, trailer in [(1, 10, 7), (2, 2, 5)]:
        revision = f"r{number}"
        packet = b"Heading\nSynthetic conventions\n"
        key = b"Heading\n"
        rows = []
        for group, family in SEQUENCES.items():
            for slot in EXAMPLES[group]:
                revised = group == "CD" and slot.startswith("EXTRA")
                if number == 2 and not revised:
                    continue
                item = bundle(group, slot, revision_no=number)
                item_id = f"{group}-SYN-{slot}"
                rid = f"{item_id}@{revision}"
                item.update(revision_id=rid, item_id=item_id)
                item["origin"]["practice_role"] = item.pop("practice_role")
                item["public_content"]["conventions"] = "Synthetic conventions"
                private = item["private_content"]
                private["rubric_revision"] = revision
                private["method_prescribed"] = number == 2
                private["rubric"]["measures_method_choice"] = False
                blind = f"X{len(rows):02d}"
                prompt = item["public_content"]["prompt"].encode()
                section = f"{rid} / {blind} / Synthetic key".encode()
                packet += blind.encode() + b"\n" + prompt + b"\n\n"
                key += section + b"\n\n"
                private["key_section_sha256"] = sha(section)
                d = dict(review_item_id=item_id, revision_id=rid, intended_use=item["intended_use"],
                         practice_role=item["origin"]["practice_role"], rubric_revision=revision,
                         legacy_item_id=None, key_section_sha256=sha(section),
                         statement_sha256=sha(prompt), conventions_sha256=sha(b"Synthetic conventions"))
                rows.append((d, item, revised and number == 1))
        assert len(rows) == count
        key += f"{trailer}. End\n".encode()
        files[f"blind_prompts_{revision}.txt"] = packet
        files[f"reviewer_key_{revision}.txt"] = key
        for d, item, obsolete in rows:
            d.update(packet_sha256=sha(packet), key_sha256=sha(key))
            d.update(review_binding_sha256=Store.fingerprint(d),
                     decision="revise" if obsolete else "approved", mathematics="valid",
                     method_choice="not_scored", proof_validity_assessable=True,
                     eligible_for_extra_practice=d["practice_role"] == "supplemental" and not obsolete)
            if obsolete:
                returned.append(d)
            else:
                approvals.append(d)
                items[d["revision_id"]] = dict(bundle=item, reserved_lineage=d["intended_use"] != "practice")

    files[check.PRIOR] = encode(dict(decisions=approvals[:8] + returned)).encode()
    for name, data in files.items():
        (directory / name).write_bytes(data)
    review = dict(reviewer="Window 04 synthetic double", binding_status="inactive",
                  application_release_authorized=False, application_activation_allowlist=[],
                  conditions={"all": "Synthetic use only."}, decisions=approvals,
                  returned_r1_history_only=returned,
                  extra_practice_allowlist=[d["revision_id"] for d in approvals if d["eligible_for_extra_practice"]],
                  evidence=[dict(name=k, bytes=len(v), sha256=sha(v)) for k, v in files.items()])
    delegated = encode(review).encode()
    (directory / check.REGISTER).write_bytes(delegated)
    review["signoff"] = dict(source_register_sha256=sha(delegated), disagreements=[],
                             decisions=[{k: d[k] for k in check.DECISION_FIELDS} for d in approvals[8:]])
    (directory / check.SIGNOFF).write_text(encode(review), encoding="utf-8")

    sequences = []
    for family in SEQUENCES.values():
        seq = dict(sequence_id=family, sequence_revision=f"{family}-demo",
                   related_skill_map_revision="synthetic-map-r1", revision_hashes={},
                   rubric_revisions={}, supplemental_practice_revisions=[])
        for d in approvals:
            rid = d["revision_id"]
            record = items[rid]
            if record["bundle"]["family_id"] != family:
                continue
            digest = Store.fingerprint(record["bundle"])
            record["approval"] = {k: d[k] for k in check.DECISION_FIELDS}
            record["approval"].update(reviewer=review["reviewer"], content_hash=digest,
                                      conditions_sha256=Store.fingerprint(review["conditions"]),
                                      rendered_labels_reviewed=True, novelty_reviewed=True)
            seq["revision_hashes"][rid] = digest
            seq["rubric_revisions"][rid] = d["rubric_revision"]
            if d["practice_role"] == "initial":
                seq["initial_practice_revision"] = rid
            elif d["practice_role"] == "supplemental":
                seq["supplemental_practice_revisions"].append(rid)
            else:
                seq[d["intended_use"] + "_revision"] = rid
        sequences.append(seq)
    return dict(contract_version=CONTRACT_VERSION, bank_version="synthetic-test",
                timing_policy_revision=TIMING_POLICY_REVISION, ready_for_assignment=False,
                sequences=sequences, items=items)


class BindingCheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.candidate = synthetic_handoff(self.directory)
        self.pin = sha((self.directory / check.SIGNOFF).read_bytes())

    def invoke(self, candidate=None, *, reason=None, trusted_digest=None):
        args = ["--evidence-dir", str(self.directory), "--signoff-sha256", self.pin]
        if candidate is not None:
            path = self.directory / "candidate.json"
            path.write_text(encode(candidate), encoding="utf-8")
            args += ["--manifest", str(path), "--manifest-sha256", trusted_digest or sha(path.read_bytes())]
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = check.main(args)
        self.assertNotIn("SYN-", output.getvalue())
        self.assertNotIn(str(self.directory), output.getvalue())
        result = json.loads(output.getvalue())
        self.assertEqual(result.get("reason"), reason)
        self.assertEqual(status, int(reason is not None))
        self.assertFalse(result["activation_enabled"])
        return result

    def test_consistent_inactive_candidate_and_source_only_check_are_read_only(self):
        source = self.invoke(reason="missing_candidate_manifest")
        self.assertEqual(source["source_decisions_verified"], 10)
        snapshots = {p: p.read_bytes() for p in self.directory.iterdir()}
        result = self.invoke(self.candidate)
        self.assertEqual(result["status"], "consistent_inactive_candidate")
        self.assertEqual({p: p.read_bytes() for p in self.directory.iterdir() if p.name != "candidate.json"},
                         snapshots)

    def test_private_evidence_and_manifest_require_independent_pins(self):
        self.invoke(self.candidate, trusted_digest="0" * 64, reason="untrusted_digest")
        (self.directory / "blind_prompts_r2.txt").write_text("Replaced", encoding="utf-8")
        result = self.invoke(self.candidate, reason="evidence_digest")
        self.assertEqual(result["source_decisions_verified"], 0)

    def test_assignment_authority_and_unapproved_or_misplaced_revisions_are_rejected(self):
        c = self.candidate
        c["ready_for_assignment"] = True
        self.invoke(c, reason="manifest_scope")
        c["ready_for_assignment"] = False
        seq = c["sequences"][1]
        practice = seq["supplemental_practice_revisions"][0]
        seq["supplemental_practice_revisions"][0] = seq["reserved_delayed_revision"]
        self.invoke(c, reason="slot_scope")
        c["items"][practice.replace("@r2", "@r1")] = c["items"].pop(practice)
        self.invoke(c, reason="revision_inventory")

    def test_modified_record_cannot_override_reviewed_content_or_restrictions(self):
        for expected, field, value in (
                ("display_snapshot", "public_content.prompt", "Rewritten prompt"),
                ("rubric", "private_content.rubric_revision", "r1"),
                ("rubric", "private_content.rubric.criteria", []),
                ("rubric", "private_content.rubric.measures_method_choice", True),
                ("restricted_source", "origin.parent_revision_ids", ["unknown"]),
                ("restricted_source", "origin.parent_revision_ids", None),
                ("reserved_alias", "novelty_group_id", None)):
            with self.subTest(field=field, reason=expected):
                c = deepcopy(self.candidate)
                seq = c["sequences"][1]
                rid = seq["supplemental_practice_revisions"][0]
                record = c["items"][rid]
                reserved = c["sequences"][0]["reserved_immediate_revision"]
                if value is None:
                    value = ([reserved] if field.startswith("origin.") else
                             c["items"][reserved]["bundle"]["novelty_group_id"])
                target = record["bundle"]
                *keys, name = field.split(".")
                for key in keys:
                    target = target[key]
                target[name] = value
                digest = Store.fingerprint(record["bundle"])
                record["approval"]["content_hash"] = seq["revision_hashes"][rid] = digest
                self.invoke(c, reason=expected)

    def test_display_edits_and_unattributed_approval_are_rejected(self):
        c = self.candidate
        record = next(iter(c["items"].values()))
        record["approval"]["reviewer"] = "anonymous"
        self.invoke(c, reason="binding_approval")
        record["bundle"]["public_content"]["title"] = "Altered title"
        self.invoke(c, reason="content_hash")

    def refresh_hashes(self, candidate):
        for sequence in candidate["sequences"]:
            for rid in sequence["revision_hashes"]:
                record = candidate["items"][rid]
                digest = Store.fingerprint(record["bundle"])
                record["approval"]["content_hash"] = sequence["revision_hashes"][rid] = digest

    def test_unknown_pools_and_duplicate_revisions_fail_closed(self):
        c = self.candidate
        seq, other = c["sequences"]
        self.invoke(dict(c, extra_pool=[]), reason="manifest_scope")
        seq["extra_pool"] = [other["reserved_immediate_revision"]]
        self.invoke(c, reason="sequence_fields")
        del seq["extra_pool"]
        seq["sequence_revision"] = other["sequence_revision"]
        self.invoke(c, reason="revision_inventory")

    def test_duplicate_criteria_and_unmarked_prescribed_method_are_rejected(self):
        c = self.candidate
        rid = c["sequences"][1]["supplemental_practice_revisions"][0]
        private = c["items"][rid]["bundle"]["private_content"]
        criteria = private["rubric"]["criteria"]
        criteria.append(dict(criteria[0], description="Different text"))
        self.refresh_hashes(c)
        self.invoke(c, reason="rubric")
        criteria.pop()
        private["method_prescribed"] = False
        self.refresh_hashes(c)
        self.invoke(c, reason="rubric")

    def test_lineage_cycles_duplicate_parents_and_transitive_restrictions(self):
        seq = self.candidate["sequences"][0]
        first, second = seq["supplemental_practice_revisions"]
        reserved = seq["reserved_delayed_revision"]
        for reason, parents in (
                ("lineage_cycle", {first: [first]}),
                ("lineage_cycle", {first: [second], second: [first]}),
                ("restricted_source", {first: [second, second]}),
                ("restricted_source", {first: [second], second: [reserved]})):
            with self.subTest(reason=reason):
                c = deepcopy(self.candidate)
                for rid, ids in parents.items():
                    c["items"][rid]["bundle"]["origin"]["parent_revision_ids"] = ids
                self.refresh_hashes(c)
                self.invoke(c, reason=reason)

    def test_reserved_text_is_blocked_in_public_and_private_fields_across_families(self):
        c = self.candidate
        seq, other = c["sequences"]
        reserved = c["items"][seq["reserved_delayed_revision"]]["bundle"]
        practice = c["items"][other["initial_practice_revision"]]["bundle"]
        text = "Copied " + reserved["public_content"]["prompt"].replace(" ", "  ")
        for field, key in [(practice["public_content"], "title"),
                           (practice["private_content"]["hints"][0], "text"),
                           (practice["private_content"], "reference_proof")]:
            old = field[key]
            field[key] = text
            self.refresh_hashes(c)
            self.invoke(c, reason="reserved_text")
            field[key] = old

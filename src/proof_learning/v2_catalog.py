"""Trusted catalog operations for the isolated pilot database.

Call mutations from one BEGIN IMMEDIATE transaction. Learner HTTP handlers have
no write or lookup-by-arbitrary-revision capability on this catalog.
"""

import json
from datetime import datetime, timezone
from uuid import uuid4

from .models import DomainError
from .store import Store, encode


SLOT_USES = {"initial": ("practice", "initial"), "supplemental": ("practice", "supplemental"),
             "immediate": ("reserved_immediate", None), "delayed": ("reserved_delayed", None)}
FIXTURE_REVIEWER = "synthetic-review-double"
BANK_VERSION = "preflight-fixtures-0.1"


def install_catalog(store):
    with store.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS blind_reviews (
            blind_id TEXT PRIMARY KEY, revision_id TEXT NOT NULL UNIQUE REFERENCES item_revisions,
            first_solution TEXT, packet_opened INTEGER NOT NULL DEFAULT 0)""")


def get_revision(db, revision_id):
    row = db.execute("SELECT * FROM item_revisions WHERE revision_id=?", (revision_id,)).fetchone()
    if row is None:
        raise DomainError("Content revision unavailable.", 404)
    revision = dict(row)
    for column, name in [("origin_json", "origin"), ("public_json", "public_content"),
                         ("private_json", "private_content")]:
        revision[name] = json.loads(revision.pop(column))
    revision["practice_role"] = revision["origin"]["practice_role"]
    revision["rubric_revision"] = revision["private_content"]["rubric_revision"]
    return revision


def restricted_group(db, novelty_group):
    return db.execute("SELECT 1 FROM item_revisions WHERE novelty_group_id=? AND reserved_lineage=1",
                      (novelty_group,)).fetchone() is not None


def practice_lineage_clear(db, revision_id):
    """Check later restrictions on every known ancestor, alias and novelty group."""
    pending = [revision_id]
    seen = set()
    while pending:
        rid = pending.pop()
        if rid in seen:
            continue
        seen.add(rid)
        row = db.execute("""SELECT origin_json FROM item_revisions r WHERE revision_id=?
                            AND r.intended_use='practice' AND NOT EXISTS (
                              SELECT 1 FROM item_revisions s WHERE s.reserved_lineage=1
                              AND (s.item_id=r.item_id OR s.novelty_group_id=r.novelty_group_id))""",
                         (rid,)).fetchone()
        if not row:
            return False
        pending.extend(json.loads(row["origin_json"]).get("parent_revision_ids", []))
    return True


def create_revision(db, *, revision_id, item_id, revision_no, family_id, novelty_group_id,
                    intended_use, practice_role, origin, public_content, private_content):
    if (intended_use, practice_role) not in SLOT_USES.values():
        raise DomainError("Unknown content purpose.")
    parents = origin.get("parent_revision_ids", [])
    if intended_use == "practice":
        if any(not practice_lineage_clear(db, parent) for parent in parents):
            raise DomainError("Practice cannot inherit restricted sources.", 409)
        same_item = db.execute("SELECT 1 FROM item_revisions WHERE item_id=? AND reserved_lineage=1",
                               (item_id,)).fetchone()
        if same_item or restricted_group(db, novelty_group_id):
            raise DomainError("Practice cannot inherit a restricted item or novelty group.", 409)
    if set(public_content) != {"title", "prompt", "conventions", "source"}:
        raise DomainError("Incomplete public display snapshot.")
    origin = {**origin, "practice_role": practice_role}
    fields = dict(revision_id=revision_id, item_id=item_id, revision_no=revision_no,
                  family_id=family_id, novelty_group_id=novelty_group_id,
                  intended_use=intended_use, origin=origin, public_content=public_content,
                  private_content=private_content)
    content_hash = Store.fingerprint(fields)
    db.execute("""INSERT INTO item_revisions
        (revision_id,item_id,revision_no,family_id,novelty_group_id,intended_use,reserved_lineage,
         origin_json,public_json,private_json,content_hash,approval_state,approval_version,created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,'draft',0,?)""",
        (revision_id, item_id, revision_no, family_id, novelty_group_id, intended_use,
         int(intended_use != "practice"), encode(origin), encode(public_content), encode(private_content),
         content_hash, datetime.now(timezone.utc).isoformat()))
    return get_revision(db, revision_id)


def transition(db, revision_id, *, action, expected_version, content_hash, actor, request_id,
               reason, decision_ref=None, math_finding=None, use_finding=None, disposition=None):
    """Record an attributable, idempotent decision on immutable bytes and use."""
    args = dict(action=action, expected_version=expected_version, content_hash=content_hash,
                revision_id=revision_id, actor=actor, reason=reason, decision_ref=decision_ref,
                math_finding=math_finding, use_finding=use_finding, disposition=disposition)
    fingerprint = Store.fingerprint(args)
    old = db.execute("SELECT fingerprint,payload_json FROM content_events WHERE request_id=?",
                     (request_id,)).fetchone()
    if old:
        if old["fingerprint"] != fingerprint:
            raise DomainError("Content request ID conflict.", 409)
        return json.loads(old["payload_json"])
    r = get_revision(db, revision_id)
    allowed_from = {"in_review": {"draft"}, "approved": {"in_review"}, "rejected": {"in_review"},
                    "withdrawn": {"draft", "in_review", "approved"}}
    if (r["approval_state"] not in allowed_from.get(action, set())
            or r["content_hash"] != content_hash or r["approval_version"] != expected_version):
        raise DomainError("Content revision, decision state or version conflict.", 409)
    if not actor.strip() or not reason.strip():
        raise DomainError("A decision requires an actor and reason.")
    if action in {"approved", "rejected"}:
        if not all([decision_ref, math_finding, use_finding]):
            raise DomainError("The review requires attributable mathematical and intended-use findings.")
        packet = db.execute("SELECT packet_opened FROM blind_reviews WHERE revision_id=?",
                            (revision_id,)).fetchone()
        if not packet or not packet["packet_opened"]:
            raise DomainError("Complete the blind and private stages before deciding.", 409)
        if r["origin"].get("evidence_kind") != "synthetic" or actor != FIXTURE_REVIEWER:
            raise DomainError("This development bank records synthetic review decisions only.", 409)
    if action == "rejected" and disposition not in {"revise", "discard"}:
        raise DomainError("A rejection requires a disposition.")
    version = expected_version + 1
    updated = db.execute("""UPDATE item_revisions SET approval_state=?, approval_version=?
                          WHERE revision_id=? AND content_hash=? AND approval_version=?""",
                         (action, version, revision_id, content_hash, expected_version)).rowcount
    if updated != 1:
        raise DomainError("The revision was updated by another maintainer.", 409)
    result = {**args, "approval_version": version, "intended_use": r["intended_use"],
              "practice_role": r["practice_role"], "rubric_revision": r["rubric_revision"]}
    if action == "in_review":
        blind_id = uuid4().hex
        db.execute("INSERT INTO blind_reviews(blind_id,revision_id) VALUES (?,?)", (blind_id, revision_id))
        result["blind_id"] = blind_id
    db.execute("INSERT INTO content_events VALUES (?,?,?,?,?,?,?,?,?,?)",
               (uuid4().hex, request_id, fingerprint, revision_id, version, actor, action,
                content_hash, datetime.now(timezone.utc).isoformat(), encode(result)))
    return result


def _review_row(db, blind_id):
    row = db.execute("""SELECT b.* FROM blind_reviews b JOIN item_revisions r USING(revision_id)
                        WHERE blind_id=? AND approval_state='in_review'""", (blind_id,)).fetchone()
    if row is None:
        raise DomainError("Review packet unavailable.", 404)
    return row


def blind_packet(db, blind_id):
    rev = get_revision(db, _review_row(db, blind_id)["revision_id"])
    public = rev["public_content"]
    return {"blind_id": blind_id, "prompt": public["prompt"], "conventions": public["conventions"]}


def record_first_solution(db, blind_id, solution):
    row = _review_row(db, blind_id)
    if not solution.strip():
        raise DomainError("An independent solution or counterexample is required.")
    if row["first_solution"] and row["first_solution"] != solution:
        raise DomainError("The first solution is already recorded.", 409)
    db.execute("UPDATE blind_reviews SET first_solution=? WHERE blind_id=?", (solution, blind_id))


def private_packet(db, blind_id):
    row = _review_row(db, blind_id)
    if not row["first_solution"]:
        raise DomainError("Record the first solution before opening the private packet.", 409)
    db.execute("UPDATE blind_reviews SET packet_opened=1 WHERE blind_id=?", (blind_id,))
    return get_revision(db, row["revision_id"])


def get_manifest(db, sequence_id, sequence_revision_id=None):
    row = db.execute("""SELECT manifest_json FROM sequence_revisions WHERE sequence_id=?
                        AND state='released' AND (? IS NULL OR sequence_revision_id=?)
                        ORDER BY revision_no DESC LIMIT 1""",
                     (sequence_id, sequence_revision_id, sequence_revision_id)).fetchone()
    if row is None:
        raise DomainError("No released sequence is available.", 409)
    return json.loads(row["manifest_json"])


def eligible_revisions(db, manifest, slot, seen_novelty_groups):
    """Called under the assignment lock with a trusted, stored manifest."""
    expected = SLOT_USES[slot]
    ids = manifest[slot] if slot == "supplemental" else [manifest[slot]]
    result = []
    for revision_id in ids:
        r = get_revision(db, revision_id)
        if (r["approval_state"] == "approved" and r["family_id"] == manifest["family_id"]
                and r["content_hash"] == manifest["revision_hashes"].get(revision_id)
                and r["origin"].get("evidence_kind") == manifest["evidence_kind"]
                and (r["intended_use"], r["practice_role"]) == expected
                and r["novelty_group_id"] not in seen_novelty_groups
                and (expected[0] != "practice" or practice_lineage_clear(db, revision_id))):
            result.append(r)
    return result


def release_fixture_manifest(db, manifest):
    """Only a complete synthetic binding can be installed during development."""
    if manifest["evidence_kind"] != "synthetic" or manifest["bank_version"] != BANK_VERSION:
        raise DomainError("Production sequence bindings are inactive.", 409)
    used = set()
    extras = manifest["supplemental"]
    if len(extras) < 2 or len(set(extras)) != len(extras):
        raise DomainError("At least two distinct supplemental revisions are required.")
    for slot in SLOT_USES:
        revisions = eligible_revisions(db, manifest, slot, set())
        expected_count = len(manifest[slot]) if slot == "supplemental" else 1
        if len(revisions) != expected_count:
            raise DomainError("Sequence revision, purpose or approval mismatch.", 409)
        for r in revisions:
            if slot in {"immediate", "delayed"} and r["novelty_group_id"] in used:
                raise DomainError("Assessment novelty conflicts with an earlier slot.", 409)
            used.add(r["novelty_group_id"])
    db.execute("""INSERT INTO sequence_revisions VALUES (?,?,?,?,?,'released',1)""",
               (manifest["sequence_revision_id"], manifest["sequence_id"], manifest["revision_no"],
                encode(manifest), Store.fingerprint(manifest)))

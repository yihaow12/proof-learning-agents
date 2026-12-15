"""Trusted catalog operations for the isolated pilot database.

Call mutations from one BEGIN IMMEDIATE transaction. Learner HTTP handlers have
no write or lookup-by-arbitrary-revision capability on this catalog.
"""

import json
import re
from datetime import datetime, timezone
from uuid import uuid4

from .models import DomainError
from .store import Store, encode
from .v2_protection import contains_protected_text, protected_literals


SLOT_USES = {"initial": ("practice", "initial"), "supplemental": ("practice", "supplemental"),
             "immediate": ("reserved_immediate", None), "delayed": ("reserved_delayed", None)}
FIXTURE_REVIEWER = "synthetic-review-double"
SEQUENCES = {"LC": "common-divisors-linear-combinations", "CD": "coprimality-divisibility"}
LEGACY_BANK_VERSION = "preflight-fixtures-0.1"
BANK_VERSION = "preflight-fixtures-0.2"
CONTRACT_VERSION = "0.2.0-rc2"
TIMING_POLICY_REVISION = "pilot-two-anchors-v2"
SKILL_MAP_REVISION = "synthetic-family-map-r1"
RUBRIC_REVISION = "synthetic-rubric-r1"
RELEASE_POLICY = {
    "contract_version": CONTRACT_VERSION,
    "bank_version": BANK_VERSION,
    "ready_for_assignment": True,
    "timing_policy_revision": TIMING_POLICY_REVISION,
    "immediate_anchor_event": "initial_phase_closed",
    "delayed_anchor_event": "episode_closed",
}
LEGACY_POLICY = {
    "bank_version": LEGACY_BANK_VERSION,
    "timing_policy_revision": "window-00-20261127-two-events",
}
IMMUTABLE_FIELDS = ("revision_id", "item_id", "revision_no", "family_id", "novelty_group_id",
                    "intended_use", "origin", "public_content", "private_content")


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


def _protected_text(db, *, exclude=None):
    """Keep reserved data inside the trusted catalog, including other families and older pins."""
    for row in db.execute("""SELECT item_id, novelty_group_id, public_json, private_json
                             FROM item_revisions WHERE reserved_lineage=1"""):
        if exclude and (row["item_id"] == exclude["item_id"]
                        or row["novelty_group_id"] == exclude["novelty_group_id"]):
            continue
        public, private = json.loads(row["public_json"]), json.loads(row["private_json"])
        # Pre-upgrade drafts may lack some fields. Still protect every available
        # literal, without making a different family's valid pins unreadable.
        yield from protected_literals(public, private)


def _complete_display(public, private):
    hints = private.get("hints")
    alternatives = private.get("alternatives", [])
    return (set(public) == {"title", "prompt", "conventions", "source"}
            and all(map(_text, public.values())) and _text(private.get("reference_proof"))
            and isinstance(hints, list) and len(hints) == 3
            and all(isinstance(h, dict) and _text(h.get("text")) for h in hints)
            and isinstance(alternatives, list) and all(map(_text, alternatives)))


def _synthetic_source(origin):
    parents = origin.get("parent_revision_ids")
    # Fixture roots and the local template are the only supported synthetic sources.
    # A derived exercise may instead cite the checked parent records directly.
    return (origin.get("kind") == "project_authored" and origin.get("evidence_kind") == "synthetic"
            and isinstance(parents, list) and all(map(_text, parents))
            and (origin.get("source") in (LEGACY_BANK_VERSION, BANK_VERSION)
                 or ("source" not in origin and bool(parents))))


def _display_clear(public, private, protected):
    if not _complete_display(public, private):
        return False
    rendered = [*public.values(), private["reference_proof"], *(h["text"] for h in private["hints"])]
    # Rubric criteria go to the proof grader even though they are hidden from learners.
    for criterion in private["rubric"]["criteria"]:
        rendered.extend([criterion["criterion_id"], criterion["description"]])
    return not contains_protected_text(rendered, protected)


def practice_lineage_clear(db, revision_id, *, protected=None):
    """Check later restrictions on every known ancestor, alias and novelty group."""
    if protected is None:
        protected = tuple(_protected_text(db))
    pending = [revision_id]
    seen = set()
    while pending:
        rid = pending.pop()
        if rid in seen:
            continue
        seen.add(rid)
        row = db.execute("""SELECT origin_json,public_json,private_json FROM item_revisions r WHERE revision_id=?
                            AND r.intended_use='practice' AND NOT EXISTS (
                              SELECT 1 FROM item_revisions s WHERE s.reserved_lineage=1
                              AND (s.item_id=r.item_id OR s.novelty_group_id=r.novelty_group_id))""",
                         (rid,)).fetchone()
        if not row:
            return False
        origin = json.loads(row["origin_json"])
        if not _synthetic_source(origin) or not _display_clear(
                json.loads(row["public_json"]), json.loads(row["private_json"]), protected):
            return False
        pending.extend(origin["parent_revision_ids"])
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
    if intended_use != "practice" and not _complete_display(public_content, private_content):
        raise DomainError("Incomplete reserved exercise.", 409)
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
        if not all(map(_text, (decision_ref, math_finding, use_finding))):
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


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _validate_header(manifest, policy):
    """Only the two registered sequence/family pairs share this synthetic skill map."""
    required = {"sequence_id", "family_id", "sequence_revision_id", "revision_no", "evidence_kind",
                "related_skill_map_revision", "rubric_revision", "revision_hashes", *policy, *SLOT_USES}
    if (not isinstance(manifest, dict) or not required <= manifest.keys()
            or manifest.keys() - required - {"supersedes"}
            or ("supersedes" in manifest and not _text(manifest["supersedes"]))
            or not _text(manifest["sequence_revision_id"])
            or type(manifest["revision_no"]) is not int or manifest["revision_no"] < 1
            or manifest["evidence_kind"] != "synthetic"
            or manifest["sequence_id"] not in SEQUENCES.values()
            or manifest["sequence_id"] != manifest["family_id"]
            or manifest["related_skill_map_revision"] != SKILL_MAP_REVISION
            or manifest["rubric_revision"] != RUBRIC_REVISION
            or any(manifest[k] != v or type(manifest[k]) is not type(v) for k, v in policy.items())):
        raise DomainError("Unsupported or incomplete synthetic sequence binding.", 409)
    extras = manifest["supplemental"]
    if not isinstance(extras, list) or len(extras) < 2:
        raise DomainError("At least two supplemental revisions are required.", 409)
    ids = [manifest["initial"], *extras, manifest["immediate"], manifest["delayed"]]
    hashes = manifest["revision_hashes"]
    if (not all(map(_text, ids)) or len(set(ids)) != len(ids) or not isinstance(hashes, dict)
            or set(ids) != hashes.keys()
            or any(not isinstance(h, str) or not re.fullmatch("[0-9a-f]{64}", h) for h in hashes.values())):
        raise DomainError("Every slot requires a distinct revision and an exact content hash.", 409)


def _check_successor(manifest, previous):
    """A parent may be implicit, but a declared parent must be the immediate predecessor."""
    if (manifest["revision_no"] != (previous["revision_no"] + 1 if previous else 1)
            or ("supersedes" in manifest and
                (not previous or manifest["supersedes"] != previous["sequence_revision_id"]))
            or (previous and previous["bank_version"] == BANK_VERSION
                and manifest["bank_version"] == LEGACY_BANK_VERSION)):
        raise DomainError("Sequence revision conflict.", 409)


def _stored_manifest(row):
    try:
        manifest = json.loads(row["manifest_json"])
        if (not isinstance(manifest, dict) or row["content_hash"] != Store.fingerprint(manifest)
                or any(row[k] != manifest.get(k) for k in ("sequence_id", "sequence_revision_id", "revision_no"))):
            raise DomainError("Stored sequence identity or hash mismatch.", 409)
    except (ValueError, TypeError, RecursionError):
        raise DomainError("Invalid stored sequence.", 409) from None
    policy = LEGACY_POLICY if manifest.get("bank_version") == LEGACY_BANK_VERSION else RELEASE_POLICY
    _validate_header(manifest, policy)
    return manifest


def read_manifest(db, sequence_id, sequence_revision_id=None):
    """Check the complete prefix through the requested pin, or the latest row for new work."""
    previous = None
    selected = None
    rows = db.execute("SELECT * FROM sequence_revisions WHERE sequence_id=? ORDER BY revision_no",
                      (sequence_id,))
    for row in rows:
        manifest = _stored_manifest(row)
        _check_successor(manifest, previous)
        if row["state"] == "draft":
            raise DomainError("Unreleased sequence revision in release history.", 409)
        previous = manifest
        if sequence_revision_id is None or sequence_revision_id == row["sequence_revision_id"]:
            selected = manifest if row["state"] == "released" else None
            if sequence_revision_id is not None:
                break
    if selected is None:
        raise DomainError("No released sequence is available.", 409)
    return selected


def get_manifest(db, sequence_id, sequence_revision_id=None):
    manifest = read_manifest(db, sequence_id, sequence_revision_id)
    if manifest["bank_version"] != BANK_VERSION:
        raise DomainError("Historical sequences are read-only.", 409)
    return manifest


def has_approval_decision(db, revision):
    """Match the immutable purpose-specific approval, including after a later withdrawal."""
    event = db.execute("""SELECT e.* FROM content_events e JOIN blind_reviews b USING(revision_id)
                          WHERE e.revision_id=? AND action='approved'
                          AND b.packet_opened=1 AND length(trim(b.first_solution))>0
                          ORDER BY approval_version DESC LIMIT 1""", (revision["revision_id"],)).fetchone()
    if not event or event["actor"] != FIXTURE_REVIEWER or event["content_hash"] != revision["content_hash"]:
        return False
    payload = json.loads(event["payload_json"])
    version = event["approval_version"]
    decision = {k: v for k, v in payload.items()
                if k not in {"approval_version", "intended_use", "practice_role", "rubric_revision"}}
    if (event["fingerprint"] != Store.fingerprint(decision) or payload.get("expected_version") != version - 1
            or any(payload.get(k) != event[k] for k in
                   ("actor", "approval_version", "action", "content_hash", "revision_id"))
            or any(k not in payload or payload[k] != revision[k] for k in
                   ("intended_use", "practice_role", "rubric_revision"))
            or not all(_text(payload.get(k)) for k in ("decision_ref", "math_finding", "use_finding"))):
        return False
    latest = db.execute("""SELECT action,approval_version FROM content_events WHERE revision_id=?
                           ORDER BY approval_version DESC LIMIT 1""", (revision["revision_id"],)).fetchone()
    return (latest["action"] == revision["approval_state"]
            and latest["approval_version"] == revision["approval_version"]
            and version + int(latest["action"] == "withdrawn") == latest["approval_version"])


def _check_pin(db, manifest, slot, revision_id, *, publishing):
    revision = get_revision(db, revision_id)
    expected = SLOT_USES[slot]
    immutable = {k: revision[k] for k in IMMUTABLE_FIELDS}
    if (revision["family_id"] != manifest["family_id"]
            or not _synthetic_source(revision["origin"])
            or revision["rubric_revision"] != manifest["rubric_revision"]
            or revision["content_hash"] != manifest["revision_hashes"][revision_id]
            or revision["content_hash"] != Store.fingerprint(immutable)
            or (revision["intended_use"], revision["practice_role"]) != expected
            or revision["reserved_lineage"] != int(expected[0] != "practice")
            or not _text(revision["item_id"])
            or not _text(revision["novelty_group_id"])
            or not has_approval_decision(db, revision)
            or (publishing and revision["approval_state"] != "approved")):
        raise DomainError("Sequence revision, purpose or approval mismatch.", 409)
    return revision


def _validated_slots(db, manifest, *, publishing):
    """Check all pins. A later withdrawal excludes only its own slot from an existing release."""
    slots = {slot: [] for slot in SLOT_USES}
    used_items, used_groups = set(), set()
    protected = tuple(_protected_text(db))
    for slot in SLOT_USES:
        ids = manifest[slot] if slot == "supplemental" else [manifest[slot]]
        for revision_id in ids:
            revision = _check_pin(db, manifest, slot, revision_id, publishing=publishing)
            item, group = revision["item_id"], revision["novelty_group_id"]
            if item in used_items or (slot in {"immediate", "delayed"} and group in used_groups):
                raise DomainError("Item identity or assessment novelty conflicts with an earlier slot.", 409)
            used_items.add(item)
            used_groups.add(group)
            if slot in {"immediate", "delayed"} and not _display_clear(
                    revision["public_content"], revision["private_content"],
                    _protected_text(db, exclude=revision)):
                raise DomainError("Assessment contains restricted material from another task.", 409)
            if revision["intended_use"] == "practice" and not practice_lineage_clear(
                    db, revision_id, protected=protected):
                if publishing:
                    raise DomainError("Practice cannot inherit restricted sources.", 409)
                continue
            if revision["approval_state"] == "approved":
                slots[slot].append(revision)
    return slots


def eligible_revisions(db, manifest, slot, seen_novelty_groups, *, seen_item_ids=frozenset()):
    """Re-read the exact released row and recheck approval under the assignment lock."""
    try:
        current = get_manifest(db, manifest["sequence_id"], manifest["sequence_revision_id"])
        if Store.fingerprint(current) != Store.fingerprint(manifest):
            return []
        revisions = _validated_slots(db, current, publishing=False)[slot]
    except (DomainError, KeyError, TypeError, ValueError, AttributeError):
        return []
    return [r for r in revisions if r["item_id"] not in seen_item_ids
            and r["novelty_group_id"] not in seen_novelty_groups]


def release_fixture_manifest(db, manifest):
    """Validate before insertion. A refusal never changes the active released revision."""
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    _validate_header(manifest, RELEASE_POLICY)
    sequence_id = manifest["sequence_id"]
    exists = db.execute("SELECT 1 FROM sequence_revisions WHERE sequence_id=? LIMIT 1", (sequence_id,)).fetchone()
    _check_successor(manifest, read_manifest(db, sequence_id) if exists else None)
    if db.execute("SELECT 1 FROM sequence_revisions WHERE sequence_revision_id=?",
                  (manifest["sequence_revision_id"],)).fetchone():
        raise DomainError("Sequence revision conflict.", 409)
    try:
        _validated_slots(db, manifest, publishing=True)
    except (DomainError, KeyError, TypeError, ValueError, AttributeError):
        raise DomainError("Invalid synthetic sequence content or approval.", 409) from None
    db.execute("""INSERT INTO sequence_revisions VALUES (?,?,?,?,?,'released',1)""",
               (manifest["sequence_revision_id"], manifest["sequence_id"], manifest["revision_no"],
                encode(manifest), Store.fingerprint(manifest)))


def upgrade_fixture_manifest(db, group):
    """Append an rc2 successor only to a valid preflight release. Never rewrite old pins."""
    previous = read_manifest(db, SEQUENCES[group])
    if previous.get("bank_version") != LEGACY_BANK_VERSION:
        return
    # A withdrawn or newly restricted pin cannot be copied into a new release.
    # Leave this historical binding read-only without blocking the other family.
    try:
        active = _validated_slots(db, previous, publishing=False)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise DomainError("Invalid historical sequence content or approval.", 409) from None
    if sum(map(len, active.values())) != len(previous["revision_hashes"]):
        return
    number = previous["revision_no"] + 1
    release_fixture_manifest(db, {
        **previous, **RELEASE_POLICY, "revision_no": number,
        "sequence_revision_id": f"SYN-{group}-rc2-r{number}",
        "supersedes": previous["sequence_revision_id"],
    })

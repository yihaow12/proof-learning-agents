"""Offline consistency check for the restricted r1/r2 pilot handoff.

Keep both inputs outside the checkout. Obtain the raw file SHA-256 pins from
the independent reviewer over a trusted channel. A digest computed from a
candidate by its author cannot establish review. No output grants release.

The evidence directory contains the original formal signoff, both registers
and all named supporting files. The optional private JSON manifest contains
contract_version, ready_for_assignment (false), bank_version, timing_policy_revision,
sequences and items. Each sequence uses the rc2 slot names with revision_hashes
and rubric_revisions keyed by revision ID to support mixed rubric versions.
Each items entry is keyed by revision ID and contains the immutable catalog
bundle, reserved_lineage, and an approval linking the exact rendered bundle to
the reviewed decision and conditions. See the synthetic test for the format.

The checker verifies recorded findings and bytes. Mathematical suitability,
the truth of declared ancestry and actual learner exposure need separate review.
Only the project fixture and legacy sources linked to reviewed identities are
supported. The current register has no per-revision authoring-run attestations.
AI and other unsupported sources stay blocked for independent provenance review.
"""

import argparse
from graphlib import CycleError, TopologicalSorter
import hashlib
import json
from pathlib import Path
import re

from .v2_protection import contains_protected_text, protected_literals


SIGNOFF = "PLA-04_r2_Formal_Signoff.json"
REGISTER = "PLA-04_r2_Approval_Register.json"
PRIOR = "PLA-04_r1_Approval_Register.json"
FAMILIES = ("common-divisors-linear-combinations", "coprimality-divisibility")
SLOTS = {"initial_practice_revision": ("practice", "initial"),
         "supplemental_practice_revisions": ("practice", "supplemental"),
         "reserved_immediate_revision": ("reserved_immediate", None),
         "reserved_delayed_revision": ("reserved_delayed", None)}
DECISION_FIELDS = ("revision_id", "intended_use", "practice_role", "rubric_revision",
                   "review_binding_sha256", "decision", "method_choice")
ORIGIN_KINDS = {"project_authored", "adapted", "external_source", "ai_draft", "legacy_unknown"}


class Blocked(Exception):
    """Only static, non-sensitive reason codes may cross the output boundary."""


def require(valid, reason):
    if not valid:
        raise Blocked(reason)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(value):
    # Match Store.fingerprint without loading the application or a database.
    return sha(json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                          separators=(",", ":")).encode())


def decode(raw):
    def unique(pairs):
        result = dict(pairs)
        require(len(pairs) == len(result), "duplicate_field")
        return result

    def reject(_):
        raise Blocked("invalid_number")

    return json.loads(raw.decode(), object_pairs_hook=unique, parse_constant=reject)


def pinned(path, digest):
    raw = path.read_bytes()
    require(sha(raw) == digest, "untrusted_digest")
    return decode(raw)


def source_hashes(files, revision):
    """Recompute section boundaries using the register's LF-only hash rule."""
    packet = files[f"blind_prompts_{revision}.txt"]
    key = files[f"reviewer_key_{revision}.txt"]
    parts = re.split(rb"(?m)^([A-Z]\d\d)\n", packet)
    conventions = parts[0].split(b"\n", 1)[1].rstrip(b"\n")
    prompts = dict(zip(parts[1::2], parts[2::2]))
    headers = list(re.finditer(rb"(?m)^([\w-]+@r\d+) / ([A-Z]\d\d) / .+$", key))
    end = re.search(rb"(?m)^7\. [A-Z]" if revision == "r1" else rb"(?m)^5\. [A-Z]", key)
    require(end and conventions and len(headers) == len(prompts) == len(parts) // 2
            and {h[2] for h in headers} == set(prompts), "packet_structure")
    stops = [h.start() for h in headers[1:]] + [end.start()]
    result = {}
    for heading, stop in zip(headers, stops):
        rid = heading[1].decode()
        section = key[heading.start():stop].rstrip(b"\n")
        statement = prompts[heading[2]].rstrip(b"\n")
        require(rid.endswith("@" + revision) and rid not in result and section and statement,
                "packet_structure")
        result[rid] = dict(packet_sha256=sha(packet), key_sha256=sha(key),
                           conventions_sha256=sha(conventions), statement_sha256=sha(statement),
                           key_section_sha256=sha(section))
    return result


def check_evidence(directory, digest):
    review = pinned(directory / SIGNOFF, digest)
    require(review["reviewer"].startswith("Window 04")
            and review["binding_status"] == "inactive"
            and review["application_release_authorized"] is False
            and review["application_activation_allowlist"] == [], "signoff_scope")
    formal = review["signoff"]
    delegated = pinned(directory / REGISTER, formal["source_register_sha256"])
    require(formal["disagreements"] == [] and all(
        review[k] == delegated[k] for k in ("decisions", "returned_r1_history_only",
                                            "extra_practice_allowlist", "conditions", "evidence")),
        "delegated_register")
    files = {}
    for source in review["evidence"]:
        name = source["name"]
        require(Path(name).name == name and name not in files, "invalid_evidence_name")
        raw = (directory / name).read_bytes()
        require(len(raw) == source["bytes"] and sha(raw) == source["sha256"], "evidence_digest")
        files[name] = raw
    require(len(files) == 10, "incomplete_evidence")
    sources = source_hashes(files, "r1") | source_hashes(files, "r2")
    approved = review["decisions"]
    history = review["returned_r1_history_only"]
    require(len(approved) == 10 and len(history) == 2 and len(sources) == 12, "decision_count")
    for d in approved + history:
        rid = d["revision_id"]
        item, revision = rid.rsplit("@", 1)
        binding = {k: d[k] for k in ("review_item_id", "revision_id", "intended_use",
                                     "practice_role", "rubric_revision", "legacy_item_id")}
        hashes = sources.pop(rid)
        require(d["review_item_id"] == item and d["rubric_revision"] == revision
                and all(d[k] == v for k, v in hashes.items())
                and d["review_binding_sha256"] == fingerprint(binding | hashes), "review_hash")
    prior = decode(files[PRIOR])["decisions"]
    carried = [d for d in approved if d["rubric_revision"] == "r1"]
    revised = [d for d in approved if d["rubric_revision"] == "r2"]
    require(len(prior) == 10 and all(d in prior for d in carried + history)
            and all(d["decision"] == "revise" for d in history)
            and {d["review_item_id"] for d in revised} == {d["review_item_id"] for d in history}
            and formal["decisions"] == [{k: d[k] for k in DECISION_FIELDS} for d in revised],
            "revision_history")
    require(all(d["decision"] == "approved" and d["mathematics"] == "valid"
                and d["proof_validity_assessable"] is True
                and d["method_choice"] in {"not_scored", "limited_task_local", "conditional_task_local"}
                and (d["intended_use"], d["practice_role"]) in SLOTS.values()
                and d["eligible_for_extra_practice"] is (d["practice_role"] == "supplemental")
                for d in approved), "approval_scope")
    extras = sorted(d["revision_id"] for d in approved if d["eligible_for_extra_practice"])
    require(len(extras) == 4 and extras == sorted(review["extra_practice_allowlist"])
            and all(d["eligible_for_extra_practice"] and d["method_choice"] == "not_scored"
                    for d in revised), "practice_allowlist")
    return review


def check_origin(origin, decision, review):
    """Use reviewed identities and explicit source locators, never arbitrary text."""
    kind = origin["kind"]
    require(kind in ORIGIN_KINDS, "invalid_origin")
    # A candidate's own run ID or hashes cannot corroborate the input, output,
    # template or permitted sources. This register pins no such run per revision.
    require(kind != "ai_draft", "unverified_authoring_run")
    require(kind == "project_authored" and origin["evidence_kind"] == "synthetic",
            "unsupported_provenance")
    require(set(origin) == {"kind", "source", "parent_revision_ids", "practice_role", "evidence_kind"}
            and isinstance(origin["parent_revision_ids"], list)
            and nonempty(origin["source"]), "restriction")
    if decision["legacy_item_id"] is None:
        # The rc2 synthetic fixture still uses the original source bank locator.
        require(review["reviewer"] == "Window 04 synthetic double"
                and origin["source"] == "preflight-fixtures-0.1", "unverified_source")
    else:
        baseline = review.get("baseline", "")
        require(re.fullmatch("[0-9a-f]{40}", baseline)
                and origin["source"] == f"curriculum.py@{baseline[:7]}", "unverified_source")


def check_bundle(record, decision, review, family, content_hash):
    require(set(record) == {"bundle", "reserved_lineage", "approval"}, "item_fields")
    item = record["bundle"]
    rid = decision["revision_id"]
    origin, public, private = item["origin"], item["public_content"], item["private_content"]
    require(set(item) == {"revision_id", "item_id", "revision_no", "family_id", "novelty_group_id",
                          "intended_use", "origin", "public_content", "private_content"}
            and item["revision_id"] == rid and item["family_id"] == family
            and item["item_id"] == (decision["legacy_item_id"] or decision["review_item_id"])
            and type(item["revision_no"]) is int
            and rid.endswith(f"@r{item['revision_no']}")
            and nonempty(item["novelty_group_id"])
            and item["intended_use"] == decision["intended_use"]
            and origin["practice_role"] == decision["practice_role"], "item_identity")
    require(fingerprint(item) == content_hash, "content_hash")
    expected = {k: decision[k] for k in DECISION_FIELDS}
    expected.update(reviewer=review["reviewer"], content_hash=content_hash,
                    conditions_sha256=fingerprint(review["conditions"]),
                    rendered_labels_reviewed=True, novelty_reviewed=True)
    require(fingerprint(record["approval"]) == fingerprint(expected), "binding_approval")
    require(set(public) == {"title", "prompt", "conventions", "source"}
            and all(map(nonempty, public.values()))
            and sha(public["prompt"].encode()) == decision["statement_sha256"]
            and sha(public["conventions"].encode()) == decision["conventions_sha256"],
            "display_snapshot")
    rubric = private["rubric"]
    require(set(private) == {"rubric_revision", "key_section_sha256", "reference_proof",
                             "alternatives", "method_prescribed", "rubric", "hints"}
            and private["rubric_revision"] == decision["rubric_revision"]
            and private["key_section_sha256"] == decision["key_section_sha256"]
            and nonempty(private["reference_proof"]) and isinstance(private["alternatives"], list)
            and all(map(nonempty, private["alternatives"]))
            and type(private["method_prescribed"]) is bool
            and (decision["rubric_revision"] != "r2" or private["method_prescribed"])
            and (not private["method_prescribed"] or decision["method_choice"] == "not_scored")
            and set(rubric) == {"measures_method_choice", "criteria"}
            and rubric["measures_method_choice"] is (decision["method_choice"] != "not_scored")
            and isinstance(rubric["criteria"], list) and rubric["criteria"]
            and all(set(c) == {"criterion_id", "description"} and nonempty(c["criterion_id"])
                    and nonempty(c["description"]) for c in rubric["criteria"])
            and len({c["criterion_id"].strip() for c in rubric["criteria"]}) == len(rubric["criteria"]),
            "rubric")
    hints = private["hints"]
    require(isinstance(hints, list) and len(hints) == 3
            and all(set(h) == {"text", "method_cue", "substantive_answer"}
                    and nonempty(h["text"]) and type(h["method_cue"]) is bool
                    and type(h["substantive_answer"]) is bool for h in hints)
            and hints[1]["method_cue"] and hints[2]["substantive_answer"], "exposure_annotations")
    require(record["reserved_lineage"] is (decision["intended_use"] != "practice"), "restriction")
    check_origin(origin, decision, review)
    return item


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for child in value.values() if isinstance(value, dict) else value:
            yield from strings(child)


def check_isolation(items, metadata):
    graph = {rid: item["origin"]["parent_revision_ids"] for rid, item in items.items()}
    require(all(len(parents) == len(set(parents)) and set(parents) <= items.keys()
                for parents in graph.values()), "restricted_source")
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError:
        raise Blocked("lineage_cycle") from None
    restricted = set()
    for rid in order:
        item = items[rid]
        if item["intended_use"] == "practice":
            require(restricted.isdisjoint(graph[rid]), "restricted_source")
            continue
        restricted.add(rid)
        require(all(other["novelty_group_id"] != item["novelty_group_id"]
                    and other["item_id"] != item["item_id"]
                    for key, other in items.items() if key != rid), "reserved_alias")
        private = item["private_content"]
        protected = protected_literals(item["public_content"], private, include_alternatives=False)
        others = [other for key, other in items.items() if key != rid]
        require(not contains_protected_text(strings([metadata, *others]), protected), "reserved_text")
        # Alternative-proof guidance can share boilerplate in private keys.
        # It still cannot appear in another exercise's rendered material.
        rendered = [[other["public_content"], other["private_content"]["hints"],
                     other["private_content"]["reference_proof"]] for other in others]
        require(not contains_protected_text(strings(rendered), private["alternatives"]), "reserved_text")


def check_manifest(candidate, review):
    require(set(candidate) == {"contract_version", "ready_for_assignment", "bank_version",
                               "timing_policy_revision", "sequences", "items"}
            and candidate["contract_version"] == "0.2.0-rc2"
            and candidate["ready_for_assignment"] is False and nonempty(candidate["bank_version"])
            and candidate["timing_policy_revision"] == "pilot-two-anchors-v2", "manifest_scope")
    decisions = {d["revision_id"]: d for d in review["decisions"]}
    require(set(candidate["items"]) == set(decisions)
            and len({s["sequence_revision"] for s in candidate["sequences"]}) == len(FAMILIES)
            and sorted(s["sequence_id"] for s in candidate["sequences"]) == sorted(FAMILIES),
            "revision_inventory")
    checked = {}
    for sequence in candidate["sequences"]:
        family = sequence["sequence_id"]
        hashes, rubrics = sequence["revision_hashes"], sequence["rubric_revisions"]
        require(set(sequence) == set(SLOTS) | {"sequence_id", "sequence_revision", "revision_hashes",
                                              "related_skill_map_revision", "rubric_revisions"}
                and nonempty(sequence["sequence_revision"]) and nonempty(sequence["related_skill_map_revision"])
                and len(hashes) == 5 and set(hashes) == set(rubrics), "sequence_fields")
        group = decisions[sequence["initial_practice_revision"]]["review_item_id"].split("-")[0]
        for slot, purpose in SLOTS.items():
            extra = purpose[1] == "supplemental"
            ids = sequence[slot] if extra else [sequence[slot]]
            require(isinstance(ids, list) and len(ids) == (2 if extra else 1), "slot_size")
            for rid in ids:
                d = decisions[rid]
                require(rid not in checked and (d["intended_use"], d["practice_role"]) == purpose
                        and d["review_item_id"].split("-")[0] == group
                        and rubrics[rid] == d["rubric_revision"]
                        and (not extra or rubrics[rid] == ("r1" if family == FAMILIES[0] else "r2")),
                        "slot_scope")
                checked[rid] = check_bundle(candidate["items"][rid], d, review, family, hashes[rid])
    check_isolation(checked, [candidate["bank_version"], candidate["sequences"]])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--signoff-sha256", required=True)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--manifest-sha256")
    args = parser.parse_args(argv)
    result = dict(status="blocked", source_decisions_verified=0, activation_enabled=False,
                  learner_exposure_checked=False)
    try:
        review = check_evidence(args.evidence_dir, args.signoff_sha256)
        result["source_decisions_verified"] = len(review["decisions"])
        require(args.manifest is not None, "missing_candidate_manifest")
        require(args.manifest_sha256, "missing_independent_manifest_digest")
        check_manifest(pinned(args.manifest, args.manifest_sha256), review)
        result["status"] = "consistent_inactive_candidate"
    except Blocked as error:
        result["reason"] = str(error)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
        result["reason"] = "unreadable_or_invalid_input"
    print(json.dumps(result, sort_keys=True))
    return int(result["status"] == "blocked")


if __name__ == "__main__":
    raise SystemExit(main())

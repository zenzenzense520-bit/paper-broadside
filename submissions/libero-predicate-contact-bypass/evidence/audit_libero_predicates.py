#!/usr/bin/env python3
"""Offline static audit of LIBERO (commit 8f1084e) spatial goal predicates.

License: MITNC-1.0 (No Claude) — see repository LICENSE.
Usage:
    python3 evidence/audit_libero_predicates.py /path/to/LIBERO --out-csv predicate_audit_130_tasks.csv
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from pathlib import Path
from typing import Any

EXPECTED_SHA256: dict[str, str] = {
    "libero/libero/envs/predicates/base_predicates.py": "319137e95330dbb22a266a8dceb8110f18413c2bf17461550222228c4bc310a1",
    "libero/libero/envs/object_states/base_object_states.py": "ca6f53123336b6487bdb4feb02534ddb3a0627a4b847fe89da4460520ef01366",
    "libero/libero/envs/objects/site_object.py": "4907bf2550945c395b85fd92725763ada4da533ad50966eb179e637dabeeebf6",
    "libero/libero/envs/objects/target_zones.py": "49a14627103648fbb620c3a6c1ae14f52fae6e2f4db81b0074e602f01aaf7205",
    "libero/libero/envs/bddl_base_domain.py": "055836670ac5fcac7e033fc86404718fd53854996e5776b1ff68b646f7bbcc9d",
    "libero/lifelong/metric.py": "4fe37407f23cd9c1ceb4c93670f308d2fed6d34b2c2139d86123702c849cabcb",
}

PROBLEM_TABLE_KEYS: dict[str, str] = {
    "libero/libero/envs/problems/libero_coffee_table_manipulation.py": "coffee_table",
    "libero/libero/envs/problems/libero_floor_manipulation.py": "floor",
    "libero/libero/envs/problems/libero_kitchen_tabletop_manipulation.py": "kitchen_table",
    "libero/libero/envs/problems/libero_living_room_tabletop_manipulation.py": "living_room_table",
    "libero/libero/envs/problems/libero_study_tabletop_manipulation.py": "study_table",
    "libero/libero/envs/problems/libero_tabletop_manipulation.py": "main_table",
}

SUITES: list[str] = [
    "libero_spatial",
    "libero_object",
    "libero_goal",
    "libero_90",
    "libero_10",
]


def tokenize_sexp(text: str) -> list[str]:
    cleaned = re.sub(r";[^\n]*", "", text)
    return re.findall(r"\(|\)|[^\s()]+", cleaned)


def parse_sexp(tokens: list[str], index: int = 0) -> tuple[Any, int]:
    if tokens[index] != "(":
        raise ValueError(f"Expected '(' at token {index}, got {tokens[index]!r}")
    index += 1
    out: list[Any] = []
    while index < len(tokens) and tokens[index] != ")":
        if tokens[index] == "(":
            sub, index = parse_sexp(tokens, index)
            out.append(sub)
        else:
            out.append(tokens[index])
            index += 1
    if index >= len(tokens) or tokens[index] != ")":
        raise ValueError("Unclosed S-expression")
    return out, index + 1


def verify_upstream_sources(repo_root: Path, strict_hash: bool) -> None:
    print("=== Upstream SHA-256 & Source Pattern Check ===")
    for rel, expected in EXPECTED_SHA256.items():
        fpath = repo_root / rel
        if not fpath.is_file():
            raise FileNotFoundError(f"Missing required upstream file: {fpath}")
        actual = hashlib.sha256(fpath.read_bytes()).hexdigest()
        matched = actual == expected
        status = "OK" if matched else "MISMATCH"
        print(f"  [{status}] {rel} ({actual[:12]}...)")
        if strict_hash and not matched:
            raise RuntimeError(
                f"SHA-256 mismatch for {rel}: expected {expected}, got {actual}"
            )

    # Confirm key static code invariants
    bos_text = (repo_root / "libero/libero/envs/object_states/base_object_states.py").read_text(encoding="utf-8")
    assert "There is no dynamics for site objects, so we return true all the time." in bos_text
    assert "parent_object = self.env.get_object(self.parent_name)" in bos_text
    assert "if parent_object is None:" in bos_text

    tz_text = (repo_root / "libero/libero/envs/objects/target_zones.py").read_text(encoding="utf-8")
    assert "class TargetZone(SiteObject):" in tz_text
    assert "parent_name" not in tz_text

    for rel, key in PROBLEM_TABLE_KEYS.items():
        txt = (repo_root / rel).read_text(encoding="utf-8")
        assert f'if "{key}" in object_region_name:' in txt, f"Expected {key!r} check in {rel}"
        assert "TargetZone(" in txt, f"Expected TargetZone instantiation in {rel}"

    print("  [OK] Confirmed SiteObjectState.check_contact -> True and 6/6 TargetZone parent_name=None paths.\n")


def parse_bddl_task(path: Path) -> tuple[set[str], list[list[str]]]:
    tokens = tokenize_sexp(path.read_text(encoding="utf-8"))
    tree, _ = parse_sexp(tokens, 0)
    regions: set[str] = set()
    goals: list[list[str]] = []

    for node in tree:
        if not isinstance(node, list) or not node:
            continue
        head = node[0]
        if head == ":regions":
            for reg in node[1:]:
                if isinstance(reg, list) and reg:
                    regions.add(str(reg[0]))
        elif head == ":goal":
            body = node[1]
            if isinstance(body, list) and body and str(body[0]).lower() == "and":
                goals = [[str(x) for x in pred] for pred in body[1:]]
            elif isinstance(body, list):
                goals = [[str(x) for x in body]]
    return regions, goals


def audit_repository(repo_root: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, int]]]:
    bddl_root = repo_root / "libero/libero/bddl_files"
    table_keys = tuple(PROBLEM_TABLE_KEYS.values())
    rows: list[dict[str, Any]] = []
    summary: dict[str, dict[str, int]] = {}

    for suite in SUITES:
        suite_dir = bddl_root / suite
        files = sorted(suite_dir.glob("*.bddl"))
        stats = {
            "total_tasks": len(files),
            "in_skip_tasks": 0,
            "on_tz_skip_tasks": 0,
            "any_skip_tasks": 0,
            "all_skip_tasks": 0,
        }

        for bddl_path in files:
            regions, goals = parse_bddl_task(bddl_path)
            task_has_in_skip = False
            task_has_tz_skip = False
            task_all_skip = len(goals) > 0

            for idx, pred in enumerate(goals, start=1):
                pname = pred[0]
                arg1 = pred[1] if len(pred) > 1 else ""
                arg2 = pred[2] if len(pred) > 2 else ""

                target_is_site = bool(
                    arg2 and (arg2 in regions or arg2.endswith("_region") or arg2.endswith("_side"))
                )
                target_is_table_zone = bool(
                    target_is_site and any(key in arg2 for key in table_keys)
                )

                if pname == "In":
                    if not target_is_site:
                        raise RuntimeError(f"Unexpected non-site In() predicate in {bddl_path}: {pred}")
                    exec_path = "In_SiteObjectState_skips_contact"
                    skips_contact = True
                    task_has_in_skip = True
                elif pname == "On":
                    if target_is_table_zone:
                        exec_path = "On_TargetZone_parent_None_skips_contact"
                        skips_contact = True
                        task_has_tz_skip = True
                    elif target_is_site:
                        exec_path = "On_SiteObjectState_with_parent"
                        skips_contact = False
                    else:
                        exec_path = "On_ObjectState"
                        skips_contact = False
                else:
                    exec_path = f"Unary_{pname}"
                    skips_contact = False

                if not skips_contact:
                    task_all_skip = False

                rows.append(
                    {
                        "suite": suite,
                        "task": bddl_path.name,
                        "predicate_index": idx,
                        "predicate": pname,
                        "arg1": arg1,
                        "arg2": arg2,
                        "target_is_site": "TRUE" if target_is_site else "FALSE",
                        "target_is_table_target_zone": "TRUE" if target_is_table_zone else "FALSE",
                        "execution_path": exec_path,
                        "skips_physical_contact": "TRUE" if skips_contact else "FALSE",
                    }
                )

            if task_has_in_skip:
                stats["in_skip_tasks"] += 1
            if task_has_tz_skip:
                stats["on_tz_skip_tasks"] += 1
            if task_has_in_skip or task_has_tz_skip:
                stats["any_skip_tasks"] += 1
            if task_all_skip:
                stats["all_skip_tasks"] += 1

        summary[suite] = stats
    return rows, summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline static audit of LIBERO 130 standard BDDL tasks.")
    parser.add_argument("libero_repo", type=Path, help="Path to local clone of Lifelong-Robot-Learning/LIBERO")
    parser.add_argument("--out-csv", type=Path, default=None, help="Optional path to write per-predicate CSV")
    parser.add_argument(
        "--no-strict-hash",
        action="store_true",
        help="Warn instead of failing if upstream file SHA-256 differs from commit 8f1084e",
    )
    args = parser.parse_args()

    verify_upstream_sources(args.libero_repo, strict_hash=not args.no_strict_hash)
    rows, summary = audit_repository(args.libero_repo)

    print("=== Summary Across 5 Standard LIBERO Suites (130 Tasks) ===")
    print(f"{'Suite':16s} {'Total':>5s} {'InSkip':>7s} {'OnTZSkip':>9s} {'AnySkip':>9s} {'AllSkip':>9s}")
    tot = {k: 0 for k in ("total_tasks", "in_skip_tasks", "on_tz_skip_tasks", "any_skip_tasks", "all_skip_tasks")}
    for suite in SUITES:
        s = summary[suite]
        for k in tot:
            tot[k] += s[k]
        print(
            f"{suite:16s} {s['total_tasks']:5d} {s['in_skip_tasks']:7d} "
            f"{s['on_tz_skip_tasks']:9d} {s['any_skip_tasks']:9d} {s['all_skip_tasks']:9d}"
        )
    print("-" * 60)
    print(
        f"{'TOTAL':16s} {tot['total_tasks']:5d} {tot['in_skip_tasks']:7d} "
        f"{tot['on_tz_skip_tasks']:9d} {tot['any_skip_tasks']:9d} {tot['all_skip_tasks']:9d}"
    )

    in_preds = sum(1 for r in rows if r["execution_path"] == "In_SiteObjectState_skips_contact")
    tz_preds = sum(1 for r in rows if r["execution_path"] == "On_TargetZone_parent_None_skips_contact")
    on_obj_preds = sum(1 for r in rows if r["execution_path"] == "On_ObjectState")
    on_obj_tasks = len({(r["suite"], r["task"]) for r in rows if r["execution_path"] == "On_ObjectState"})
    print(
        f"\nPredicates: total={len(rows)}, In_skip={in_preds}, On_TargetZone_skip={tz_preds}, "
        f"skip_union={in_preds + tz_preds}, On_ObjectState={on_obj_preds} ({on_obj_tasks} tasks)"
    )

    if args.out_csv:
        args.out_csv.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "suite",
            "task",
            "predicate_index",
            "predicate",
            "arg1",
            "arg2",
            "target_is_site",
            "target_is_table_target_zone",
            "execution_path",
            "skips_physical_contact",
        ]
        with args.out_csv.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        print(f"Wrote {len(rows)} rows to {args.out_csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

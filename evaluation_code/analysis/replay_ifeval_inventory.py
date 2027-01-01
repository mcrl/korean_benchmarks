#!/usr/bin/env python3
"""Offline audit of the published Ko-IFEval inventory and checked-in sample references."""
import argparse
import ast
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from openpyxl import load_workbook

PIN = "95832114f759ff524a8bdc50b15cf1a3d2f0e295"
CODE = Path("evaluation_code/src/custom_tasks/benchmark-compact/ko-ifeval")
REGISTRY = CODE / "instructions_registry.py"
DEFINITIONS = CODE / "instructions.py"
WORKBOOK = Path("samples/ko_ifeval_sample.xlsx")
TABLE8 = dict(keywords=6, length_constraints=6, detectable_format=7, language=1,
              detectable_content=2, combination=2, change_case=3, startend=2,
              punctuation=1)
TABLE1 = {"ARC easy": 2376, "ARC challenge": 1167, "GSM8K": 1319, "EQ-Bench": 171,
          "WinoGrande": 1267, "LAMBADA": 2255, "IFEval": 841, "total": 9396}
IFEVAL_SPLIT = {"translated": 541, "newly_constructed": 300}


def evaluate_key(node, prefixes):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in prefixes:
        return prefixes[node.id]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return evaluate_key(node.left, prefixes) + evaluate_key(node.right, prefixes)
    raise ValueError(f"Unsupported instruction key at line {getattr(node, 'lineno', '?')}")


def registry_dict(module):
    matches = [node for node in module.body
               if isinstance(node, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == "INSTRUCTION_DICT"
                       for t in node.targets)]
    if len(matches) != 1 or not isinstance(matches[0].value, ast.Dict):
        raise ValueError("Expected one top-level literal INSTRUCTION_DICT")
    return matches[0]


def parse_registry(registry, definitions):
    module = ast.parse(registry)
    prefixes = {}
    dispatch = registry_dict(module)
    for node in module.body[:module.body.index(dispatch)]:
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    prefixes[target.id] = node.value.value
    defined = {node.name for node in ast.parse(definitions).body if isinstance(node, ast.ClassDef)}
    ids, duplicates, missing_classes = {}, [], []
    for key, value in zip(dispatch.value.keys, dispatch.value.values, strict=True):
        instruction = evaluate_key(key, prefixes)
        if (not isinstance(value, ast.Attribute) or not isinstance(value.value, ast.Name)
                or value.value.id != "instructions"):
            raise ValueError(f"Unsupported dispatch target for {instruction}")
        if instruction in ids:
            duplicates.append(instruction)
        if value.attr not in defined:
            missing_classes.append([instruction, value.attr])
        ids[instruction] = value.attr
    family = dict(sorted(Counter(i.split(":", 1)[0] for i in ids).items()))
    diff = {k: family.get(k, 0) - TABLE8.get(k, 0) for k in sorted(family.keys() | TABLE8.keys())}
    return {"distinct_ids": len(ids), "family_counts": family, "table8_differences": diff,
            "duplicate_ids": duplicates, "missing_definitions": missing_classes,
            "id_to_class": dict(sorted(ids.items()))}


def native_sample_rows(path):
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = book["ko_ifeval"]
        rows = iter(sheet.values)
        head = next(rows)
        if not all(head.count(c) == 1 for c in ("key", "instruction_id_list", "kwargs")):
            raise ValueError("Missing or duplicated explicit sample columns")
        key, ids, kwargs = (head.index(c) for c in ("key", "instruction_id_list", "kwargs"))
        # Deliberately never persist prompts or any argument values.
        return [(r[key], r[ids], r[kwargs]) for r in rows if any(v is not None for v in r)]
    finally:
        book.close()


def audit_samples(rows, registry):
    row_stats, frequencies = [], Counter()
    unknown = []
    for key, raw_ids, raw_kwargs in rows:
        ids = ast.literal_eval(raw_ids)
        kwargs = ast.literal_eval(raw_kwargs)
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise ValueError("Expected explicit list of string IDs")
        if not isinstance(kwargs, list) or not all(isinstance(k, dict) for k in kwargs):
            raise ValueError("Expected explicit list of argument mappings")
        frequencies.update(ids)
        unknown.extend([key, i] for i in ids if i not in registry)
        row_stats.append({"key": key, "id_count": len(ids), "kwargs_count": len(kwargs),
                          "lengths_aligned": len(ids) == len(kwargs)})
    family = Counter()
    for id_, count in frequencies.items():
        family[id_.split(":", 1)[0]] += count
    return {"row_count": len(row_stats), "rows": sorted(row_stats, key=lambda r: r["key"]),
            "occurrences": sum(frequencies.values()), "unique_ids": len(frequencies),
            "id_occurrences": dict(sorted(frequencies.items())),
            "family_occurrences": dict(sorted(family.items())),
            "unknown_references": sorted(unknown)}


def documentary_reconciliation(readme):
    def cells(name):
        rows = [l.split("|") for l in readme.splitlines()
                if re.match(r"^\|\s*" + re.escape(name) + r"\s*\|", l)]
        if len(rows) != 1:
            raise ValueError(f"Expected one README row: {name}")
        return rows[0][3]
    def nums(s):
        return [int(v.replace(",", "")) for v in re.findall(r"\d[\d,]*", s)]
    arc_total, arc_easy, arc_challenge = nums(cells("SNU Ko-ARC"))
    ifeval, tr, new = nums(cells("SNU Ko-IFEval"))
    values = {"ARC easy": arc_easy, "ARC challenge": arc_challenge, "IFEval": ifeval,
              "total": nums(cells("**Total**"))[0]}
    for name in ("GSM8K", "EQ-Bench", "WinoGrande", "LAMBADA"):
        values[name] = nums(cells(f"SNU Ko-{name}"))[0]
    split = {"translated": tr, "newly_constructed": new}
    return {"table1": TABLE1, "readme": values, "table1_ifeval_split": IFEVAL_SPLIT,
            "readme_ifeval_split": split, "documentary_match": values == TABLE1
            and IFEVAL_SPLIT == split and arc_total == arc_easy + arc_challenge
            and ifeval == tr + new and sum(v for k, v in values.items() if k != "total") == values["total"]}


def pinned_bytes(repo, rel):
    data = (repo / rel).read_bytes()
    obj = subprocess.check_output(["git", "-C", str(repo), "rev-parse", f"{PIN}:{rel}"],
                                  text=True).strip()
    blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()
    if obj != blob:
        raise ValueError(f"Working-copy bytes differ from pinned Git object: {rel}")
    return data, {"git_blob": obj, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def ctrl_registry(raw, definitions, rows, primary, samples):
    controls = {}
    with tempfile.TemporaryDirectory(prefix="ko-ifeval-inventory-") as td:
        for name in ("omit_first", "reassign_first", "reverse"):
            module = ast.parse(raw)
            mapping = registry_dict(module).value
            if name == "omit_first":
                del mapping.keys[0]
                del mapping.values[0]
            elif name == "reassign_first":
                mapping.keys[0] = ast.Constant("language:existence")
            else:
                mapping.keys.reverse()
                mapping.values.reverse()
            source_copy = Path(td) / f"{name}.py"
            source_copy.write_text(ast.unparse(ast.fix_missing_locations(module)), encoding="utf-8")
            result = parse_registry(source_copy.read_text(encoding="utf-8"), definitions)
            counts_changed = any(result["table8_differences"].values())
            controls[name] = {"table8_gate_rejected": counts_changed,
                              "matches_unmodified": result == primary,
                              "differences": result["table8_differences"]}
    controls["reversed_sample_order_invariant"] = (
        audit_samples(reversed(rows), primary["id_to_class"]) == samples)
    return controls


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", required=True, type=Path, help="Pinned clean local repository")
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    repo = args.source.resolve()
    head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    if head != PIN:
        p.error(f"Expected source HEAD {PIN}, got {head}")
    evidence = {}
    blobs = {}
    for rel in (REGISTRY, DEFINITIONS, WORKBOOK, Path("README.md")):
        blobs[rel], evidence[str(rel)] = pinned_bytes(repo, rel)
    registry = blobs[REGISTRY].decode("utf-8")
    definitions = blobs[DEFINITIONS].decode("utf-8")
    rows = native_sample_rows(repo / WORKBOOK)
    primary = parse_registry(registry, definitions)
    samples = audit_samples(rows, primary["id_to_class"])
    docs = documentary_reconciliation(blobs[Path("README.md")].decode("utf-8"))
    controls = ctrl_registry(registry, definitions, rows, primary, samples)
    integrity = (primary["distinct_ids"] == sum(TABLE8.values())
                 and not any(primary["table8_differences"].values())
                 and not primary["duplicate_ids"] and not primary["missing_definitions"]
                 and not samples["unknown_references"]
                 and all(row["lengths_aligned"] for row in samples["rows"])
                 and controls["omit_first"]["table8_gate_rejected"]
                 and controls["reassign_first"]["table8_gate_rejected"]
                 and controls["reverse"]["matches_unmodified"]
                 and controls["reversed_sample_order_invariant"])
    report = {"commit": head, "paper": "https://aclanthology.org/2026.aacl-long.198/",
              "scope": "Dispatch and explicit sample references only; no verifier or model scores",
              "source_identities": evidence, "paper_table8_expected": TABLE8, "registry": primary,
              "sample": samples, "documentary_reconciliation": docs, "controls": controls,
              "scoped_replay_passed": bool(integrity)}
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Registry IDs: {primary['distinct_ids']}; sample instruction instances: "
          f"{samples['occurrences']}; scoped replay passed: {integrity}")
    return 0 if integrity else 1


if __name__ == "__main__":
    raise SystemExit(main())

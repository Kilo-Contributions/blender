#!/usr/bin/env python3
"""Evaluate a Blender source-inspection receipt against an explicit asset policy.

This is a policy layer over measured source facts. It does not open Blender,
evaluate modifiers, export GLB, render, or claim visual/artistic acceptance.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPORT_SCHEMA = "colony.blender.source-inspection.v1"
POLICY_SCHEMA = "colony.blender.asset-policy/v1"
OUTPUT_SCHEMA = "colony.blender.asset-acceptance/v1"

ALLOWED_POLICY_KEYS = {
    "schema",
    "name",
    "require_complete",
    "require_uv_for_meshes",
    "require_armature",
    "max_objects",
    "max_unique_mesh_vertices",
    "max_unique_mesh_polygons",
    "max_images",
    "max_actions",
    "max_bones_per_armature",
    "max_image_dimension",
    "max_warning_issues",
    "forbid_issue_codes",
    "allowed_object_types",
}


def _nonnegative_int(value, key):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{key} must be a non-negative integer")
    return value


def validate_policy(policy):
    if not isinstance(policy, dict) or policy.get("schema") != POLICY_SCHEMA:
        raise ValueError(f"policy schema must be {POLICY_SCHEMA}")
    unknown = sorted(set(policy) - ALLOWED_POLICY_KEYS)
    if unknown:
        raise ValueError("unknown policy keys: " + ", ".join(unknown))
    if not isinstance(policy.get("name"), str) or not policy["name"].strip():
        raise ValueError("policy name must be a non-empty string")
    for key in (
        "max_objects", "max_unique_mesh_vertices", "max_unique_mesh_polygons",
        "max_images", "max_actions", "max_bones_per_armature",
        "max_image_dimension", "max_warning_issues",
    ):
        if key in policy:
            _nonnegative_int(policy[key], key)
    for key in ("require_complete", "require_uv_for_meshes", "require_armature"):
        if key in policy and not isinstance(policy[key], bool):
            raise ValueError(f"{key} must be boolean")
    for key in ("forbid_issue_codes", "allowed_object_types"):
        if key in policy:
            values = policy[key]
            if not isinstance(values, list) or any(not isinstance(v, str) or not v for v in values):
                raise ValueError(f"{key} must be an array of non-empty strings")
            if len(values) != len(set(values)):
                raise ValueError(f"{key} contains duplicates")
    return policy


def _violation(rows, code, actual, expected, *, object_name=None, image=None):
    row = {"code": code, "actual": actual, "expected": expected}
    if object_name is not None:
        row["object"] = object_name
    if image is not None:
        row["image"] = image
    rows.append(row)


def evaluate(report, policy):
    validate_policy(policy)
    if not isinstance(report, dict) or report.get("schema") != REPORT_SCHEMA:
        raise ValueError(f"report schema must be {REPORT_SCHEMA}")

    violations = []
    warnings = []

    scalar_limits = {
        "max_objects": ("object_count", "object_budget_exceeded"),
        "max_unique_mesh_vertices": ("unique_mesh_vertices", "vertex_budget_exceeded"),
        "max_unique_mesh_polygons": ("unique_mesh_polygons", "polygon_budget_exceeded"),
        "max_images": ("image_count", "image_budget_exceeded"),
        "max_actions": ("action_count", "action_budget_exceeded"),
    }
    for policy_key, (report_key, code) in scalar_limits.items():
        if policy_key not in policy:
            continue
        actual = report.get(report_key)
        if isinstance(actual, bool) or not isinstance(actual, int):
            _violation(violations, "missing_or_invalid_measurement", actual, report_key)
        elif actual > policy[policy_key]:
            _violation(violations, code, actual, policy[policy_key])

    if policy.get("require_complete", True) and report.get("truncated") is not False:
        _violation(violations, "incomplete_inventory", report.get("truncated"), False)

    objects = report.get("objects")
    if not isinstance(objects, list):
        _violation(violations, "missing_or_invalid_measurement", type(objects).__name__, "objects array")
        objects = []

    allowed_types = set(policy.get("allowed_object_types", []))
    if allowed_types:
        for row in objects:
            object_type = row.get("type") if isinstance(row, dict) else None
            if object_type not in allowed_types:
                _violation(
                    violations, "object_type_not_allowed", object_type,
                    sorted(allowed_types),
                    object_name=row.get("name") if isinstance(row, dict) else None,
                )

    mesh_rows = [row for row in objects if isinstance(row, dict) and row.get("type") == "MESH"]
    if policy.get("require_uv_for_meshes"):
        for row in mesh_rows:
            if not row.get("uv_layers"):
                _violation(violations, "mesh_requires_uv", [], "at least one UV layer",
                           object_name=row.get("name"))

    armatures = [row for row in objects if isinstance(row, dict) and row.get("type") == "ARMATURE"]
    if policy.get("require_armature") and not armatures:
        _violation(violations, "armature_required", 0, ">=1")

    if "max_bones_per_armature" in policy:
        for row in armatures:
            actual = row.get("bone_count")
            if isinstance(actual, bool) or not isinstance(actual, int):
                _violation(violations, "missing_or_invalid_measurement", actual, "bone_count",
                           object_name=row.get("name"))
            elif actual > policy["max_bones_per_armature"]:
                _violation(violations, "bone_budget_exceeded", actual,
                           policy["max_bones_per_armature"], object_name=row.get("name"))

    images = report.get("images")
    if not isinstance(images, list):
        _violation(violations, "missing_or_invalid_measurement", type(images).__name__, "images array")
        images = []
    if "max_image_dimension" in policy:
        limit = policy["max_image_dimension"]
        for row in images:
            if not isinstance(row, dict):
                continue
            size = row.get("size")
            if not (isinstance(size, list) and len(size) >= 2 and
                    all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in size[:2])):
                _violation(violations, "missing_or_invalid_measurement", size, "image size",
                           image=row.get("name"))
                continue
            if max(size[:2]) > limit:
                _violation(violations, "image_dimension_exceeded", size[:2], limit,
                           image=row.get("name"))

    issues = report.get("issues")
    if not isinstance(issues, list):
        _violation(violations, "missing_or_invalid_measurement", type(issues).__name__, "issues array")
        issues = []
    forbidden = set(policy.get("forbid_issue_codes", []))
    warning_count = 0
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        if issue.get("severity") == "warning":
            warning_count += 1
        if issue.get("code") in forbidden:
            _violation(
                violations, "forbidden_source_issue", issue.get("code"), "not present",
                object_name=issue.get("object"), image=issue.get("image"),
            )
        else:
            warnings.append(issue)

    if "max_warning_issues" in policy and warning_count > policy["max_warning_issues"]:
        _violation(violations, "warning_issue_budget_exceeded", warning_count,
                   policy["max_warning_issues"])

    return {
        "schema": OUTPUT_SCHEMA,
        "policy": policy["name"],
        "status": "PASS" if not violations else "FAIL",
        "source_sha256": report.get("source_sha256"),
        "scene": report.get("scene"),
        "promotion_authority": False,
        "proof_scope": "source_inventory_policy_only",
        "unverified": [
            "evaluated_geometry",
            "deformation",
            "glb_export",
            "godot_import",
            "runtime_rendering",
            "collision",
            "animation_playback",
            "performance",
            "visual_quality",
            "artistic_acceptance",
        ],
        "violations": violations,
        "advisories": warnings,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        policy = json.loads(args.policy.read_text(encoding="utf-8"))
        result = evaluate(report, policy)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({
            "schema": OUTPUT_SCHEMA,
            "status": "ERROR",
            "promotion_authority": False,
            "error": str(exc),
        }, sort_keys=True))
        return 2

    encoded = json.dumps(result, sort_keys=True, allow_nan=False)
    if args.output:
        try:
            with args.output.open("x", encoding="utf-8") as handle:
                handle.write(encoded + "\n")
        except OSError as exc:
            print(json.dumps({
                "schema": OUTPUT_SCHEMA,
                "status": "ERROR",
                "promotion_authority": False,
                "error": str(exc),
            }, sort_keys=True))
            return 2
    print(encoded)
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

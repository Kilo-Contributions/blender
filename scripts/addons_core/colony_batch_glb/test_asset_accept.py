import copy
import unittest

from asset_accept import (
    POLICY_SCHEMA,
    REPORT_SCHEMA,
    evaluate,
    validate_policy,
)


def report():
    return {
        "schema": REPORT_SCHEMA,
        "source_sha256": "a" * 64,
        "scene": "Fixture",
        "object_count": 3,
        "unique_mesh_vertices": 16,
        "unique_mesh_polygons": 12,
        "image_count": 1,
        "action_count": 1,
        "truncated": False,
        "objects": [
            {"name": "Body", "type": "MESH", "uv_layers": ["UVMap"]},
            {"name": "Wheel", "type": "MESH", "uv_layers": ["UVMap"]},
            {"name": "Rig", "type": "ARMATURE", "bone_count": 24},
        ],
        "images": [
            {"name": "Atlas", "size": [2048, 1024], "availability": "present"}
        ],
        "issues": [],
    }


def policy():
    return {
        "schema": POLICY_SCHEMA,
        "name": "fixture-hero-asset",
        "require_complete": True,
        "require_uv_for_meshes": True,
        "require_armature": True,
        "max_objects": 8,
        "max_unique_mesh_vertices": 100000,
        "max_unique_mesh_polygons": 100000,
        "max_images": 8,
        "max_actions": 16,
        "max_bones_per_armature": 128,
        "max_image_dimension": 4096,
        "max_warning_issues": 0,
        "forbid_issue_codes": [
            "zero_scale",
            "armature_modifier_without_target",
            "missing_external_image",
        ],
        "allowed_object_types": ["MESH", "ARMATURE"],
    }


class AssetAcceptanceTests(unittest.TestCase):
    def test_pass_is_explicitly_not_promotion_authority(self):
        result = evaluate(report(), policy())
        self.assertEqual("PASS", result["status"])
        self.assertFalse(result["promotion_authority"])
        self.assertIn("visual_quality", result["unverified"])

    def test_each_numeric_budget_fails_closed(self):
        mapping = {
            "max_objects": "object_budget_exceeded",
            "max_unique_mesh_vertices": "vertex_budget_exceeded",
            "max_unique_mesh_polygons": "polygon_budget_exceeded",
            "max_images": "image_budget_exceeded",
            "max_actions": "action_budget_exceeded",
        }
        for key, code in mapping.items():
            p = policy()
            p[key] = 0
            result = evaluate(report(), p)
            self.assertIn(code, {row["code"] for row in result["violations"]}, key)

    def test_uv_armature_bone_image_and_type_policies(self):
        r = report()
        r["objects"][0]["uv_layers"] = []
        r["objects"][2]["bone_count"] = 200
        r["images"][0]["size"] = [8192, 1024]
        r["objects"].append({"name": "Lamp", "type": "LIGHT"})
        r["object_count"] += 1
        result = evaluate(r, policy())
        codes = {row["code"] for row in result["violations"]}
        self.assertTrue({
            "mesh_requires_uv", "bone_budget_exceeded",
            "image_dimension_exceeded", "object_type_not_allowed",
        }.issubset(codes))

    def test_required_armature_and_complete_inventory(self):
        r = report()
        r["objects"] = [row for row in r["objects"] if row["type"] != "ARMATURE"]
        r["object_count"] = len(r["objects"])
        r["truncated"] = True
        result = evaluate(r, policy())
        codes = {row["code"] for row in result["violations"]}
        self.assertIn("armature_required", codes)
        self.assertIn("incomplete_inventory", codes)

    def test_forbidden_issue_and_warning_budget(self):
        r = report()
        r["issues"] = [
            {"severity": "warning", "code": "missing_external_image", "image": "Atlas"},
            {"severity": "warning", "code": "custom_warning"},
        ]
        result = evaluate(r, policy())
        codes = {row["code"] for row in result["violations"]}
        self.assertIn("forbidden_source_issue", codes)
        self.assertIn("warning_issue_budget_exceeded", codes)

    def test_unknown_policy_key_rejected(self):
        p = policy()
        p["max_verticies_typo"] = 10
        with self.assertRaisesRegex(ValueError, "unknown policy keys"):
            validate_policy(p)

    def test_invalid_report_schema_rejected(self):
        r = report()
        r["schema"] = "other"
        with self.assertRaisesRegex(ValueError, "report schema"):
            evaluate(r, policy())

    def test_missing_measurements_fail_when_policy_needs_them(self):
        r = report()
        del r["unique_mesh_vertices"]
        result = evaluate(r, policy())
        rows = [row for row in result["violations"]
                if row["code"] == "missing_or_invalid_measurement"]
        self.assertTrue(any(row["expected"] == "unique_mesh_vertices" for row in rows))

    def test_advisory_issue_survives_when_not_forbidden(self):
        r = report()
        r["issues"] = [{"severity": "info", "code": "negative_scale", "object": "Wheel"}]
        result = evaluate(r, policy())
        self.assertEqual("PASS", result["status"])
        self.assertEqual("negative_scale", result["advisories"][0]["code"])


if __name__ == "__main__":
    unittest.main()

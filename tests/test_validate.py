import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def load_validate(root: Path):
    spec = importlib.util.spec_from_file_location("validate_under_test", REPO / "scripts" / "validate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT = root
    return module


class WorkflowConsistencyTests(unittest.TestCase):
    """validate.py has to notice when build-aospa.yml drifts from
    build-aosp.yml or from config/, because nothing else compares them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "repo"
        shutil.copytree(REPO, self.root, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.validate = load_validate(self.root)
        self.simple = self.root / ".github" / "workflows" / "build-aospa.yml"

    def change_simple(self, old: str, new: str):
        text = self.simple.read_text(encoding="utf-8")
        self.assertEqual(text.count(old), 1, f"{old!r} must appear exactly once in build-aospa.yml")
        self.simple.write_text(text.replace(old, new), encoding="utf-8")

    def assert_rejected(self, fragment: str):
        with self.assertRaises(self.validate.ValidationError) as caught:
            self.validate.validate()
        self.assertIn(fragment, str(caught.exception))

    def test_the_repository_as_shipped_is_valid(self):
        self.assertTrue(self.validate.validate())

    def test_the_aospa_menu_must_pin_aospa_shadedark(self):
        text = self.simple.read_text(encoding="utf-8")
        self.simple.write_text(text.replace("KERNEL_SOURCE: aospa-shadedark", "KERNEL_SOURCE: melt"), encoding="utf-8")
        self.assert_rejected("KERNEL_SOURCE: aospa-shadedark")

    def test_the_aospa_menu_must_pin_aospa_uname_style(self):
        text = self.simple.read_text(encoding="utf-8")
        self.simple.write_text(text.replace('USE_UNAME_STYLE: "aospa"', 'USE_UNAME_STYLE: "default"'), encoding="utf-8")
        self.assert_rejected("USE_UNAME_STYLE: aospa")

    def test_the_aospa_menu_must_wire_uname_hash(self):
        text = self.simple.read_text(encoding="utf-8")
        self.simple.write_text(text.replace("USE_UNAME_HASH: ${{ inputs.uname_hash }}", 'USE_UNAME_HASH: "true"'), encoding="utf-8")
        self.assert_rejected("USE_UNAME_HASH from inputs.uname_hash")

    def test_the_aospa_workflow_must_stay_independent_from_build_aosp(self):
        self.change_simple(
            "      - name: Validate builder configuration and tests\n",
            "      - name: Forbidden ref\n        run: echo build-aosp.yml\n      - name: Validate builder configuration and tests\n",
        )
        self.assert_rejected("must run standalone and not call build-aosp.yml")

    def test_an_input_that_is_not_used_in_jobs_is_rejected(self):
        text = self.simple.read_text(encoding="utf-8")
        self.simple.write_text(text.replace("${{ inputs.source_ref }}", '""'), encoding="utf-8")
        self.assert_rejected("never used in jobs")

    def test_referencing_an_undeclared_input_is_rejected(self):
        text = self.simple.read_text(encoding="utf-8")
        self.simple.write_text(text.replace("inputs.source_ref", "inputs.no_such_input", 1), encoding="utf-8")
        self.assert_rejected("references inputs it does not declare")

    def test_the_custom_workflow_must_stay_independent_from_build_aosp(self):
        custom = self.root / ".github" / "workflows" / "build-custom.yml"
        text = custom.read_text(encoding="utf-8")
        custom.write_text(
            text.replace("      - name: Checkout\n", "      - name: Forbidden\n        run: echo build-aosp.yml\n      - name: Checkout\n", 1),
            encoding="utf-8",
        )
        self.assert_rejected("build-custom.yml must run standalone and not call build-aosp.yml")

    def test_the_custom_workflow_must_pin_custom_source_and_wire_inputs(self):
        custom = self.root / ".github" / "workflows" / "build-custom.yml"
        text = custom.read_text(encoding="utf-8")
        custom.write_text(text.replace("KERNEL_SOURCE: custom", "KERNEL_SOURCE: lineage"), encoding="utf-8")
        self.assert_rejected("KERNEL_SOURCE: custom")

    def test_more_than_25_dispatch_inputs_are_rejected(self):
        # More than the limit no matter how many inputs build-aospa.yml declares today.
        extra = "".join(
            f"      extra_{n}:\n        type: boolean\n        default: false\n" for n in range(26)
        )
        self.change_simple("\npermissions:\n", extra + "\npermissions:\n")
        self.assert_rejected("allows at most 25")

    def test_a_manager_field_nothing_reads_is_rejected(self):
        path = self.root / "config" / "managers.json"
        managers = json.loads(path.read_text(encoding="utf-8"))
        managers["kernelsu-next"]["susfs_fallback_repo"] = "owner/repo"
        path.write_text(json.dumps(managers), encoding="utf-8")
        self.assert_rejected("unknown fields ['susfs_fallback_repo']")

    def test_managers_input_missing_from_the_aospa_workflow_is_rejected(self):
        text = self.simple.read_text(encoding="utf-8")
        self.simple.write_text(
            text.replace(
                '      managers:\n        description: "Root managers (comma-separated: kernelsu, kernelsu-next, sukisu-nova, bakasu, breksu, or all)"\n        type: string\n        default: kernelsu\n',
                "",
            ).replace("          CALL_MANAGERS: ${{ inputs.managers }}\n", ""),
            encoding="utf-8",
        )
        self.assert_rejected("build-aospa.yml must declare 'managers' input")

    def test_aospa_source_in_build_aosp_workflow_is_rejected(self):
        aosp = self.root / ".github" / "workflows" / "build-aosp.yml"
        text = aosp.read_text(encoding="utf-8")
        aosp.write_text(text.replace("          - evolutionx\n", "          - aospa-shadedark\n          - evolutionx\n", 1), encoding="utf-8")
        self.assert_rejected("build-aosp.yml choice 'kernel_source' mismatch")

    def test_invalid_source_susfs_branch_is_rejected(self):
        path = self.root / "config" / "sources.json"
        sources = json.loads(path.read_text(encoding="utf-8"))
        sources["evolutionx"]["susfs_branch"] = "bad branch"
        path.write_text(json.dumps(sources), encoding="utf-8")
        self.assert_rejected("susfs_branch")

    def test_the_manager_ref_must_be_wired(self):
        text = self.simple.read_text(encoding="utf-8")
        self.simple.write_text(text.replace("MANAGER_REF: ${{ inputs.manager_ref }}", 'MANAGER_REF: ""'), encoding="utf-8")
        self.assert_rejected("never used in jobs")

    def test_validate_workflow_runs_shellcheck_and_scripts_avoid_sc2155(self):
        validate_yml = (REPO / ".github" / "workflows" / "validate.yml").read_text(encoding="utf-8")
        self.assertIn("shellcheck -x -S warning", validate_yml)
        self.assertRegex(validate_yml, r"(?m)^  push:\n    branches:\n      - main\s*$")
        for script in sorted((REPO / "scripts").glob("*.sh")):
            for lineno, line in enumerate(script.read_text(encoding="utf-8").splitlines(), 1):
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                self.assertNotRegex(
                    stripped,
                    r"^(?:export|local|readonly)\s+[A-Za-z_][A-Za-z0-9_]*=.*\$\(",
                    f"{script.name}:{lineno} combines declaration/export with command substitution (SC2155)",
                )


class PatchConfigTests(unittest.TestCase):
    """config/patch.json feeds the susfs and nomount dropdowns, so validate.py checks it and the menus together."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "repo"
        shutil.copytree(REPO, self.root, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.validate = load_validate(self.root)
        self.path = self.root / "config" / "patch.json"
        self.config = json.loads(self.path.read_text(encoding="utf-8"))

    def save(self):
        self.path.write_text(json.dumps(self.config), encoding="utf-8")

    def assert_rejected(self, fragment: str):
        self.save()
        with self.assertRaises(self.validate.ValidationError) as caught:
            self.validate.validate()
        self.assertIn(fragment, str(caught.exception))

    def test_the_shipped_config_is_accepted(self):
        self.save()
        self.validate.validate()

    def test_a_channel_missing_from_the_menus_is_rejected(self):
        self.config["susfs"]["channels"]["testing"] = {"ref": "abc"}
        self.assert_rejected("choice 'susfs' mismatch")

    def test_a_default_that_is_not_a_channel_is_rejected(self):
        self.config["nomount"]["default"] = "missing"
        self.assert_rejected("nomount default must be one of its channels")

    def test_an_unknown_channel_field_is_rejected(self):
        self.config["susfs"]["channels"]["stable"]["commit"] = "abc"
        self.assert_rejected("unknown fields")

    def test_a_reserved_channel_name_is_rejected(self):
        self.config["nomount"]["channels"]["none"] = {"ref": "x"}
        self.assert_rejected("reserved name")

    def test_a_nomount_channel_needs_a_ref(self):
        self.config["nomount"]["channels"]["dev"] = {}
        self.assert_rejected("needs a ref")

    def test_a_ref_with_a_space_is_rejected(self):
        self.config["susfs"]["channels"]["stable"]["ref"] = "two words"
        self.assert_rejected("must be one word")

    def test_a_ksu_ref_with_a_space_is_rejected(self):
        self.config["susfs"]["channels"]["stable"]["ksu_ref"] = "two words"
        self.assert_rejected("ksu_ref")

    def test_an_empty_ksu_refs_map_is_rejected(self):
        self.config["susfs"]["channels"]["stable"]["ksu_refs"] = {}
        self.assert_rejected("ksu_refs")

    def test_ksu_ref_on_nomount_channel_is_rejected(self):
        self.config["nomount"]["channels"]["stable"]["ksu_ref"] = "abc123"
        self.assert_rejected("unknown fields")

    def test_pzqqt_workflow_susfs_choices_must_match_patch_json(self):
        pzqqt = self.root / ".github" / "workflows" / "build-pzqqt.yml"
        text = pzqqt.read_text(encoding="utf-8")
        self.assertNotIn("LLVM_URL:", text)
        self.assertNotIn("HDIFF_URL:", text)
        pzqqt.write_text(text.replace("          - stable\n", ""), encoding="utf-8")
        self.assert_rejected("build-pzqqt.yml choice 'susfs' mismatch")

    def test_runner_json_bad_hdiffpatch_sha256_is_rejected(self):
        runner_path = self.root / "config" / "runner.json"
        runner = json.loads(runner_path.read_text(encoding="utf-8"))
        runner["hdiffpatch"]["sha256"] = "not-a-valid-sha"
        runner_path.write_text(json.dumps(runner), encoding="utf-8")
        with self.assertRaises(self.validate.ValidationError) as caught:
            self.validate.validate()
        self.assertIn("hdiffpatch.sha256", str(caught.exception))

    def test_pzqqt_variant_dropdown_mismatch_is_rejected(self):
        pzqqt = self.root / ".github" / "workflows" / "build-pzqqt.yml"
        text = pzqqt.read_text(encoding="utf-8")
        pzqqt.write_text(text.replace("          - melt\n", ""), encoding="utf-8")
        with self.assertRaises(self.validate.ValidationError) as caught:
            self.validate.validate()
        self.assertIn("build-pzqqt.yml choice 'variant' mismatch", str(caught.exception))

    def test_all_build_workflows_are_standalone_without_workflow_call(self):
        for wf_name in ("build-aospa.yml", "build-aosp.yml", "build-custom.yml", "build-pzqqt.yml"):
            wf_text = (self.root / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
            self.assertNotIn("workflow_call:", wf_text, wf_name)
        aosp = self.root / ".github" / "workflows" / "build-aosp.yml"
        aosp.write_text(aosp.read_text(encoding="utf-8").replace("\npermissions:\n", "\n  workflow_call:\n\npermissions:\n"), encoding="utf-8")
        with self.assertRaises(self.validate.ValidationError) as caught:
            self.validate.validate()
        self.assertIn("must not declare workflow_call", str(caught.exception))


if __name__ == "__main__":
    unittest.main()

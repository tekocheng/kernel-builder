import contextlib
import importlib.util
import io
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("plan_under_test", Path(__file__).resolve().parents[1] / "scripts" / "plan.py")
assert SPEC and SPEC.loader
plan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plan)

CONFIG = {
    "susfs": {
        "repo": "https://example.invalid/susfs.git",
        "default": "latest",
        "channels": {
            "latest": {},
            "stable": {"ref": "abc123"},
            "other-branch": {"ref": "v9", "branch": "gki-android13-5.15"},
            "unfilled": {"ref": "CHANGE_ME"},
        },
    },
    "nomount": {
        "repo": "https://example.invalid/nomount",
        "default": "dev",
        "channels": {"dev": {"ref": "dev"}, "stable": {"ref": "v2.3.1"}, "empty": {}, "unfilled": {"ref": "CHANGE_ME"}},
    },
}
DEVICE = {"SUSFS_BRANCH": "gki-android12-5.10"}


def resolve(kind: str, choice: str) -> dict:
    with patch.object(plan, "PATCHES", CONFIG):
        return plan.resolve_patch(kind, choice, DEVICE)


def rejected(kind: str, choice: str) -> str:
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()), self_exit():
        resolve(kind, choice)
    return stderr.getvalue()


@contextlib.contextmanager
def self_exit():
    try:
        yield
    except SystemExit:
        return
    raise AssertionError("expected the choice to be rejected")


class ResolvePatchTests(unittest.TestCase):
    def test_none_and_the_old_false_turn_the_patch_off(self) -> None:
        for word in ("none", "off", "false", "", " None "):
            with self.subTest(word=word):
                self.assertFalse(resolve("susfs", word)["enabled"])
                self.assertFalse(resolve("nomount", word)["enabled"])

    def test_old_true_means_the_default_channel(self) -> None:
        self.assertEqual(resolve("susfs", "true")["ref"], "")
        self.assertEqual(resolve("nomount", "true")["ref"], "dev")

    def test_susfs_latest_uses_the_device_branch_and_the_branch_tip(self) -> None:
        result = resolve("susfs", "latest")
        self.assertEqual((result["enabled"], result["ref"], result["branch"]), (True, "", "gki-android12-5.10"))
        self.assertEqual(result["repo"], "https://example.invalid/susfs.git")

    def test_source_susfs_branch_overrides_device_branch_for_latest(self) -> None:
        with patch.object(plan, "PATCHES", CONFIG):
            result = plan.resolve_patch("susfs", "latest", DEVICE, {"susfs_branch": "gki-android15-6.6"})
        self.assertEqual((result["enabled"], result["ref"], result["branch"]), (True, "", "gki-android15-6.6"))

        stderr = io.StringIO()
        with patch.object(plan, "PATCHES", CONFIG), contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()), self_exit():
            plan.resolve_patch("susfs", "stable", DEVICE, {"susfs_branch": "gki-android15-6.6"})
        self.assertIn("gki-android15-6.6", stderr.getvalue())

    def test_a_channel_can_pin_a_ref_and_a_branch(self) -> None:
        self.assertEqual(resolve("susfs", "stable")["ref"], "abc123")
        other = resolve("susfs", "other-branch")
        self.assertEqual((other["ref"], other["branch"]), ("v9", "gki-android13-5.15"))

    def test_nomount_takes_the_ref_of_its_channel(self) -> None:
        result = resolve("nomount", "stable")
        self.assertEqual((result["enabled"], result["ref"], result["repo"]), (True, "v2.3.1", "https://example.invalid/nomount"))
        self.assertNotIn("branch", result)

    def test_a_channel_that_still_says_change_me_stops_the_build(self) -> None:
        for kind in ("susfs", "nomount"):
            with self.subTest(kind=kind):
                self.assertIn("CHANGE_ME", rejected(kind, "unfilled"))

    def test_an_unknown_choice_lists_the_channels(self) -> None:
        message = rejected("susfs", "bogus")
        self.assertIn("Unknown susfs choice 'bogus'", message)
        self.assertIn("latest, stable", message)

    def test_a_nomount_channel_without_a_ref_is_rejected(self) -> None:
        self.assertIn("needs a ref", rejected("nomount", "empty"))

    def test_the_shipped_config_resolves_its_defaults(self) -> None:
        for kind in ("susfs", "nomount"):
            with self.subTest(kind=kind):
                default = plan.PATCHES[kind]["default"]
                channel = plan.PATCHES[kind]["channels"][default]
                self.assertNotEqual(channel.get("ref"), plan.PLACEHOLDER)
                self.assertTrue(plan.resolve_patch(kind, "true", DEVICE)["enabled"])


if __name__ == "__main__":
    unittest.main()

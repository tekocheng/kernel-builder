import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github" / "workflows" / "build-bouquet.yml").read_text(encoding="utf-8")
SOURCES = json.loads((ROOT / "config" / "sources.json").read_text(encoding="utf-8"))


class BouquetWorkflowTests(unittest.TestCase):
    def test_bouquet_workflow_uses_upstream_source_and_marble_bouquet_ak3(self) -> None:
        self.assertIn("name: Build Kernel Bouquet", WORKFLOW)
        self.assertIn("runs-on: ubuntu-latest", WORKFLOW)
        self.assertIn("repository: Pzqqt/android_kernel_xiaomi_marble", WORKFLOW)
        self.assertIn('default: "bouquet_ci"', WORKFLOW)
        self.assertIn("bash ./build_bouquet.sh", WORKFLOW)
        self.assertIn("repository: Pzqqt/AnyKernel3", WORKFLOW)
        self.assertIn('default: "Marble-Bouquet"', WORKFLOW)
        self.assertIn("python3 ./make_package.py", WORKFLOW)
        self.assertIn("bash scripts/notify_telegram.sh", WORKFLOW)

    def test_bouquet_lives_outside_sources_json(self) -> None:
        self.assertNotIn("bouquet", SOURCES)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TelegramSharedLibTests(unittest.TestCase):
    def test_helpers_trim_escape_flags_target_and_topic_map(self) -> None:
        lib = ROOT / "scripts/lib/telegram.sh"
        with tempfile.TemporaryDirectory() as tmp:
            resp = Path(tmp) / "resp.json"
            resp.write_text('{"ok":true,"result":{"message_id":9876}}', encoding="utf-8")
            script = f"""
set -euo pipefail
source "{lib}"
printf 'trim=[%s]\\n' "$(tg_trim_ws '  hello world  ')"
printf 'esc=[%s]\\n' "$(tg_html_escape 'a & <b>')"
printf 'true=[%s]\\n' "$(tg_is_true_flag ' YES ' && echo 1 || echo 0)"
printf 'false=[%s]\\n' "$(tg_is_false_flag ' 0 ' && echo 1 || echo 0)"
tg_parse_target "-100123:45" "99"
printf 't1=[%s:%s]\\n' "$TG_TARGET_CHAT" "$TG_TARGET_TOPIC"
tg_parse_target "@chan" "99"
printf 't2=[%s:%s]\\n' "$TG_TARGET_CHAT" "$TG_TARGET_TOPIC"
tg_parse_target "@chan" "notnum"
printf 't3=[%s:%s]\\n' "$TG_TARGET_CHAT" "$TG_TARGET_TOPIC"
printf 'm1=[%s]\\n' "$(tg_resolve_topic_from_map 'aospa=12,evolutionx=34' 'aospa-shadedark')"
printf 'm2=[%s]\\n' "$(tg_resolve_topic_from_map 'lkm=55,aospa=12' 'aospa-lkm')"
printf 'mid=[%s]\\n' "$(tg_extract_message_id "{resp}")"
"""
            res = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True)
            out = res.stdout
            self.assertIn("trim=[hello world]", out)
            self.assertIn("esc=[a &amp; &lt;b&gt;]", out)
            self.assertIn("true=[1]", out)
            self.assertIn("false=[1]", out)
            self.assertIn("t1=[-100123:45]", out)
            self.assertIn("t2=[@chan:99]", out)
            self.assertIn("t3=[@chan:]", out)
            self.assertIn("m1=[12]", out)
            self.assertIn("m2=[55]", out)
            self.assertIn("mid=[9876]", out)

    def test_all_telegram_scripts_source_shared_library(self) -> None:
        for rel in (
            "scripts/notify_telegram.sh",
            "scripts/notify_lkm_telegram.sh",
            "scripts/promote_release.sh",
        ):
            txt = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("lib/telegram.sh", txt, rel)


if __name__ == "__main__":
    unittest.main()

import json
import shutil
import subprocess
import unittest
from pathlib import Path

import scripts.validate as validate_mod

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "bot" / "worker.js"
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node is required to test bot/worker.js")
class TelegramBotWorkerTests(unittest.TestCase):
    def run_node(self, script: str) -> dict:
        proc = subprocess.run(
            [NODE, "--input-type=module", "-e", script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            self.fail(f"node failed ({proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        return json.loads(proc.stdout)

    def test_worker_syntax_is_valid(self) -> None:
        proc = subprocess.run([NODE, "--check", str(WORKER)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_aosp_sources_and_workflow_inputs_match_actual_workflows(self) -> None:
        aosp_wf = (ROOT / ".github" / "workflows" / "build-aosp.yml").read_text(encoding="utf-8")
        aospa_wf = (ROOT / ".github" / "workflows" / "build-aospa.yml").read_text(encoding="utf-8")
        pzqqt_wf = (ROOT / ".github" / "workflows" / "build-pzqqt.yml").read_text(encoding="utf-8")

        expected_aosp_sources = validate_mod.workflow_choice_options(aosp_wf, "kernel_source")
        declared_inputs = {
            "build-aosp.yml": set(validate_mod.section_inputs(aosp_wf, "workflow_dispatch", "build-aosp.yml")),
            "build-aospa.yml": set(validate_mod.section_inputs(aospa_wf, "workflow_dispatch", "build-aospa.yml")),
            "build-pzqqt.yml": set(validate_mod.section_inputs(pzqqt_wf, "workflow_dispatch", "build-pzqqt.yml")),
        }

        out = self.run_node(
            """
            import * as w from './bot/worker.js';
            const payloads = [
              w.parseQuickCommand('aospa', 'ksu ksu-next susfs=stable nomount=stable droidspaces lto=full scope=image-only kconfig=ntsync,mglru nohash draft ref=uvite name=test tc=android-r596125'),
              w.parseQuickCommand('aosp', 'evolutionx sukisu bakasu susfs=latest nomount=dev droidspaces lto=thin scope=full kconfig=bbr ref=lineage-22 name=myk tc=auto'),
              w.parseQuickCommand('melt', 'susfs=stable kconfig=ntsync,mglru nohash draft ref=melt-rebase name=MyMelt tc=llvm-slim-23.1.7'),
              w.parseQuickCommand('bouquet', 'susfs=none draft'),
            ];
            const menus = [
              w.renderRootMenu(),
              w.renderMenu({ kind: 'p', m: 15, s: 's', nm: 'd', d: 1, l: 'f', sc: 'm', h: 0, dr: 1, k: 15 }),
              w.renderMenu({ kind: 'a', src: w.AOSP_SOURCES.length - 1, m: 15, s: 's', nm: 'd', d: 1, l: 'f', sc: 'm', h: 0, dr: 1, k: 15 }),
              w.renderMenu({ kind: 'z', v: 'm', s: 's', h: 0, dr: 1, k: 15 }),
            ];
            const callbacks = [];
            for (const menu of menus) {
              for (const row of menu.reply_markup.inline_keyboard) {
                for (const btn of row) {
                  if (btn.callback_data) callbacks.push(btn.callback_data);
                }
              }
            }
            console.log(JSON.stringify({ sources: w.AOSP_SOURCES, payloads, callbacks }));
            """
        )

        self.assertEqual(sorted(out["sources"]), sorted(expected_aosp_sources))

        for payload in out["payloads"]:
            self.assertNotIn("error", payload, payload)
            wf = payload["workflow"]
            self.assertIn(wf, declared_inputs)
            unknown = sorted(set(payload["inputs"].keys()) - declared_inputs[wf])
            self.assertEqual(unknown, [], f"{wf} received undeclared inputs: {unknown}")
            for val in payload["inputs"].values():
                self.assertIsInstance(val, str, f"GitHub dispatch inputs must be strings: {payload}")

        for cb in out["callbacks"]:
            self.assertLessEqual(
                len(cb.encode("utf-8")),
                64,
                f"Telegram callback_data exceeds 64 bytes: {cb!r}",
            )

    def test_auth_fail_closed_and_end_to_end_dispatch(self) -> None:
        out = self.run_node(
            """
            import worker, { isAllowedUser, decodeState, applyStateAction, encodeState } from './bot/worker.js';

            const authChecks = {
              emptyEnv: isAllowedUser(123, {}),
              mismatch: isAllowedUser(999, { ALLOWED_USER_IDS: '123, 456' }),
              match: isAllowedUser(456, { ALLOWED_USER_IDS: '123, 456' }),
              nonNumeric: isAllowedUser('123;drop', { ALLOWED_USER_IDS: '123' }),
            };

            const calls = [];
            globalThis.fetch = async (url, init) => {
              calls.push({ url: String(url), method: (init && init.method) || 'GET', body: init && init.body ? JSON.parse(init.body) : null });
              if (String(url).includes('/dispatches')) {
                return new Response(null, { status: 204 });
              }
              return new Response(JSON.stringify({ ok: true, result: {} }), { status: 200 });
            };

            const env = {
              TELEGRAM_BOT_TOKEN: '123:TOK',
              TELEGRAM_WEBHOOK_SECRET: 'sec_abc',
              ALLOWED_USER_IDS: '777',
              GH_TOKEN: 'ghp_test',
              GH_REPO: 'tekocheng/kernel-builder',
            };

            const getRes = await worker.fetch(new Request('https://w.example/', { method: 'GET' }), env);
            const badSecretRes = await worker.fetch(new Request('https://w.example/', {
              method: 'POST',
              headers: { 'X-Telegram-Bot-Api-Secret-Token': 'wrong' },
              body: JSON.stringify({}),
            }), env);

            // Unauthorized user should produce zero outbound API calls
            const unauthRes = await worker.fetch(new Request('https://w.example/', {
              method: 'POST',
              headers: { 'X-Telegram-Bot-Api-Secret-Token': 'sec_abc' },
              body: JSON.stringify({ message: { from: { id: 999 }, chat: { id: 999 }, text: '/aospa' } }),
            }), env);
            const callsAfterUnauth = calls.length;

            // Authorized user dispatches /aospa
            const okRes = await worker.fetch(new Request('https://w.example/', {
              method: 'POST',
              headers: { 'X-Telegram-Bot-Api-Secret-Token': 'sec_abc' },
              body: JSON.stringify({
                message: { from: { id: 777 }, chat: { id: 777 }, text: '/aospa ksu susfs=stable nomount=stable droidspaces lto=full kconfig=ntsync,mglru' }
              }),
            }), env);

            // Round-trip callback decode/toggle/encode
            const dec = decodeState('p:1:ln0ti10:0:d');
            const toggled = applyStateAction(dec.state, dec.action);
            const encodedGo = encodeState(toggled, 'go');

            console.log(JSON.stringify({
              authChecks,
              getStatus: getRes.status,
              badSecretStatus: badSecretRes.status,
              unauthStatus: unauthRes.status,
              callsAfterUnauth,
              okStatus: okRes.status,
              calls,
              encodedGo,
            }));
            """
        )

        self.assertFalse(out["authChecks"]["emptyEnv"])
        self.assertFalse(out["authChecks"]["mismatch"])
        self.assertTrue(out["authChecks"]["match"])
        self.assertFalse(out["authChecks"]["nonNumeric"])
        self.assertEqual(out["getStatus"], 200)
        self.assertEqual(out["badSecretStatus"], 401)
        self.assertEqual(out["unauthStatus"], 200)
        self.assertEqual(out["callsAfterUnauth"], 0)
        self.assertEqual(out["okStatus"], 200)
        self.assertEqual(out["encodedGo"], "p:1:ln1ti10:0:go")

        dispatch_call = next(c for c in out["calls"] if "/dispatches" in c["url"])
        self.assertIn("/workflows/build-aospa.yml/dispatches", dispatch_call["url"])
        self.assertEqual(dispatch_call["body"]["ref"], "main")
        self.assertEqual(dispatch_call["body"]["inputs"]["build_kernelsu"], "true")
        self.assertEqual(dispatch_call["body"]["inputs"]["susfs"], "stable")
        self.assertEqual(dispatch_call["body"]["inputs"]["nomount"], "stable")
        self.assertEqual(dispatch_call["body"]["inputs"]["droidspaces"], "true")
        self.assertEqual(dispatch_call["body"]["inputs"]["lto"], "full")
        self.assertEqual(dispatch_call["body"]["inputs"]["extra_kconfig"], "ntsync,mglru")


if __name__ == "__main__":
    unittest.main()

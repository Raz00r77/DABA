from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKER_JS = ROOT / "bot_webhook" / "cloudflare_worker.js"
APP_DIR = ROOT / "docs" / "app"


class TestMiniAppV24(unittest.TestCase):
    def test_mini_app_files_exist_and_have_core_hooks(self) -> None:
        index_html = (APP_DIR / "index.html").read_text(encoding="utf-8")
        styles_css = (APP_DIR / "styles.css").read_text(encoding="utf-8")
        app_js = (APP_DIR / "app.js").read_text(encoding="utf-8")

        self.assertIn("telegram-web-app.js", index_html)
        self.assertIn("view-builder", index_html)
        self.assertIn("view-slips", index_html)
        self.assertIn("view-kpi", index_html)
        self.assertIn("view-radar", index_html)
        self.assertIn(".ticket-dock", styles_css)
        self.assertIn("/api/me/bootstrap", app_js)
        self.assertIn("/api/me/slips", app_js)

    def test_js_syntax_valid_for_worker_and_mini_app(self) -> None:
        for path in (WORKER_JS, APP_DIR / "app.js"):
            proc = subprocess.run(
                ["node", "--check", str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                msg=f"node --check failed for {path}: {proc.stderr}",
            )

    def test_verify_telegram_init_data_hmac_accepts_valid_and_rejects_bad(self) -> None:
        worker_src = WORKER_JS.read_text(encoding="utf-8")
        start = worker_src.index("async function verifyTelegramInitData(")
        end = worker_src.index("async function resolveNotifyChatId(")
        fn_src = worker_src[start:end]

        node_script = fn_src + r"""
(async () => {
  const crypto = require("node:crypto");
  const botToken = "123456:TEST_SECRET_TOKEN";
  const signInitData = (pairs) => {
    const sorted = [...pairs].sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
    const checkStr = sorted.map(([k, v]) => `${k}=${v}`).join("\n");
    const secret = crypto.createHmac("sha256", "WebAppData").update(botToken).digest();
    const hash = crypto.createHmac("sha256", secret).update(checkStr).digest("hex");
    const qs = new URLSearchParams([...pairs, ["hash", hash]]);
    return qs.toString();
  };

  const nowSec = Math.floor(Date.now() / 1000);
  const userJson = JSON.stringify({ id: 987654321, username: "filippo", first_name: "Filippo" });

  const validRaw = signInitData([
    ["auth_date", String(nowSec)],
    ["query_id", "AAHdF6IQAAAAAN0XohDhrOrc"],
    ["user", userJson],
  ]);
  const ok = await verifyTelegramInitData(validRaw, botToken);

  const tamperedRaw = validRaw.replace("filippo", "attacker");
  const tampered = await verifyTelegramInitData(tamperedRaw, botToken);

  const expiredRaw = signInitData([
    ["auth_date", String(nowSec - 172800)],
    ["user", userJson],
  ]);
  const expired = await verifyTelegramInitData(expiredRaw, botToken);

  console.log(JSON.stringify({ ok, tampered, expired }));
})();
"""
        proc = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        res = json.loads(proc.stdout.strip())
        self.assertIsNotNone(res["ok"])
        self.assertEqual(res["ok"]["user"]["id"], 987654321)
        self.assertEqual(res["ok"]["displayName"], "@filippo")
        self.assertIsNone(res["tampered"])
        self.assertIsNone(res["expired"])

    def test_kronos_kv_auth_and_direct_link_hooks(self) -> None:
        index_html = (APP_DIR / "index.html").read_text(encoding="utf-8")
        styles_css = (APP_DIR / "styles.css").read_text(encoding="utf-8")
        app_js = (APP_DIR / "app.js").read_text(encoding="utf-8")
        worker_src = WORKER_JS.read_text(encoding="utf-8")

        self.assertIn("securityGate", index_html)
        self.assertIn("KRONOS // SECURITY GATE", index_html)
        self.assertIn("RUNNER-01", index_html)
        self.assertIn(".security-gate", styles_css)
        self.assertIn("/api/auth/status", app_js)
        self.assertIn("/api/auth/unlock", app_js)
        self.assertIn("start_param", app_js)
        self.assertIn("KRONOS_AUTH_KV", worker_src)
        self.assertIn("BOT_ACCESS_PASSWORD", worker_src)
        self.assertIn("MINIAPP_DIRECT_URL", worker_src)
        self.assertIn("/unlock", worker_src)

        start = worker_src.index("const DEFAULT_MINI_APP_URL")
        end = worker_src.index("function escapeHtml(")
        helpers_src = worker_src[start:end]

        node_script = helpers_src + r"""
(async () => {
  const store = new Map();
  const kv = {
    async get(k, opts) {
      const v = store.get(k);
      if (v === undefined) return null;
      return opts && opts.type === "json" ? JSON.parse(v) : v;
    },
    async put(k, v) { store.set(k, v); },
  };
  const env = {
    BOT_ACCESS_PASSWORD: "neural",
    KRONOS_AUTH_KV: kv,
    MINIAPP_DIRECT_URL: "https://t.me/KronosRunner01Bot/app",
    ALLOWED_CHAT_IDS: "-100999888",
  };
  const before = await isUserAuthorized(env, 4242);
  await authorizeUserInKv(env, 4242, "bot");
  const after = await isUserAuthorized(env, 4242);
  const badPwd = constantTimeEqual("wrong", env.BOT_ACCESS_PASSWORD);
  const goodPwd = constantTimeEqual("neural", env.BOT_ACCESS_PASSWORD);
  const grpBtn = getMiniAppButton(false, env);
  const prvBtn = getMiniAppButton(true, env);
  console.log(JSON.stringify({ before, after, badPwd, goodPwd, grpBtn, prvBtn }));
})();
"""
        proc = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        res = json.loads(proc.stdout.strip())
        self.assertFalse(res["before"]["authorized"])
        self.assertTrue(res["after"]["authorized"])
        self.assertFalse(res["badPwd"])
        self.assertTrue(res["goodPwd"])
        self.assertEqual(res["grpBtn"]["url"], "https://t.me/KronosRunner01Bot/app")
        self.assertIn("web_app", res["prvBtn"])


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""前端 id 引用完整性（ui_refs）：JS 里引用的元素必须在 index.html 或动态生成里存在。

为什么需要：自升级代理曾加了读 `setTeamScopeHeartbeat` 的逻辑，却**忘了把复选框加进
设置页**就宣布完成（task-mvs4un2x）。py_compile + unittest 都覆盖不了"元素存不存在"，
这条静态检查就是专门拦这个的。
"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gantry.ui_refs import ALLOWED_MISSING, check_ui_id_refs  # noqa: E402


class CheckFunctionTests(unittest.TestCase):
    def _mk(self, html: str, js: str) -> Path:
        """造一个最小 webui 目录：app.js 已退役，逻辑在 webui/js/*.js（这里放 globals.js）。"""
        root = Path(tempfile.mkdtemp(prefix="gantry_ui_"))
        (root / "webui" / "js").mkdir(parents=True)
        (root / "webui" / "index.html").write_text(html, encoding="utf-8")
        (root / "webui" / "js" / "globals.js").write_text(js, encoding="utf-8")
        return root

    def test_missing_id_detected(self):
        root = self._mk('<div id="a"></div>',
                        "document.getElementById('a');document.getElementById('ghost');")
        r = check_ui_id_refs(root)
        ids = [m["id"] for m in r["missing"]]
        self.assertEqual(ids, ["ghost"])

    def test_dynamically_created_id_counts(self):
        root = self._mk('<div></div>',
                        "el.innerHTML=`<input id='dyn'>`;el.id='mine';"
                        "document.getElementById('dyn');document.getElementById('mine');")
        r = check_ui_id_refs(root)
        self.assertEqual(r["missing"], [])

    def test_missing_files_skips(self):
        root = Path(tempfile.mkdtemp(prefix="gantry_ui_empty_"))
        r = check_ui_id_refs(root)
        self.assertTrue(r["skipped"])

    def test_line_numbers_reported(self):
        root = self._mk('<div></div>', "\n\ndocument.getElementById('ghost');")
        r = check_ui_id_refs(root)
        # 报告形如 "webui/js/globals.js:3"（多文件后必须带文件名，否则定位不到）
        self.assertTrue(r["missing"][0]["lines"][0].endswith("globals.js:3"),
                        r["missing"][0]["lines"])

    def test_second_page_ids_count(self):
        """独立页（image-agent.html）里定义的 id 也算存在：
        页面专属 JS（如 imageagent.js）只在自己的页面运行，
        它引用的元素不该被 index.html 误判为缺漏（beta.45 发布曾因此挂掉）。"""
        root = self._mk('<div id="a"></div>',
                        "document.getElementById('toast');")
        (root / "webui" / "image-agent.html").write_text(
            '<div id="toast"></div>', encoding="utf-8")
        r = check_ui_id_refs(root)
        self.assertEqual(r["missing"], [])


class RealCodeTests(unittest.TestCase):
    def test_current_webui_has_no_missing_refs(self):
        """现网 webui 必须零缺漏（`sid` 是有意防御的兜底，已白名单）。"""
        r = check_ui_id_refs(ROOT)
        self.assertFalse(r["skipped"])
        self.assertGreater(r["defined"], 100)
        self.assertEqual(r["missing"], [],
                         f"新缺漏：{r['missing']}（要么补上元素，要么说明理由再加白名单）")

    def test_allowlist_is_tiny_and_documented(self):
        """白名单不许膨胀（每个都得有理由，见 ui_refs.py 的注释）。"""
        self.assertLessEqual(len(ALLOWED_MISSING), 3)

    def test_self_validate_includes_ui_refs(self):
        src = (ROOT / "gantry" / "tools_self.py").read_text(encoding="utf-8")
        self.assertIn("check_ui_id_refs", src)
        self.assertIn('"ui_refs"', src)
        self.assertIn("引用了不存在的元素 id", src)


class UiAssetRouteTests(unittest.TestCase):
    """每个 webui 顶层 .html 独立页都必须能被 /ui/{asset} 白名单服务。

    Phase 1 复查发现的阻断缺陷：image-agent.html 与 vendor/konva.js 存在，
    但静态路由白名单不含它们 → 页面 404。这条测试防止以后新增独立页再漏放行。
    """

    def _route_whitelist(self):
        """与 routes_core.web_ui_asset 相同的判定（保持同步；改路由时这里会红）。"""
        import re
        def allowed(asset: str) -> bool:
            if asset in ("boot.js", "i18n.js", "favicon.ico", "image-agent.html"):
                return True
            return bool(re.fullmatch(
                r"(?:js|css|img|vendor)/[0-9A-Za-z._-]+\.(?:js|css|png|webp|svg)", asset))
        return allowed

    def test_every_top_level_html_is_served(self):
        allowed = self._route_whitelist()
        pages = [p.name for p in (ROOT / "webui").glob("*.html")]
        self.assertIn("index.html", pages)
        blocked = [p for p in pages if p != "index.html" and not allowed(p)]
        self.assertEqual(blocked, [],
                         f"独立页被 /ui/ 白名单拦截（404）：{blocked}；"
                         "在 routes_core.web_ui_asset 放行并同步本测试")

    def test_page_local_assets_are_served(self):
        """页面引用的 vendor/ 资产必须在白名单目录内。"""
        import re
        allowed = self._route_whitelist()
        html = (ROOT / "webui" / "image-agent.html").read_text(encoding="utf-8")
        refs = re.findall(r'(?:src|href)="(vendor/[^"]+|js/[^"]+)"', html)
        self.assertTrue(refs, "image-agent.html 应引用 vendor/js 资产")
        blocked = [r for r in refs if not allowed(r.split("?")[0])]
        self.assertEqual(blocked, [], f"页面资产被 404：{blocked}")


if __name__ == "__main__":
    unittest.main()

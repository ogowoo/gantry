# -*- coding: utf-8 -*-
"""发布打包清单回归：release.yml 的 $required 必须覆盖全部运行资产。

事故（beta.45~47）：image-agent 的引擎目录 image_engine/ 从未进打包清单——
zip 更新的用户拿不到 image_engine/io.py、mask.py，image-agent 开箱即坏；
updater 又不删除"新包里没有"的旧条目，连回退都没得报。这条测试用源码扫描
保证：被 gantry/ 或 plugins/ 直接 import 的**顶层目录**必须在打包清单里。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELEASE_YML = ROOT / ".github" / "workflows" / "release.yml"


def _required_list() -> list[str]:
    text = RELEASE_YML.read_text(encoding="utf-8")
    m = re.search(r"\$required\s*=\s*@\(([^)]+)\)", text, re.S)
    assert m, "release.yml 里找不到 $required = @(...) 清单"
    return re.findall(r'"([^"]+)"', m.group(1))


def _imported_top_dirs() -> set[str]:
    """被 gantry/ 与 plugins/ 源码直接 import 的顶层目录名。"""
    out: set[str] = set()
    pat = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_][A-Za-z0-9_]*)", re.M)
    for base in ("gantry", "plugins"):
        for py in (ROOT / base).rglob("*.py"):
            if "__pycache__" in py.parts:
                continue
            text = py.read_text(encoding="utf-8", errors="replace")
            for name in pat.findall(text):
                d = ROOT / name
                if d.is_dir() and any(d.glob("*.py")):
                    out.add(name)
    return out


class ReleaseStagingTests(unittest.TestCase):
    def test_core_assets_listed(self):
        req = set(_required_list())
        for item in ("gantry", "webui", "plugins", "scripts", "docs", "skills",
                     "personas", "tests", "image_engine", "AGENT.md",
                     "requirements.txt", "requirements-lock.txt",
                     "config.example.json"):
            self.assertIn(item, req, f"打包清单缺 {item}（zip 更新会丢这个资产）")

    def test_imported_top_dirs_are_listed(self):
        """源码直接 import 的顶层目录必须进打包清单（防 image_engine 事故重演）。"""
        req = set(_required_list())
        missing = sorted(d for d in _imported_top_dirs() if d not in req)
        self.assertEqual(missing, [],
                         f"被源码 import 但不在打包清单里的顶层目录：{missing}")


if __name__ == "__main__":
    unittest.main()

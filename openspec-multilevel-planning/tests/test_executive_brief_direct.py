"""executive-algorithm-review-brief 用户视角端到端直译症状锚（首日红锚，收尾全绿）。

D1: design_brief Schema、字数预算、核心算法三要素与反编码噪音静态硬门及历史计划自动去噪投影。
D2: 四幕左右同屏并排主视口、SVG 几何净空与字符预算、零编码噪音及默认折叠契约附录零截断。
D3: 单轴 100% 同序焦点步进、隐藏冗余追问入口、恢复图节点原生点击与批注草稿编辑删除回退。
D4: 三条新规则登记与 antipattern coverage 闭合、技能三件套文档接线及历史计划纯净兼容渲染。
"""
from __future__ import annotations

import copy
import html as html_lib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
for _entry in (str(ROOT), str(SCRIPTS)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import antipattern  # noqa: E402
import logical_view  # noqa: E402
import plan_ir  # noqa: E402
from tests.test_arch_logic_delta_direct import (  # noqa: E402
    commit_all,
    init_git_repo,
    sample_v2_plan_dict,
)

_VOID_TAGS = frozenset({
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
})

_NON_HUMAN_KEYS = frozenset({
    "leaves",
    "leaf",
    "source_mode",
    "id",
    "adr_id",
    "diagram_ref",
    "focus_id",
    "change",
})

_TAG_TOKEN_RE = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9-]*)\b([^>]*?)(/?)>")
_HIDDEN_BLOCK_RE = re.compile(
    r"<(script|style|dialog)\b[^>]*>[\s\S]*?</\1>",
    re.IGNORECASE,
)
_SVG_BLOCK_RE = re.compile(r"<svg\b[^>]*>[\s\S]*?</svg>", re.IGNORECASE)
_VIEWBOX_RE = re.compile(
    r'\bviewBox\s*=\s*["\']\s*[+-]?[0-9.eE+-]+[\s,]+[+-]?[0-9.eE+-]+[\s,]+([0-9]+(?:\.[0-9]+)?)[\s,]+([0-9]+(?:\.[0-9]+)?)\s*["\']',
    re.IGNORECASE,
)
_FONT_SIZE_ATTR_RE = re.compile(
    r'\bfont-size\s*=\s*["\']\s*([0-9]+(?:\.[0-9]+)?)(?:px)?\s*["\']',
    re.IGNORECASE,
)
_FONT_SIZE_STYLE_RE = re.compile(
    r"font-size\s*:\s*([0-9]+(?:\.[0-9]+)?)(?:px)?",
    re.IGNORECASE,
)
_CLASS_ATTR_RE = re.compile(r'\bclass\s*=\s*["\']([^"\']*)["\']', re.IGNORECASE)
_OPENING_DETAILS_RE = re.compile(r'<details\b[^>]*\bid="osmp-contract-appendix"[^>]*>', re.IGNORECASE)
_DOCK_DATA_RE = re.compile(
    r'<script\b[^>]*\bid="osmp-dock-data"[^>]*>([\s\S]*?)</script>',
    re.IGNORECASE,
)
_SCRIPT_BLOCK_RE = re.compile(r"<script\b([^>]*)>([\s\S]*?)</script>", re.IGNORECASE)


def _make_plan_with_design_brief() -> dict:
    plan = copy.deepcopy(sample_v2_plan_dict())
    plan["design_brief"] = {
        "background_and_goals": {
            "pain_point": "审阅页将底层中间表示与大段代码差异平铺展开，导致难以聚焦高层设计意图。",
            "goal": "将主视口收敛为三点五屏以内的四幕高层与核心算法审阅台，编码账目全部折叠收底。",
            "scope_boundary": "仅重塑计划简报校验与审阅网页投影排版，不改变底层签字锁与真源防过期协议。",
        },
        "conceptual_architecture": {
            "overview": "通过共享权威存储端口统一承载跨实例原文读写，切断历史局部字典直连依赖。",
            "components": [
                {
                    "id": "port",
                    "name": "共享存储端口",
                    "responsibility": "提供单一权威键值状态读写契约",
                    "change": "add",
                },
                {
                    "id": "blob",
                    "name": "原文读写视图",
                    "responsibility": "委托共享端口执行跨实例状态同步",
                    "change": "modify",
                },
            ],
            "walkthrough": [
                {
                    "title": "新增单一权威存储端口",
                    "explanation": "建立统一共享存储抽象，收拢跨实例读写状态主权。",
                    "focus_id": "port",
                },
                {
                    "title": "切换视图委托并切断旧直连",
                    "explanation": "原文读写视图改为单向委托共享存储端口，移除遗留局部字典依赖。",
                    "focus_id": "blob",
                },
            ],
        },
        "core_algorithms": [
            {
                "id": "ALG-PORT-DELEGATION",
                "title": "单一权威端口状态委托与跨实例一致性机制",
                "diagram_ref": "SEQ-RELOAD-READ",
                "preconditions": "视图实例完成初始化并持有同一共享存储端口实例引用。",
                "core_mechanics": [
                    "写入请求直接提交至共享存储端口权威容器，消除实例级私有字典双写。",
                    "新开视图实例按业务键从共享存储端口直接读取最新提交状态，保证跨实例立即可见。",
                ],
                "invariants": "任意时刻键值真源唯一归属共享存储端口，实例重启或重建零状态丢失且零旧字典直连边。",
                "leaves": ["01-core#01.1"],
            }
        ],
        "tradeoffs": [
            {
                "adr_id": "ADR-1",
                "topic": "单一权威存储端口替代遗留局部字典",
                "chosen": "引入共享存储端口承载唯一权威状态并闭合跨模块拓扑边界",
                "rejected": "保留局部字典双写兜底分支（会制造第二状态源引发失步）",
                "impact": "需一次性迁移读写视图调用方，换取跨实例强一致与清晰主权边界",
            }
        ],
    }
    return plan


def _setup_brief_repo(
    tmp: str,
    change: str,
    plan: dict,
    diff_marker: str = "",
) -> Tuple[Path, Path]:
    repo = Path(tmp) / "repo"
    (repo / "pkg").mkdir(parents=True, exist_ok=True)
    (repo / "tests").mkdir(parents=True, exist_ok=True)

    (repo / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "pkg" / "legacy_kv.py").write_text(
        "class LegacyKV:\n"
        "    def __init__(self):\n"
        "        self.store = {}\n",
        encoding="utf-8",
    )
    (repo / "pkg" / "port.py").write_text(
        "class SharedPort:\n"
        "    def __init__(self):\n"
        "        self.data = {}\n",
        encoding="utf-8",
    )
    (repo / "pkg" / "blob.py").write_text(
        "import pkg.legacy_kv\n\n"
        "class BlobView:\n"
        "    def __init__(self, port=None):\n"
        "        self.local = pkg.legacy_kv.LegacyKV()\n"
        "    def write(self, key, val):\n"
        "        self.local.store[key] = val\n"
        "    def read(self, key):\n"
        "        return self.local.store.get(key)\n",
        encoding="utf-8",
    )
    (repo / "pkg" / "metrics.py").write_text(
        "class Counter:\n"
        "    def add(self, n):\n"
        "        return n\n",
        encoding="utf-8",
    )

    env = init_git_repo(repo)
    commit_all(repo, env, "baseline")

    if diff_marker:
        (repo / "pkg" / "port.py").write_text(
            f"{diff_marker} = 20261220\n\n"
            "class SharedPort:\n"
            "    def __init__(self):\n"
            "        self.data = {}\n"
            "    def put(self, key, val):\n"
            "        self.data[key] = val\n"
            "    def get(self, key):\n"
            "        return self.data[key]\n",
            encoding="utf-8",
        )

    plan_copy = copy.deepcopy(plan)
    plan_copy["change"] = change
    cdir = repo / "openspec" / "changes" / change
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "plan.json").write_text(
        json.dumps(plan_copy, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return repo, cdir


def _extract_human_text(obj: Any) -> str:
    chunks: List[str] = []

    def _walk(node: Any) -> None:
        if isinstance(node, str):
            chunks.append(node)
        elif isinstance(node, list):
            for item in node:
                _walk(item)
        elif isinstance(node, dict):
            for key, val in node.items():
                if key in _NON_HUMAN_KEYS:
                    continue
                _walk(val)

    _walk(obj)
    return "\n".join(chunks)


def _strip_hidden_blocks(raw_html: str) -> str:
    return _HIDDEN_BLOCK_RE.sub(" ", raw_html)


def _visible_text(raw_html: str) -> str:
    no_hidden = _strip_hidden_blocks(raw_html)
    plain = re.sub(r"<[^>]+>", " ", no_hidden)
    return re.sub(r"\s+", " ", html_lib.unescape(plain)).strip()


def _extract_element_by_attr_marker(doc: str, marker: str, tag_name: str = "section") -> str:
    pos = doc.find(marker)
    if pos == -1:
        return ""
    open_start = doc.rfind(f"<{tag_name}", 0, pos + 1)
    if open_start == -1:
        return ""
    depth = 0
    for match in _TAG_TOKEN_RE.finditer(doc, open_start):
        is_close, name, _attrs, self_close = match.groups()
        if name.lower() != tag_name.lower():
            continue
        if self_close == "/":
            continue
        if is_close:
            depth -= 1
            if depth == 0:
                return doc[open_start:match.end()]
        else:
            depth += 1
    return doc[open_start:]


def _extract_class_elements(doc: str, class_token: str) -> List[str]:
    results: List[str] = []
    pos = 0
    token_re = re.compile(rf"\b{re.escape(class_token)}\b")
    while pos < len(doc):
        match = _TAG_TOKEN_RE.search(doc, pos)
        if match is None:
            break
        is_close, name, attrs, self_close = match.groups()
        if is_close or self_close == "/" or name.lower() in _VOID_TAGS:
            pos = match.end()
            continue
        cls_match = _CLASS_ATTR_RE.search(attrs)
        if cls_match and token_re.search(cls_match.group(1)):
            start = match.start()
            depth = 1
            end = match.end()
            for inner in _TAG_TOKEN_RE.finditer(doc, match.end()):
                i_close, i_name, _i_attrs, i_self = inner.groups()
                if i_name.lower() != name.lower() or i_self == "/" or i_name.lower() in _VOID_TAGS:
                    continue
                if i_close:
                    depth -= 1
                    if depth == 0:
                        end = inner.end()
                        break
                else:
                    depth += 1
            results.append(doc[start:end])
            pos = end
        else:
            pos = match.end()
    return results


def _extract_readable_svg_widths(figure_html: str) -> List[float]:
    widths: List[float] = []
    for svg_match in _SVG_BLOCK_RE.finditer(figure_html):
        svg_text = svg_match.group(0)
        vb_match = _VIEWBOX_RE.search(svg_text)
        if vb_match is None:
            continue
        view_w = float(vb_match.group(1))
        if view_w <= 40.0:
            continue
        sizes: List[float] = []
        for raw_sz in _FONT_SIZE_ATTR_RE.findall(svg_text):
            val = float(raw_sz)
            if val > 0:
                sizes.append(val)
        for raw_sz in _FONT_SIZE_STYLE_RE.findall(svg_text):
            val = float(raw_sz)
            if val > 0:
                sizes.append(val)
        if not sizes:
            if "<text" not in svg_text.lower():
                continue
            min_font = 10.0
        else:
            min_font = min(sizes)
        widths.append(view_w * 10.0 / min_font)
    return widths


def _count_board_top_level_sections(primary_no_hidden: str) -> int:
    stack: List[str] = []
    board_depth: Optional[int] = None
    count = 0
    fallback_sections = 0
    for match in _TAG_TOKEN_RE.finditer(primary_no_hidden):
        is_close, name, attrs, self_close = match.groups()
        tag = name.lower()
        if tag in _VOID_TAGS or self_close == "/":
            continue
        if is_close:
            if tag in stack:
                while stack and stack[-1] != tag:
                    stack.pop()
                if stack:
                    stack.pop()
                if board_depth is not None and len(stack) < board_depth:
                    break
        else:
            if board_depth is None:
                cls_match = _CLASS_ATTR_RE.search(attrs)
                if cls_match and re.search(r"\bboard\b", cls_match.group(1)):
                    board_depth = len(stack) + 1
                elif tag == "section" and "section" not in stack:
                    fallback_sections += 1
            elif tag == "section" and len(stack) == board_depth:
                count += 1
            stack.append(tag)
    return count if board_depth is not None else fallback_sections


def _extract_non_json_scripts(raw_html: str) -> str:
    parts: List[str] = []
    for attrs, body in _SCRIPT_BLOCK_RE.findall(raw_html):
        if re.search(r'\btype\s*=\s*["\']application/json["\']', attrs, re.IGNORECASE):
            continue
        parts.append(body)
    return "\n".join(parts)


class TestExecutiveBriefDirect(unittest.TestCase):
    def test_d1_design_brief_schema_budget_core_algorithm_triad_and_anti_coding_noise_gates(self):
        self.assertTrue(
            hasattr(plan_ir, "strip_coding_noise"),
            "plan_ir 缺少 strip_coding_noise",
        )
        self.assertTrue(
            hasattr(plan_ir, "build_executive_brief_projection"),
            "plan_ir 缺少 build_executive_brief_projection",
        )

        plan = _make_plan_with_design_brief()
        rc, lines = plan_ir.validate_plan(plan)
        self.assertEqual(rc, 0, "\n".join(lines))

        orig_sha = plan_ir.semantic_hash(plan)
        orig_ack = plan_ir.review_ack_digest(plan)
        mutated = copy.deepcopy(plan)
        mutated["design_brief"]["core_algorithms"][0]["invariants"] += "（附加约束）"
        self.assertNotEqual(plan_ir.semantic_hash(mutated), orig_sha)
        self.assertNotEqual(plan_ir.review_ack_digest(mutated), orig_ack)

        over_budget = copy.deepcopy(plan)
        over_budget["design_brief"]["background_and_goals"]["pain_point"] = "超长背景" * 80
        rc_over, lines_over = plan_ir.validate_plan(over_budget)
        self.assertNotEqual(rc_over, 0)
        self.assertIn("[plan:高层简报失格]", "\n".join(lines_over))

        missing_arch = copy.deepcopy(plan)
        del missing_arch["design_brief"]["conceptual_architecture"]
        rc_miss, lines_miss = plan_ir.validate_plan(missing_arch)
        self.assertNotEqual(rc_miss, 0)
        self.assertIn("[plan:高层简报失格]", "\n".join(lines_miss))

        empty_alg = copy.deepcopy(plan)
        empty_alg["design_brief"]["core_algorithms"] = []
        rc_alg, lines_alg = plan_ir.validate_plan(empty_alg)
        self.assertNotEqual(rc_alg, 0)
        self.assertIn("[plan:核心算法披露缺失]", "\n".join(lines_alg))

        no_inv = copy.deepcopy(plan)
        no_inv["design_brief"]["core_algorithms"][0]["invariants"] = ""
        rc_inv, lines_inv = plan_ir.validate_plan(no_inv)
        self.assertNotEqual(rc_inv, 0)
        self.assertIn("[plan:核心算法披露缺失]", "\n".join(lines_inv))

        no_mech = copy.deepcopy(plan)
        no_mech["design_brief"]["core_algorithms"][0]["core_mechanics"] = []
        rc_mech, lines_mech = plan_ir.validate_plan(no_mech)
        self.assertNotEqual(rc_mech, 0)
        self.assertIn("[plan:核心算法披露缺失]", "\n".join(lines_mech))

        for noisy_text in (
            "修改 scripts/plan_ir.py 实现",
            "调用 compute(key: str) -> int 处理",
            "path_prefix=pkg/port.py signature=foo",
            "由 01-core#01.1 落地",
        ):
            noisy_plan = copy.deepcopy(plan)
            noisy_plan["design_brief"]["background_and_goals"]["goal"] = noisy_text
            rc_noise, lines_noise = plan_ir.validate_plan(noisy_plan)
            self.assertNotEqual(rc_noise, 0, f"未拦截编码噪音: {noisy_text}")
            self.assertIn("[plan:高层混入编码噪音]", "\n".join(lines_noise), noisy_text)

        cleaned = plan_ir.strip_coding_noise(
            "修改 scripts/plan_ir.py 与 path_prefix=pkg/port.py signature=foo 由 01-core#01.1 处理"
        )
        for bad_tok in ("scripts/plan_ir.py", "path_prefix=", "signature=", "01-core#01.1"):
            self.assertNotIn(bad_tok, cleaned)

        legacy_plan = copy.deepcopy(sample_v2_plan_dict())
        legacy_sha_a = plan_ir.semantic_hash(legacy_plan)
        legacy_sha_b = plan_ir.semantic_hash(copy.deepcopy(legacy_plan))
        legacy_ack_a = plan_ir.review_ack_digest(legacy_plan)
        legacy_ack_b = plan_ir.review_ack_digest(copy.deepcopy(legacy_plan))
        self.assertEqual(legacy_sha_a, legacy_sha_b)
        self.assertEqual(legacy_ack_a, legacy_ack_b)

        proj = plan_ir.build_canonical_review_projection(legacy_plan)
        self.assertIn("executive_brief", proj)
        brief = proj["executive_brief"]
        self.assertEqual(brief["source_mode"], "purified_legacy")
        for section_key in (
            "background_and_goals",
            "conceptual_architecture",
            "core_algorithms",
            "tradeoffs",
        ):
            self.assertTrue(brief.get(section_key), f"executive_brief 缺少非空块 {section_key}")

        brief_json = json.dumps(brief, ensure_ascii=False)
        for forbidden_raw in ("path_prefix=", "signature=", "symbols=", "pkg/port.py"):
            self.assertNotIn(forbidden_raw, brief_json)
        human_text = _extract_human_text(brief)
        for forbidden_tok in ("path_prefix=", "signature=", "symbols=", "01-core#01.1", "pkg/port.py"):
            self.assertNotIn(forbidden_tok, human_text)

    def test_d2_four_act_guided_side_by_side_viewport_budget_and_collapsed_contract_appendix(self):
        self.assertTrue(
            hasattr(plan_ir, "build_executive_brief_projection"),
            "plan_ir 缺少 build_executive_brief_projection",
        )

        long_sig = (
            "SharedPort.put_with_fenced_authority_snapshot("
            "key: str, val: str, expected_epoch: int = 0, strict_isolation: bool = True"
            ") -> QuorumReceipt"
        )
        self.assertGreater(len(long_sig), 120)

        plan = _make_plan_with_design_brief()
        plan["architecture"]["modules"][0]["ports"][0]["signature"] = long_sig

        with tempfile.TemporaryDirectory() as tmp:
            _repo, cdir = _setup_brief_repo(
                tmp,
                "exec-brief-demo",
                plan,
                diff_marker="LIVE_DIFF_EXECUTIVE_APPENDIX_ONLY",
            )
            rc, lines, html_out = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))

            drift_rc, drift_lines = logical_view.check_view_drift(str(cdir))
            self.assertEqual(drift_rc, 0, "\n".join(drift_lines))

            html = html_out or (cdir / "LOGICAL_PLAN.html").read_text(encoding="utf-8")

            pos1 = html.find('data-osmp-act="act-1-background"')
            pos2 = html.find('data-osmp-act="act-2-architecture"')
            pos3 = html.find('data-osmp-act="act-3-algorithms"')
            pos4 = html.find('data-osmp-act="act-4-tradeoffs"')
            pos_appendix = html.find('<details id="osmp-contract-appendix"')
            for label, pos in (
                ("act-1-background", pos1),
                ("act-2-architecture", pos2),
                ("act-3-algorithms", pos3),
                ("act-4-tradeoffs", pos4),
                ("osmp-contract-appendix", pos_appendix),
            ):
                self.assertNotEqual(pos, -1, f"缺少锚点 {label}")
            self.assertTrue(pos1 < pos2 < pos3 < pos4 < pos_appendix, "四幕与附录顺序错误")

            answer_pos = html.find('id="answer"')
            self.assertNotEqual(answer_pos, -1, "缺少 #answer 首幕")
            self.assertLess(answer_pos, pos2)

            act2_sec = _extract_element_by_attr_marker(html, 'data-osmp-act="act-2-architecture"')
            act3_sec = _extract_element_by_attr_marker(html, 'data-osmp-act="act-3-algorithms"')
            act4_sec = _extract_element_by_attr_marker(html, 'data-osmp-act="act-4-tradeoffs"')
            self.assertIn('id="panel-tradeoffs-impact"', act4_sec)
            self.assertRegex(act4_sec, r'class="[^"]*\bosmp-tradeoffs-table\b[^"]*"')

            for act_name, sec_html in (("act-2-architecture", act2_sec), ("act-3-algorithms", act3_sec)):
                self.assertRegex(
                    sec_html,
                    r'class="[^"]*\bpanel-body\b[^"]*\bguided\b[^"]*"',
                    f"{act_name} 缺少 .panel-body.guided",
                )
                figures = _extract_class_elements(sec_html, "guide-figure")
                texts = _extract_class_elements(sec_html, "guide-text")
                self.assertTrue(figures, f"{act_name} 缺少 .guide-figure")
                self.assertTrue(texts, f"{act_name} 缺少 .guide-text")
                for guide_text_html in texts:
                    self.assertNotIn("<table", guide_text_html.lower(), f"{act_name} 的 .guide-text 内禁止嵌入 table")

                readable_widths: List[float] = []
                for fig_html in figures:
                    readable_widths.extend(_extract_readable_svg_widths(fig_html))
                self.assertTrue(readable_widths, f"{act_name} 的 .guide-figure 缺少可测 SVG viewBox")
                for width in readable_widths:
                    self.assertLessEqual(
                        width,
                        860.0,
                        f"{act_name} 的 SVG readableWidth={width:.1f} 超过 860px 预算",
                    )

            act3_text = _visible_text(act3_sec)
            for snippet in (
                "持有同一共享存储端口实例引用",
                "消除实例级私有字典双写",
                "零状态丢失",
            ):
                self.assertIn(snippet, act3_text, f"核心算法幕缺少三要素文字: {snippet}")

            details_match = _OPENING_DETAILS_RE.search(html)
            self.assertIsNotNone(details_match, '缺少 <details id="osmp-contract-appendix">')
            self.assertIsNone(
                re.search(r"\bopen\b", details_match.group(0), re.IGNORECASE),
                "osmp-contract-appendix 默认必须关闭，不得携带 open 属性",
            )

            primary_html = html[:pos_appendix]
            appendix_html = html[pos_appendix:]
            primary_no_hidden = _strip_hidden_blocks(primary_html)
            primary_text = _visible_text(primary_html)

            self.assertNotIn('id="work-orders-dag"', primary_no_hidden)
            for banned_tok in (
                long_sig,
                "LIVE_DIFF_EXECUTIVE_APPENDIX_ONLY",
                "path_prefix=",
                "signature=",
                "symbols=",
                "01-core#01.1",
                "pkg/port.py",
                'id="work-orders-dag"',
                "legacy_kv [KEEP]",
                "metrics [KEEP]",
            ):
                self.assertNotIn(banned_tok, primary_text, f"主视口泄漏编码噪音: {banned_tok}")

            appendix_unescaped = html_lib.unescape(appendix_html)
            for required_tok in (
                long_sig,
                "LIVE_DIFF_EXECUTIVE_APPENDIX_ONLY",
                'id="work-orders-dag"',
                "DISK",
                "MEM",
                "RETRY",
            ):
                self.assertIn(required_tok, appendix_unescaped, f"折叠附录丢失完整契约内容: {required_tok}")

            board_sections = _count_board_top_level_sections(primary_no_hidden)
            self.assertLessEqual(board_sections, 6, f"主视口 .board 顶层 section 数 {board_sections} > 6")
            self.assertLessEqual(
                len(primary_text),
                4500,
                f"主视口非脚本可见字符数 {len(primary_text)} > 4500",
            )

    def test_d3_unified_inline_critique_delete_draft_and_native_node_click_restoration(self):
        plan = _make_plan_with_design_brief()
        with tempfile.TemporaryDirectory() as tmp:
            _repo, cdir = _setup_brief_repo(
                tmp,
                "exec-brief-demo",
                plan,
                diff_marker="LIVE_DIFF_D3_MARKER",
            )
            rc, lines, html_out = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))
            html = html_out or (cdir / "LOGICAL_PLAN.html").read_text(encoding="utf-8")

            dock_match = _DOCK_DATA_RE.search(html)
            self.assertIsNotNone(dock_match, "缺少 #osmp-dock-data")
            dock = json.loads(dock_match.group(1))
            dock_order = [u["unit_id"] for u in dock.get("units", [])]
            self.assertTrue(dock_order, "DOCK.units 不得为空")

            pos_appendix = html.find('<details id="osmp-contract-appendix"')
            primary_html = html[:pos_appendix] if pos_appendix != -1 else html
            primary_no_hidden = _strip_hidden_blocks(primary_html)

            chip_order = re.findall(r'data-jump-unit="([^"]+)"', primary_no_hidden)
            dom_order = re.findall(
                r'<(?:section|tr)\b[^>]*\bdata-unit-id="([^"]+)"',
                primary_no_hidden,
                re.IGNORECASE,
            )
            self.assertEqual(dock_order, chip_order, "DOCK.units 与顶栏胶囊顺序不一致")
            self.assertEqual(dock_order, dom_order, "DOCK.units 与主视口 DOM 单元顺序不一致")

            self.assertRegex(
                html,
                r"\.ask-button[^{]*\{[^}]*display\s*:\s*none",
                "缺少隐藏冗余 .ask-button 的 CSS 规则",
            )

            dock_js = getattr(logical_view, "_DOCK_JS", "") or _extract_non_json_scripts(html)
            self.assertNotRegex(
                dock_js,
                r'closest\(\s*["\']\[data-node-id\]["\']\s*\)[\s\S]{0,400}openNoteDialog',
                "_DOCK_JS 仍劫持点击 [data-node-id] 弹出批注对话框",
            )

            self.assertIn("data-edit-note", dock_js, "缺少批注草稿编辑控件 data-edit-note")
            self.assertIn("data-del-note", dock_js, "缺少批注草稿删除控件 data-del-note")
            self.assertRegex(
                dock_js,
                r"state\.notes\.length\s*(?:===?\s*0|>\s*0|!==?\s*0|\?)",
                "缺少删空草稿后基于 state.notes.length 回退主按钮签字态的逻辑",
            )

    def test_d4_checkcov_antipattern_docs_wiring_and_legacy_plan_purified_compatibility(self):
        expected_rules = (
            "plan:高层简报失格",
            "plan:核心算法披露缺失",
            "plan:高层混入编码噪音",
        )
        rules_text = (ROOT / "scripts" / "rules.tsv").read_text(encoding="utf-8")
        registry_text = (ROOT / "references" / "anti-patterns" / "registry.tsv").read_text(encoding="utf-8")
        for rule_id in expected_rules:
            self.assertIn(rule_id, rules_text, f"scripts/rules.tsv 缺少规则 {rule_id}")
            self.assertIn(rule_id, registry_text, f"references/anti-patterns/registry.tsv 缺少规则 {rule_id}")

        rc_cov, cov_lines = antipattern.check_coverage()
        self.assertEqual(rc_cov, 0, "\n".join(cov_lines))

        doc_tokens = (
            "design_brief",
            "核心算法",
            "osmp-contract-appendix",
            "plan:高层简报失格",
            "plan:核心算法披露缺失",
            "plan:高层混入编码噪音",
        )
        for rel_doc in ("SKILL.md", "apply-orchestration.md", "review-checklist.md"):
            doc_text = (ROOT / rel_doc).read_text(encoding="utf-8")
            if rel_doc == "SKILL.md" and "](references/commands.md)" in doc_text:
                doc_text += (ROOT / "references" / "commands.md").read_text(encoding="utf-8")
            for tok in doc_tokens:
                self.assertIn(tok, doc_text, f"{rel_doc} 未接线 {tok}")

        legacy_plan = copy.deepcopy(sample_v2_plan_dict())
        self.assertNotIn("design_brief", legacy_plan)
        with tempfile.TemporaryDirectory() as tmp:
            _repo, cdir = _setup_brief_repo(
                tmp,
                "legacy-demo",
                legacy_plan,
                diff_marker="LIVE_DIFF_LEGACY_MARKER",
            )
            rc, lines, html_out = logical_view.render_html(str(cdir))
            self.assertEqual(rc, 0, "\n".join(lines))

            drift_rc, drift_lines = logical_view.check_view_drift(str(cdir))
            self.assertEqual(drift_rc, 0, "\n".join(drift_lines))

            html = html_out or (cdir / "LOGICAL_PLAN.html").read_text(encoding="utf-8")
            positions = [
                html.find('data-osmp-act="act-1-background"'),
                html.find('data-osmp-act="act-2-architecture"'),
                html.find('data-osmp-act="act-3-algorithms"'),
                html.find('data-osmp-act="act-4-tradeoffs"'),
                html.find('<details id="osmp-contract-appendix"'),
            ]
            for pos in positions:
                self.assertNotEqual(pos, -1, "历史兼容渲染缺少四幕或附录锚点")
            self.assertEqual(positions, sorted(positions), "历史兼容渲染四幕与附录顺序错误")
            details_match = _OPENING_DETAILS_RE.search(html)
            self.assertIsNotNone(details_match)
            self.assertIsNone(re.search(r"\bopen\b", details_match.group(0), re.IGNORECASE))


if __name__ == "__main__":
    unittest.main()

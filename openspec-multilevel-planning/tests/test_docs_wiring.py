"""文档接线（spec gates [C26], [C36], [C41], [C45] & [C49]）：SKILL / apply / review-checklist / validate.sh 接线契约校验。"""
from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "SKILL.md"
APPLY = ROOT / "apply-orchestration.md"
REVIEW = ROOT / "review-checklist.md"
VALIDATE = ROOT / "scripts" / "validate.sh"
COMMANDS = ROOT / "references" / "commands.md"
COMMANDS_LINK = "](references/commands.md)"

# 文档中的行为承诺必须绑定一条在册回归测试，防止文档与引擎漂移。
DOC_CLAIMS = (
    (
        "同轮就绪兄弟单写面放行",
        "test_v3_ephemeral_e2e.TestV3SiblingWriteRelease.test_ready_siblings_editing_main_tree_concurrently_do_not_deadlock",
    ),
    (
        "常驻核心端到端套件受CI守护与受控路径定向放行",
        "test_v3_core_suite_ci_guard.TestV3CoreSuiteCiGuard.test_e2e_core_suite_ci_wiring_r45_carveout_regression_and_fold_persistence",
    ),
)
WAVE = "validate.sh wave"
SENTENCE = "apply-orchestration.md §九 缺「回收后先跑 %s，就绪 ≥2 并发派发」一句" % WAVE

OSMP_STEP = "validate.sh osmp step"
OSMP_SIGN = "validate.sh osmp sign"
OSMP_DONE = "validate.sh osmp done"
LOGICAL_HTML = "LOGICAL_PLAN.html"


def check_docs(skill_text, apply_text):
    """返回 C26 wave 接线缺失项；空列表表示两处文档都写到了 wave 命令与回收后派发口径。"""
    missing = []
    if WAVE not in skill_text:
        missing.append("SKILL.md ⚙ 列表缺 %s 行" % WAVE)
    if WAVE not in apply_text:
        missing.append("apply-orchestration.md 缺 %s 命令" % WAVE)
    wired = any(WAVE in line and "回收后先跑" in line and "就绪" in line and "并发派发" in line
                for line in apply_text.splitlines())
    if not wired:
        missing.append(SENTENCE)
    return missing


def check_osmp_and_question_card_docs(skill_text, apply_text, review_text):
    """返回 C36 单按钮喂食器协议、主代理 Ω 分工引导、任务类型路由与追问卡三要素接线缺失项。"""
    missing = []
    for token in (
        OSMP_STEP,
        OSMP_SIGN,
        OSMP_DONE,
        LOGICAL_HTML,
        "plan.json",
        "NEXT_TASK_TYPE",
        "EXECUTOR_ROLE",
        "SUBAGENT_IMPLEMENTATION",
        "SUBAGENT_READONLY_AUDIT",
    ):
        if token not in skill_text:
            missing.append(f"SKILL.md 缺 {token}")
    has_omega_rule = any(
        "一般情况下" in line and "主代理" in line and "Ω" in line and "子代理" in line
        for line in skill_text.splitlines()
    )
    if not has_omega_rule:
        missing.append("SKILL.md 缺「一般情况下主代理仅负责 Ω 职责、其余分派子代理」分工引导")
    has_qcard = all(k in skill_text for k in ("追问卡", "背景", "选项及影响", "推荐"))
    if not has_qcard:
        missing.append("SKILL.md 缺追问卡「背景、选项及影响、推荐」三要素规范")
    for token in (OSMP_STEP, OSMP_DONE, "NEXT_TASK_TYPE", "EXECUTOR_ROLE", "SUBAGENT_IMPLEMENTATION", "SUBAGENT_READONLY_AUDIT"):
        if token not in apply_text:
            missing.append(f"apply-orchestration.md 缺 {token}")
    has_apply_omega = any(
        "一般情况下" in line and "主代理" in line and "Ω" in line and "子代理" in line
        for line in apply_text.splitlines()
    )
    if not has_apply_omega:
        missing.append("apply-orchestration.md 总纲缺「一般情况下主代理仅履行 Ω 职责、其余分派子代理」引导")
    for token in (LOGICAL_HTML, "witness", "anti-patterns.tsv"):
        if token not in review_text:
            missing.append(f"review-checklist.md 缺 {token}")
    return missing


def check_arch_logic_delta_and_ack_docs(skill_text, apply_text, review_text, validate_text):
    """返回 C41 架构状态主权与双核心逻辑增量、C4 渐进披露同构叠加/对齐分叉 Diff、--ack 主动审阅硬门与 AST 架构精化围栏接线缺失项。"""
    missing = []
    for token in (
        "R01-R43",
        "R01–R43",
        "adrs",
        "strict_edges",
        "state_ownership",
        "core_logic",
        "sequences",
        "state_machines",
        "failure_post",
        "同构叠加",
        "--ack",
        "ack_digest",
        "R42",
        "R43",
    ):
        if token not in skill_text:
            missing.append(f"SKILL.md 缺 {token}")
    for token in (
        "--ack",
        "ack_digest",
        "R42",
        "strict_edges",
        "symbols",
        "R43",
        "R01–R43",
    ):
        if token not in apply_text:
            missing.append(f"apply-orchestration.md 缺 {token}")
    for token in (
        "同构叠加",
        "--ack",
        "osmp sign <change-dir> --sha256 <hex> --ack <hex>",
        "R42",
        "R43",
    ):
        if token not in review_text:
            missing.append(f"review-checklist.md 缺 {token}")
    for token in (
        "osmp <step|sign|done|compile|view|status>",
        "sign <change-dir> --sha256 <hex> --ack <hex>",
        "R01-R43",
    ):
        if token not in validate_text:
            missing.append(f"scripts/validate.sh 缺 {token}")
    return missing


def check_diagram_review_and_direct_sign_docs(skill_text, apply_text, review_text, validate_text):
    """返回 C45 五类原生 SVG 图上原位点批审阅、osmp review 本地 127.0.0.1 一键直签与 file:// 绝对路径双模回退协议接线缺失项。"""
    missing = []
    for token in (
        "validate.sh osmp review",
        "127.0.0.1",
        "SVG",
        "原位",
        "file://",
        "绝对路径",
        "泳道",
        "三色胶囊",
    ):
        if token not in skill_text:
            missing.append(f"SKILL.md 缺 {token}")
    for token in (
        "validate.sh osmp review",
        "127.0.0.1",
        "SVG",
        "原位",
        "file://",
        "绝对路径",
    ):
        if token not in apply_text:
            missing.append(f"apply-orchestration.md 缺 {token}")
    for token in (
        "validate.sh osmp review",
        "127.0.0.1",
        "SVG",
        "原位",
        "file://",
        "绝对路径",
    ):
        if token not in review_text:
            missing.append(f"review-checklist.md 缺 {token}")
    if "osmp review <change-dir>" not in validate_text:
        missing.append("scripts/validate.sh 缺 osmp review <change-dir>")
    elif any(
        "osmp <step|sign|done|compile|view|status>" in line and "osmp review <change-dir>" not in line
        for line in validate_text.splitlines()
    ):
        missing.append("scripts/validate.sh 存在未接线 osmp review <change-dir> 的 osmp 用法行")
    return missing


def check_archify_evidence_console_docs(skill_text, apply_text, review_text, validate_text):
    """返回 C49 Archify 一页式证据控制台、6-Hash CAS 防过期与无状态批注返工协议接线缺失项。"""
    missing = []
    doc_tokens = (
        "archify",
        "Explainer",
        "Architecture Delta",
        "CanonicalReviewProjection",
        "6-Hash",
        "truth_envelope",
        "VIEW_STALE",
        "localStorage",
        "osmp feedback",
        ".osmp/feedback.json",
        "OMEGA_PLAN_REPAIR",
        "notes[]",
    )
    for label, text in (
        ("SKILL.md", skill_text),
        ("apply-orchestration.md", apply_text),
        ("review-checklist.md", review_text),
    ):
        for token in doc_tokens:
            if token not in text:
                missing.append(f"{label} 缺 {token}")
    for token in ("archify", "osmp feedback", "6-Hash", "truth_envelope", "VIEW_STALE"):
        if token not in validate_text:
            missing.append(f"scripts/validate.sh 缺 {token}")
    if "osmp feedback" in validate_text and any(
        "osmp <step|sign|done|compile|view|status>" in line and "osmp feedback" not in line
        for line in validate_text.splitlines()
    ):
        missing.append("scripts/validate.sh 存在未接线 osmp feedback 的 osmp 用法行")
    return missing


def check_executive_algorithm_brief_docs(
    skill_text: str,
    apply_text: str,
    review_text: str,
) -> list[str]:
    """返回四幕高层设计与核心算法审阅台及折叠附录协议接线缺失项。"""
    missing: list[str] = []
    doc_tokens = (
        "design_brief",
        "核心算法",
        "osmp-contract-appendix",
        "plan:高层简报失格",
        "plan:核心算法披露缺失",
        "plan:高层混入编码噪音",
        "四幕",
    )
    for label, text in (
        ("SKILL.md", skill_text),
        ("apply-orchestration.md", apply_text),
        ("review-checklist.md", review_text),
    ):
        for token in doc_tokens:
            if token not in text:
                missing.append(f"{label} 缺 {token}")
    return missing


def check_core_suite_ci_guard_docs(
    skill_text: str,
    apply_text: str,
    review_text: str,
) -> list[str]:
    """返回常驻核心端到端套件 CI 守护与变异门禁协议接线缺失项。"""
    missing: list[str] = []
    doc_tokens = (
        "core_suite",
        "常驻核心端到端套件",
        "CORE_SUITE_REGRESSION",
        "min_mutation_kill_rate",
        "plan:核心套件契约非法",
        "osmp:核心套件未接CI",
        "osmp:核心套件回归未清",
    )
    for label, text in (
        ("SKILL.md", skill_text),
        ("apply-orchestration.md", apply_text),
        ("review-checklist.md", review_text),
    ):
        for token in doc_tokens:
            if token not in text:
                missing.append(f"{label} 缺 {token}")
    return missing


def read(path):
    return path.read_text(encoding="utf-8")


def read_skill():
    """SKILL.md 及其必读的命令参考；未链接则只计 SKILL.md，细节不得绕过入口。"""
    text = read(SKILL)
    if COMMANDS_LINK in text:
        text += "\n" + read(COMMANDS)
    return text


def drop_lines(text, needle):
    """删掉含 needle 的行，模拟文档漏写该接线。"""
    return "\n".join(line for line in text.splitlines() if needle not in line)


class TestDocsWiring(unittest.TestCase):
    def test_doc_claims_are_bound_to_existing_tests(self):
        docs = read_skill() + read(APPLY) + read(REVIEW)
        for phrase, test_id in DOC_CLAIMS:
            self.assertIn(phrase, docs, f"承诺已从文档删除，请同步删除 DOC_CLAIMS 条目: {phrase}")
            mod_name, cls_name, meth = test_id.rsplit(".", 2)
            if str(Path(__file__).resolve().parent) not in sys.path:
                sys.path.insert(0, str(Path(__file__).resolve().parent))
            mod = importlib.import_module(mod_name)
            self.assertTrue(hasattr(getattr(mod, cls_name, None), meth), f"文档承诺「{phrase}」缺绑定测试 {test_id}")

    def test_skill_links_command_reference(self):
        self.assertIn(COMMANDS_LINK, read(SKILL))
        self.assertTrue(COMMANDS.is_file())

    def test_skill_and_apply_wire_wave(self):
        self.assertEqual([], check_docs(read_skill(), read(APPLY)))

    def test_skill_wires_osmp_single_button_and_question_cards(self):
        self.assertEqual(
            [],
            check_osmp_and_question_card_docs(read_skill(), read(APPLY), read(REVIEW)),
        )

    def test_docs_wiring_rejects_missing_mention(self):
        missing = check_docs(drop_lines(read_skill(), WAVE), drop_lines(read(APPLY), WAVE))
        self.assertIn("SKILL.md ⚙ 列表缺 %s 行" % WAVE, missing)
        self.assertIn("apply-orchestration.md 缺 %s 命令" % WAVE, missing)
        self.assertIn(SENTENCE, missing)

        missing_osmp = check_osmp_and_question_card_docs(
            drop_lines(drop_lines(drop_lines(read_skill(), OSMP_STEP), "追问卡"), "一般情况下"),
            drop_lines(drop_lines(read(APPLY), OSMP_DONE), "一般情况下"),
            drop_lines(read(REVIEW), LOGICAL_HTML),
        )
        self.assertIn(f"SKILL.md 缺 {OSMP_STEP}", missing_osmp)
        self.assertIn("SKILL.md 缺追问卡「背景、选项及影响、推荐」三要素规范", missing_osmp)
        self.assertIn("SKILL.md 缺「一般情况下主代理仅负责 Ω 职责、其余分派子代理」分工引导", missing_osmp)
        self.assertIn(f"apply-orchestration.md 缺 {OSMP_DONE}", missing_osmp)
        self.assertIn("apply-orchestration.md 总纲缺「一般情况下主代理仅履行 Ω 职责、其余分派子代理」引导", missing_osmp)
        self.assertIn(f"review-checklist.md 缺 {LOGICAL_HTML}", missing_osmp)

    def test_skill_wires_arch_logic_delta_and_active_review_ack(self):
        self.assertEqual(
            [],
            check_arch_logic_delta_and_ack_docs(
                read_skill(),
                read(APPLY),
                read(REVIEW),
                read(VALIDATE),
            ),
        )

    def test_docs_wiring_rejects_missing_arch_delta_or_ack_mention(self):
        missing = check_arch_logic_delta_and_ack_docs(
            drop_lines(drop_lines(drop_lines(drop_lines(read_skill(), "state_ownership"), "failure_post"), "--ack"), "R43"),
            drop_lines(drop_lines(read(APPLY), "--ack"), "strict_edges"),
            drop_lines(drop_lines(read(REVIEW), "同构叠加"), "--ack"),
            drop_lines(drop_lines(read(VALIDATE), "--ack"), "R01-R43"),
        )
        self.assertIn("SKILL.md 缺 state_ownership", missing)
        self.assertIn("SKILL.md 缺 failure_post", missing)
        self.assertIn("SKILL.md 缺 --ack", missing)
        self.assertIn("SKILL.md 缺 R43", missing)
        self.assertIn("apply-orchestration.md 缺 --ack", missing)
        self.assertIn("apply-orchestration.md 缺 strict_edges", missing)
        self.assertIn("review-checklist.md 缺 同构叠加", missing)
        self.assertIn("review-checklist.md 缺 --ack", missing)
        self.assertIn("review-checklist.md 缺 osmp sign <change-dir> --sha256 <hex> --ack <hex>", missing)
        self.assertIn("scripts/validate.sh 缺 sign <change-dir> --sha256 <hex> --ack <hex>", missing)
        self.assertIn("scripts/validate.sh 缺 R01-R43", missing)

    def test_skill_wires_diagram_first_review_and_osmp_review_server(self):
        self.assertEqual(
            [],
            check_diagram_review_and_direct_sign_docs(
                read_skill(),
                read(APPLY),
                read(REVIEW),
                read(VALIDATE),
            ),
        )

    def test_docs_wiring_rejects_missing_osmp_review_or_svg_inplace_approval(self):
        missing = check_diagram_review_and_direct_sign_docs(
            drop_lines(drop_lines(drop_lines(drop_lines(read_skill(), "osmp review"), "127.0.0.1"), "原位"), "file://"),
            drop_lines(drop_lines(drop_lines(read(APPLY), "osmp review"), "127.0.0.1"), "原位"),
            drop_lines(drop_lines(drop_lines(read(REVIEW), "osmp review"), "127.0.0.1"), "原位"),
            drop_lines(read(VALIDATE), "osmp review"),
        )
        self.assertIn("SKILL.md 缺 validate.sh osmp review", missing)
        self.assertIn("SKILL.md 缺 127.0.0.1", missing)
        self.assertIn("SKILL.md 缺 原位", missing)
        self.assertIn("SKILL.md 缺 file://", missing)
        self.assertIn("apply-orchestration.md 缺 validate.sh osmp review", missing)
        self.assertIn("apply-orchestration.md 缺 127.0.0.1", missing)
        self.assertIn("apply-orchestration.md 缺 原位", missing)
        self.assertIn("review-checklist.md 缺 validate.sh osmp review", missing)
        self.assertIn("review-checklist.md 缺 127.0.0.1", missing)
        self.assertIn("review-checklist.md 缺 原位", missing)
        self.assertIn("scripts/validate.sh 缺 osmp review <change-dir>", missing)

        partial_validate = read(VALIDATE).replace("osmp review <change-dir>", "osmp_removed", 1)
        if "osmp <step|sign|done|compile|view|status>" in partial_validate:
            missing_partial = check_diagram_review_and_direct_sign_docs(
                read_skill(),
                read(APPLY),
                read(REVIEW),
                partial_validate,
            )
            self.assertTrue(
                "scripts/validate.sh 缺 osmp review <change-dir>" in missing_partial
                or "scripts/validate.sh 存在未接线 osmp review <change-dir> 的 osmp 用法行" in missing_partial
            )

    def test_skill_wires_archify_evidence_console_cas_and_feedback_loop(self):
        self.assertEqual(
            [],
            check_archify_evidence_console_docs(
                read_skill(),
                read(APPLY),
                read(REVIEW),
                read(VALIDATE),
            ),
        )

    def test_docs_wiring_rejects_missing_archify_or_feedback_protocol(self):
        missing = check_archify_evidence_console_docs(
            drop_lines(drop_lines(drop_lines(read_skill(), "archify"), "osmp feedback"), "VIEW_STALE"),
            drop_lines(drop_lines(drop_lines(read(APPLY), "archify"), "osmp feedback"), "6-Hash"),
            drop_lines(drop_lines(drop_lines(read(REVIEW), "archify"), "osmp feedback"), "6-Hash"),
            drop_lines(drop_lines(drop_lines(read(VALIDATE), "archify"), "osmp feedback"), "VIEW_STALE"),
        )
        self.assertIn("SKILL.md 缺 archify", missing)
        self.assertIn("SKILL.md 缺 osmp feedback", missing)
        self.assertIn("SKILL.md 缺 VIEW_STALE", missing)
        self.assertIn("apply-orchestration.md 缺 archify", missing)
        self.assertIn("apply-orchestration.md 缺 osmp feedback", missing)
        self.assertIn("apply-orchestration.md 缺 6-Hash", missing)
        self.assertIn("review-checklist.md 缺 archify", missing)
        self.assertIn("review-checklist.md 缺 osmp feedback", missing)
        self.assertIn("review-checklist.md 缺 6-Hash", missing)
        self.assertIn("scripts/validate.sh 缺 archify", missing)
        self.assertIn("scripts/validate.sh 缺 osmp feedback", missing)
        self.assertIn("scripts/validate.sh 缺 VIEW_STALE", missing)

        partial_validate = read(VALIDATE).replace("osmp feedback", "osmp_fb_removed", 1)
        missing_partial = check_archify_evidence_console_docs(
            read_skill(),
            read(APPLY),
            read(REVIEW),
            partial_validate,
        )
        self.assertIn("scripts/validate.sh 存在未接线 osmp feedback 的 osmp 用法行", missing_partial)

    def test_skill_wires_four_act_executive_algorithm_brief_and_collapsed_appendix(self):
        self.assertEqual(
            [],
            check_executive_algorithm_brief_docs(
                read_skill(),
                read(APPLY),
                read(REVIEW),
            ),
        )

    def test_docs_wiring_rejects_missing_executive_algorithm_brief_protocol(self):
        missing = check_executive_algorithm_brief_docs(
            drop_lines(read_skill(), "design_brief"),
            drop_lines(read(APPLY), "osmp-contract-appendix"),
            drop_lines(read(REVIEW), "plan:高层混入编码噪音"),
        )
        self.assertIn("SKILL.md 缺 design_brief", missing)
        self.assertIn("apply-orchestration.md 缺 osmp-contract-appendix", missing)
        self.assertIn("review-checklist.md 缺 plan:高层混入编码噪音", missing)

        missing_single = check_executive_algorithm_brief_docs(
            read_skill().replace("plan:高层简报失格", "removed_rule_a"),
            read(APPLY).replace("plan:核心算法披露缺失", "removed_rule_b"),
            read(REVIEW).replace("核心算法", "removed_core_alg").replace("四幕", "removed_acts"),
        )
        self.assertIn("SKILL.md 缺 plan:高层简报失格", missing_single)
        self.assertIn("apply-orchestration.md 缺 plan:核心算法披露缺失", missing_single)
        self.assertIn("review-checklist.md 缺 核心算法", missing_single)
        self.assertIn("review-checklist.md 缺 四幕", missing_single)

    def test_skill_wires_core_suite_ci_guard_and_mutant_escalation(self):
        self.assertEqual(
            [],
            check_core_suite_ci_guard_docs(
                read_skill(),
                read(APPLY),
                read(REVIEW),
            ),
        )

    def test_docs_wiring_rejects_missing_core_suite_ci_guard_protocol(self):
        missing = check_core_suite_ci_guard_docs(
            drop_lines(read_skill(), "core_suite"),
            drop_lines(read(APPLY), "CORE_SUITE_REGRESSION"),
            drop_lines(read(REVIEW), "core_suite"),
        )
        self.assertIn("SKILL.md 缺 core_suite", missing)
        self.assertIn("apply-orchestration.md 缺 CORE_SUITE_REGRESSION", missing)
        self.assertIn("review-checklist.md 缺 core_suite", missing)

        missing_single = check_core_suite_ci_guard_docs(
            read_skill().replace("plan:核心套件契约非法", "removed_rule_a"),
            read(APPLY).replace("osmp:核心套件未接CI", "removed_rule_b"),
            read(REVIEW).replace("osmp:核心套件回归未清", "removed_rule_c").replace("min_mutation_kill_rate", "removed_rate"),
        )
        self.assertIn("SKILL.md 缺 plan:核心套件契约非法", missing_single)
        self.assertIn("apply-orchestration.md 缺 osmp:核心套件未接CI", missing_single)
        self.assertIn("review-checklist.md 缺 osmp:核心套件回归未清", missing_single)
        self.assertIn("review-checklist.md 缺 min_mutation_kill_rate", missing_single)


if __name__ == "__main__":
    unittest.main()

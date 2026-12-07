"""文档接线（spec gates [C26]）：SKILL 的 ⚙ 列表与 apply §九 须写明 wave 调度闭环。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "SKILL.md"
APPLY = ROOT / "apply-orchestration.md"
WAVE = "validate.sh wave"
SENTENCE = "apply-orchestration.md §九 缺「回收后先跑 %s，就绪 ≥2 并发派发」一句" % WAVE


def check_docs(skill_text, apply_text):
    """返回接线缺失项；空列表表示两处文档都写到了 wave 命令与回收后派发口径。"""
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


def read(path):
    return path.read_text(encoding="utf-8")


def drop_lines(text, needle):
    """删掉含 needle 的行，模拟文档漏写该接线。"""
    return "\n".join(line for line in text.splitlines() if needle not in line)


class TestDocsWiring(unittest.TestCase):
    def test_skill_and_apply_wire_wave(self):
        self.assertEqual([], check_docs(read(SKILL), read(APPLY)))

    def test_docs_wiring_rejects_missing_mention(self):
        missing = check_docs(drop_lines(read(SKILL), WAVE), drop_lines(read(APPLY), WAVE))
        self.assertIn("SKILL.md ⚙ 列表缺 %s 行" % WAVE, missing)
        self.assertIn("apply-orchestration.md 缺 %s 命令" % WAVE, missing)
        self.assertIn(SENTENCE, missing)


if __name__ == "__main__":
    unittest.main()

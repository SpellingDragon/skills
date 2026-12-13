"""约束性注释门禁回归测试（01.1）。"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import comments  # noqa: E402

HEADER = "file\tmarker\twitness\n"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def fail_lines(lines, rule):
    tail = " [" + rule + "]"
    return [line for line in lines if line.startswith("FAIL ") and line.endswith(tail)]


class TestConstraintComments(unittest.TestCase):
    def test_registered_comments_pass(self):
        """范围内多语言源码中的约束性注释在 constraint-comments.tsv 均已登记时返回 0。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change = root / "openspec" / "changes" / "demo"
            write(root / "pkg/a.py", "def f():\n    # 必须保持单真源\n    return 1\n")
            write(root / "pkg/b.go", "package p\n// MUST flush before close\nfunc g() {}\n")
            write(root / "pkg/c.ts", "export const k = 1; // 禁止跳过校验\n")
            write(
                change / "acceptance/comment-scope.txt",
                "pkg/a.py\npkg/b.go\npkg/c.ts\n",
            )
            write(
                change / "acceptance/constraint-comments.tsv",
                HEADER
                + "pkg/a.py\t保持单真源\tcheck:test_single_truth\n"
                + "pkg/b.go\tflush before close\tunjudged:由并发评审确认\n"
                + "pkg/c.ts\t禁止跳过校验\tcheck:test_guard\n",
            )
            rc, lines = comments.check_change(str(change), root=str(root))
            self.assertEqual(rc, 0, "\n".join(lines))
            self.assertTrue(any(line.endswith("[comments:全部登记]") for line in lines), lines)

    def test_unregistered_constraint_comment_fails(self):
        """命中规范约束词而未登记时触发「comments:约束注释未登记」并指出文件与行号。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change = root / "openspec" / "changes" / "demo"
            write(root / "pkg/a.py", "x = 1\n# 必须先锁后写\nx = 2\n")
            write(change / "acceptance/comment-scope.txt", "pkg/a.py\n")
            write(change / "acceptance/constraint-comments.tsv", HEADER)
            rc, lines = comments.check_change(str(change), root=str(root))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            hits = fail_lines(lines, "comments:约束注释未登记")
            self.assertEqual(len(hits), 1, lines)
            self.assertIn("pkg/a.py:2", hits[0])
            self.assertIn("必须先锁后写", hits[0])

    def test_comments_rejects_invalid_registry(self):
        """constraint-comments.tsv 缺失、表头错误或 witness 不合规时触发「comments:登记无效」。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change = root / "openspec" / "changes" / "demo"
            write(root / "pkg/clean.py", "x = 1\n")
            write(change / "acceptance/comment-scope.txt", "pkg/clean.py\n")

            with self.subTest("missing_tsv"):
                rc, lines = comments.check_change(str(change), root=str(root))
                self.assertNotEqual(rc, 0, "\n".join(lines))
                self.assertEqual(len(fail_lines(lines, "comments:登记无效")), 1, lines)

            with self.subTest("bad_header"):
                write(change / "acceptance/constraint-comments.tsv", "file\tmarker\n")
                rc, lines = comments.check_change(str(change), root=str(root))
                self.assertNotEqual(rc, 0, "\n".join(lines))
                self.assertEqual(len(fail_lines(lines, "comments:登记无效")), 1, lines)

            with self.subTest("bad_witness"):
                write(
                    change / "acceptance/constraint-comments.tsv",
                    HEADER + "pkg/clean.py\t标记\tunknown:理由\n",
                )
                rc, lines = comments.check_change(str(change), root=str(root))
                self.assertNotEqual(rc, 0, "\n".join(lines))
                self.assertEqual(len(fail_lines(lines, "comments:登记无效")), 1, lines)

    def test_comments_rejects_missing_scope_file(self):
        """comment-scope.txt 点名的文件不存在时触发「comments:范围文件缺失」。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change = root / "openspec" / "changes" / "demo"
            write(change / "acceptance/comment-scope.txt", "pkg/missing.py\n")
            write(change / "acceptance/constraint-comments.tsv", HEADER)
            rc, lines = comments.check_change(str(change), root=str(root))
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "comments:范围文件缺失")), 1, lines)

    def test_comments_skips_when_scope_absent(self):
        """无 comment-scope.txt 且未传 files 时静默放行并返回 0。"""
        with tempfile.TemporaryDirectory() as tmp:
            change = Path(tmp) / "openspec" / "changes" / "demo"
            change.mkdir(parents=True)
            rc, lines = comments.check_change(str(change))
            self.assertEqual(rc, 0, lines)
            self.assertTrue(any(line.endswith("[comments:未启用]") for line in lines), lines)

    def test_comments_ignores_normative_words_inside_strings_and_code(self):
        """引号内 # / //、Python 整除 //、URL 与 Rust lifetime/原始串不被误判为注释。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change = root / "openspec" / "changes" / "demo"
            write(
                root / "pkg/safe.py",
                'a = "# 必须保留"\n'
                'b = total // 2\n'
                'doc = """\n# 禁止当作真注释\n"""\n'
                '# 普通说明\n',
            )
            write(
                root / "pkg/safe.rs",
                'fn f<\'a>(s: &\'a str) -> &\'a str {\n'
                '    let raw = r#"// MUST ignore raw string"#;\n'
                '    let ch = \'/\';\n'
                '    s\n'
                '}\n',
            )
            write(
                root / "pkg/safe.ts",
                'const u = "https://example.com/#NEVER";\n'
                'const t = `// ALWAYS inside template`;\n'
                '// regular comment\n',
            )
            write(
                root / "pkg/safe.go",
                'package p\n'
                'var s = `// MUST ignore`\n'
                'var r = \'/\'\n',
            )
            write(
                root / "pkg/safe.jsx.tsx",
                'export const C = () => <div title="// 不可误判" />;\n',
            )
            write(
                root / "pkg/safe.js",
                'const msg = "禁止在字符串触发";\n',
            )
            write(
                change / "acceptance/comment-scope.txt",
                "pkg/safe.py\npkg/safe.rs\npkg/safe.ts\npkg/safe.go\npkg/safe.jsx.tsx\npkg/safe.js\n",
            )
            write(change / "acceptance/constraint-comments.tsv", HEADER)
            rc, lines = comments.check_change(str(change), root=str(root))
            self.assertEqual(rc, 0, "\n".join(lines))

    def test_comments_files_arg_without_registry_fails_on_normative_comment(self):
        """显式传入 files 且无 constraint-comments.tsv 时，命中约束词仍判红。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change = root / "openspec" / "changes" / "demo"
            change.mkdir(parents=True)
            write(root / "pkg/blob.py", "# 必须走唯一端口\nclass Blob:\n    pass\n")
            rc, lines = comments.check_change(str(change), root=str(root), files=["pkg/blob.py"])
            self.assertNotEqual(rc, 0, "\n".join(lines))
            self.assertEqual(len(fail_lines(lines, "comments:约束注释未登记")), 1, lines)

    def test_comments_cli_usage_and_root(self):
        """comments.py CLI 参数错误返回 2，--root 传入后按给定根目录正常核验。"""
        saved = sys.argv
        try:
            sys.argv = ["comments.py"]
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(comments.main(), 2)
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                change = root / "ch"
                write(root / "a.py", "x = 1\n")
                write(change / "acceptance/comment-scope.txt", "a.py\n")
                write(change / "acceptance/constraint-comments.tsv", HEADER)
                sys.argv = ["comments.py", str(change), "--root", str(root)]
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    self.assertEqual(comments.main(), 0, buf.getvalue())
        finally:
            sys.argv = saved


if __name__ == "__main__":
    unittest.main()

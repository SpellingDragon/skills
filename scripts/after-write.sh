#!/usr/bin/env bash
# ⚙ 写后三连: wc⊢; tail3⊢; 锚grep⊢ —— 任一失败 exit 1
set -u
if [ $# -ne 2 ]; then echo "usage: after-write.sh <file> <anchor>"; exit 2; fi
f=$1; a=$2
if [ ! -f "$f" ]; then echo "FAIL 文件不存在: $f"; exit 1; fi
echo "wc -l: $(wc -l < "$f" | tr -d ' ')"
echo "--- tail3 ---"
tail -3 "$f"
echo "--- /tail3 ---"
if grep -qF -- "$a" "$f"; then echo "PASS 锚命中: $a"; exit 0; else echo "FAIL 锚未命中: $a"; exit 1; fi

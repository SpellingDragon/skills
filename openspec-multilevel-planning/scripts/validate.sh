#!/usr/bin/env bash
# ⚙ 结构验证器。规则改动必跑: validate.sh selftest（正反样例内嵌自测）
# 用法: validate.sh top|sub|orch|sub/orch|review <dir> | r-ids <file|dir> | claims|verify <change-dir> <s5|f> | wave|witness <change-dir> | comments <change-dir> [--root DIR] | antipattern <report|diagnose|coverage|retire|escalate> ... (R01-R43 覆盖/四要素诊断) | model <init|status|validate|inspect|drift|render|preview|diff|contribute|research|recover|review> ... [--root DIR] [--json] | osmp <step|sign|done|compile|view|status> <change-dir> ... (model <init|status|validate|inspect|drift|render|preview|diff|contribute|research|recover|review> ... [--root DIR] [--json] | osmp review <change-dir> [--no-browser] [--once] | sign <change-dir> --sha256 <hex> --ack <hex> | osmp feedback <change-dir> --feedback-json '<json>' | v3: probe|reopen|check-harness|synth|rule|fold | archify 一等硬依赖 | 6-Hash truth_envelope/VIEW_STALE) | constants <change-dir> | checkcov <rules.tsv> | closure <change-dir> | runtime-evidence <manifest.tsv> | leaf ready <change-dir>|done <domain-dir> <叶号> [--cwd DIR]|status <change-dir>|guard <domain-dir> | selftest | doctor
set -u
PASS=0; FAIL=0
ok(){ echo "PASS $1"; PASS=$((PASS+1)); }
no(){ echo "FAIL $1"; FAIL=$((FAIL+1)); }
fexist(){ if [ -f "$2" ]; then ok "$1"; else no "$1"; fi; }
fgrep(){ if grep -qE -- "$2" "$3" 2>/dev/null; then ok "$1"; else no "$1"; fi; }

cmd_top(){ local d=$1
  fexist "top:proposal" "$d/proposal.md"
  fexist "top:design" "$d/design.md"
  fexist "top:tasks" "$d/tasks.md"
  fexist "top:orchestration-spec" "$d/specs/orchestration/spec.md"
  local i
  for i in 2 3 4 5; do
    fgrep "top:D$i" "^#{2,4} D$i([^0-9]|$)" "$d/design.md"
  done
}

cmd_sub(){ local d=$1
  fexist "sub:proposal" "$d/proposal.md"
  fexist "sub:design" "$d/design.md"
  fexist "sub:tasks" "$d/tasks.md"
  local s found=0
  for s in "$d"/specs/*/spec.md; do [ -f "$s" ] && found=1; done
  if [ "$found" -eq 1 ]; then ok "sub:capability-spec"; else no "sub:capability-spec"; fi
  fgrep "sub:边界与依赖节" "边界与依赖" "$d/proposal.md"
  local kw
  for kw in 依赖 被依赖 接口 禁止; do
    fgrep "sub:四要素:$kw" "$kw" "$d/proposal.md"
  done
  local n bad
  n=$(grep -cE '^- \[[ x]\] [0-9A-Za-z]' "$d/tasks.md" 2>/dev/null || true)
  if [ "${n:-0}" -gt 0 ]; then ok "sub:任务行存在"; else no "sub:任务行存在"; fi
  bad=$(grep -E '^- \[[ x]\] ' "$d/tasks.md" 2>/dev/null | grep -vc '验证：' || true)
  if [ "${bad:-1}" -eq 0 ]; then ok "sub:任务行验证面"; else no "sub:任务行验证面"; fi
  python3 "$(cd "$(dirname "$0")" && pwd)/anchors.py" domain "$d" || no "sub:逐叶锚"
  python3 "$(cd "$(dirname "$0")" && pwd)/leaf.py" guard "$d" > /dev/null 2>&1 || no "sub:已勾叶无台账凭据"
}

orch_pyramid(){ local f=$1 l1 l2 l3 l4
  l1=$(grep -n '一、结论' "$f" 2>/dev/null | head -1 | cut -d: -f1)
  l2=$(grep -n '二、编排四问' "$f" 2>/dev/null | head -1 | cut -d: -f1)
  l3=$(grep -n '三、明细' "$f" 2>/dev/null | head -1 | cut -d: -f1)
  l4=$(grep -n '四、台账' "$f" 2>/dev/null | head -1 | cut -d: -f1)
  if [ -n "$l1" ] && [ -n "$l2" ] && [ -n "$l3" ] && [ -n "$l4" ] \
     && [ "$l1" -lt "$l2" ] && [ "$l2" -lt "$l3" ] && [ "$l3" -lt "$l4" ]; then
    ok "orch:金字塔四层序"
  else
    no "orch:金字塔四层序"
  fi
}

cmd_orch(){ local d=$1
  fgrep "orch:mermaid图" '```mermaid' "$d/tasks.md"
  local h
  h=$(mktemp)
  head -20 "$d/tasks.md" > "$h" 2>/dev/null
  local kw
  for kw in 只编排 启动门 波次; do
    if grep -q "$kw" "$h" 2>/dev/null; then ok "orch:头部三行:$kw"; else no "orch:头部三行:$kw"; fi
  done
  rm -f "$h"
  fexist "orch:ORCHESTRATION.md" "$d/ORCHESTRATION.md"
  orch_pyramid "$d/ORCHESTRATION.md"
  fgrep "orch:F1收尾任务" '^- \[[ x]\] F1 ' "$d/tasks.md"
  python3 "$(cd "$(dirname "$0")" && pwd)/anchors.py" top "$d" || no "orch:一级含叶形行"
  local bad
  bad=$(grep -E '^- \[[ x]\] ' "$d/tasks.md" 2>/dev/null | grep -vcE '(F[0-9]|changes/)' || true)
  if [ "${bad:-1}" -eq 0 ]; then ok "orch:一级纯编排"; else no "orch:一级纯编排"; fi
}

cmd_review(){ local d=$1
  cmd_top "$d"
  cmd_orch "$d"
  local s dom
  for s in "$d"/specs/*/spec.md "$d"/changes/*/specs/*/spec.md; do
    [ -f "$s" ] || continue
    fgrep "review:scenario:$s" '^#### Scenario' "$s"
  done
  for dom in "$d"/changes/*/; do
    [ -d "$dom" ] && cmd_sub "$dom"
  done
}

cmd_rids(){ local f=$1
  if [ -d "$f" ]; then
    local file num head defs dup max
    for file in "$f"/R[0-9]*.md; do
      [ -f "$file" ] || continue
      num=$(basename "$file" | grep -oE '^R[0-9]+' | grep -oE '[0-9]+')
      head=$(grep -m1 -oE '^# R[0-9]+' "$file" | grep -oE '[0-9]+')
      if [ -z "$head" ] || [ "$((10#$num))" != "$((10#$head))" ]; then
        no "rids:文件编号不符 $(basename "$file")（首行 # R${head:-无}）"
      fi
    done
    defs=$(cat "$f"/R[0-9]*.md 2>/dev/null | grep -oE '^# R[0-9]+' | grep -oE '[0-9]+' | sort -n)
    dup=$(printf '%s\n' "$defs" | uniq -d | tr '\n' ' ')
    if [ -z "${dup// /}" ]; then ok "rids:定义唯一"; else no "rids:重复定义: $dup"; fi
    max=$(printf '%s\n' "$defs" | tail -1)
    echo "INFO max=R${max:-0} → 新条目≔R$(( ${max:-0} + 1 ))（接续，⊘重排）"
    return
  fi
  if [ ! -f "$f" ]; then no "rids:文件存在"; return; fi
  local defs dup max
  defs=$(grep -vE '^#{2,4} R[0-9]+–' "$f" | grep -oE '^#{2,4} R[0-9]+|\*\*R[0-9]+' | grep -oE '[0-9]+' | sort -n)
  dup=$(printf '%s\n' "$defs" | uniq -d | tr '\n' ' ')
  if [ -z "${dup// /}" ]; then ok "rids:定义唯一"; else no "rids:重复定义: $dup"; fi
  max=$(printf '%s\n' "$defs" | tail -1)
  echo "INFO max=R${max:-0} → 新条目≔R$(( ${max:-0} + 1 ))（接续，⊘重排）"
}

runtime_evidence(){ local manifest=$1
  bash "$(cd "$(dirname "$0")" && pwd)/runtime-evidence.sh" "$manifest"
}

selftest_runtime_evidence(){ local t hash
  t=$(mktemp -d "${TMPDIR:-/tmp}/vst-runtime.XXXXXX")
  printf 'source\n' > "$t/source.ts"
  printf 'artifact\n' > "$t/artifact.js"
  cp "$t/artifact.js" "$t/installed.js"
  hash=$(shasum -a 256 "$t/artifact.js" | cut -d' ' -f1)
  printf 'source\t%s\t%s\nartifact\t%s\t%s\ninstalled\t%s\t%s\n' \
    "$t/source.ts" "$(shasum -a 256 "$t/source.ts" | cut -d' ' -f1)" \
    "$t/artifact.js" "$hash" "$t/installed.js" "$hash" > "$t/good.tsv"
  if runtime_evidence "$t/good.tsv" > "$t/good.log" 2>&1; then echo "PASS selftest:runtime-evidence正例"; else echo "FAIL selftest:runtime-evidence正例"; cat "$t/good.log"; rm -rf "$t"; return 1; fi
  printf 'stale\n' > "$t/installed.js"
  if runtime_evidence "$t/good.tsv" > "$t/bad.log" 2>&1; then echo "FAIL selftest:runtime-evidence反例未拦"; rm -rf "$t"; return 1; else echo "PASS selftest:runtime-evidence反例"; fi
  cp "$t/artifact.js" "$t/installed.js"
  touch -t 203001010000 "$t/source.ts"
  if runtime_evidence "$t/good.tsv" > "$t/mtime.log" 2>&1; then echo "FAIL selftest:runtime-evidence陈旧构建反例未拦"; rm -rf "$t"; return 1; else echo "PASS selftest:runtime-evidence陈旧构建反例"; fi
  rm -rf "$t"
}

closure(){ python3 "$(cd "$(dirname "$0")" && pwd)/closure.py" "$1"; }

cmd_sub_orch(){ local d=$1 dom
  cmd_orch "$d"
  for dom in "$d"/changes/*/; do
    [ -d "$dom" ] && cmd_sub "$dom"
  done
}

replace_once(){ python3 - "$1" "$2" "$3" <<'PY'
import pathlib, sys
path = pathlib.Path(sys.argv[1])
text = path.read_text(encoding="utf-8")
old, new = sys.argv[2], sys.argv[3]
if old not in text:
    print(f"missing selftest mutation target: {old}", file=sys.stderr)
    sys.exit(1)
path.write_text(text.replace(old, new, 1), encoding="utf-8")
PY
}

closure_field(){ python3 - "$1" "$2" "$3" "$4" "$5" <<'PY'
import csv, sys
path, key_column, key, column, value = sys.argv[1:]
with open(path, encoding="utf-8", newline="") as handle:
    rows = list(csv.reader(handle, delimiter="\t"))
header = rows[0]
key_index, column_index = header.index(key_column), header.index(column)
found = False
for row in rows[1:]:
    if row and row[key_index] == key:
        row[column_index] = value
        found = True
if not found:
    print(f"missing selftest row: {key}", file=sys.stderr)
    sys.exit(1)
with open(path, "w", encoding="utf-8", newline="") as handle:
    csv.writer(handle, delimiter="\t", lineterminator="\n").writerows(rows)
PY
}

closure_drop(){ python3 - "$1" "$2" <<'PY'
import csv, sys
path, key = sys.argv[1:]
with open(path, encoding="utf-8", newline="") as handle:
    rows = list(csv.reader(handle, delimiter="\t"))
header = rows[0]
key_index = header.index("leaf_id")
rows = [rows[0]] + [row for row in rows[1:] if not row or row[key_index] != key]
with open(path, "w", encoding="utf-8", newline="") as handle:
    csv.writer(handle, delimiter="\t", lineterminator="\n").writerows(rows)
PY
}

selftest_closure(){ local t good cg bad=0 case log repo_case
  unset CLOSURE_EXTRA_ROOTS
  t=$(mktemp -d "${TMPDIR:-/tmp}/vst-closure.XXXXXX")
  good="$t/repo/openspec/changes/closure-demo"
  cg="$good"
  mkdir -p "$cg/acceptance" "$t/repo/internal/engine"
  printf '%s\n' '- [ ] 1.1 接线 —— 写面：internal/engine 读入口 —— 验证：go test ./internal/engine' '- [ ] 1.2 更新 docs/guide.md —— 验证：test -f docs/guide.md' > "$cg/tasks.md"
  printf '%s\n' 'package engine' '' 'type SegmentIndex struct{}' '' 'func (s *SegmentIndex) Invalidate() {}' 'func (s *SegmentIndex) Rebuild() {}' 'func OpenTier() (*SegmentIndex, error) { return &SegmentIndex{}, nil }' 'func helperOnly() {}' 'var fallbackIndex = &SegmentIndex{}' > "$t/repo/internal/engine/entry.go"
  printf '%s\n' 'package engine' '' 'import "testing"' '' 'func TestOpenTierCommitRecovery(t *testing.T) { OpenTier(); helperOnly() }' 'func TestOpenTierCommitFailureKeepsDiskConsistent(t *testing.T) { OpenTier() }' 'func TestOpenTierReopenConsistent(t *testing.T) { OpenTier() }' 'func TestOnlyHelper(t *testing.T) { fallbackIndex.Invalidate() }' > "$t/repo/internal/engine/entry_test.go"
  { printf 'leaf_id\tentry_file\tentry_symbol\te2e_anchor\tfailure_anchor\tpost_disk\tpost_memory\tpost_retry\trecovery_anchor\tderived\n'
    printf '1.1\tinternal/engine/entry.go\tOpenTier\tTestOpenTierCommitRecovery\tTestOpenTierCommitFailureKeepsDiskConsistent\t写失败不留半段\t失败释放全部资源\t重试与重开一致\tTestOpenTierReopenConsistent\tsegmentIndex\n'
  } > "$cg/acceptance/closure.tsv"
  printf 'structure\tauthority\tinvalidated_by\trebuilt_by\tevidence_file\nsegmentIndex\tjournal.kv\tInvalidate\tRebuild\tinternal/engine/entry.go\n' > "$cg/acceptance/derived.tsv"
  if closure "$cg" > "$t/good.log" 2>&1 && ! grep -q '^FAIL ' "$t/good.log"; then
    echo "PASS selftest:closure正例"
  else
    echo "FAIL selftest:closure正例"; cat "$t/good.log"; bad=$((bad + 1))
  fi

  new_case(){ local root=$1
    mkdir -p "$root"
    cp -R "$t/repo/." "$root/"
    repo_case="$root"
    case="$root/openspec/changes/closure-demo"
  }

  closure_reject(){ local name=$1 marker=$2
    if closure "$case" > "$log" 2>&1; then
      echo "FAIL selftest:closure负例未拦:$name"; cat "$log"; bad=$((bad + 1))
    elif grep -Fq -- "$marker" "$log"; then
      echo "PASS selftest:closure负例:$name"
    else
      echo "FAIL selftest:closure负例原因不符:$name"; cat "$log"; bad=$((bad + 1))
    fi
  }

  case="$t/case-product-path-no-go"; new_case "$case"; log="$t/product-path-no-go.log"
  closure_drop "$case/acceptance/closure.tsv" 1.1
  closure_reject product-path-no-go "产品叶缺账 1.1"
  case="$t/case-test-only"; new_case "$case"; log="$t/test-only.log"
  replace_once "$case/tasks.md" '- [ ] 1.1 接线 —— 写面：internal/engine 读入口' '- [ ] 1.1 覆盖 —— 写面：internal/engine 测试'
  closure_drop "$case/acceptance/closure.tsv" 1.1
  if closure "$case" > "$log" 2>&1 && ! grep -q '^FAIL ' "$log"; then
    echo "PASS selftest:closure纯测试叶不纳"
  else
    echo "FAIL selftest:closure纯测试叶误纳"; cat "$log"; bad=$((bad + 1))
  fi

  case="$t/case-entry-test"; new_case "$case"; log="$t/entry-test.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 1.1 entry_file internal/engine/entry_test.go
  closure_reject entry-file-test "entry_file 指测试文件"
  case="$t/case-symbol"; new_case "$case"; log="$t/symbol.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 1.1 entry_symbol MissingEntry
  closure_reject missing-symbol "entry_symbol 未声明"
  case="$t/case-test-only-internal"; new_case "$case"; log="$t/test-only-internal.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 1.1 entry_symbol helperOnly
  closure_reject test-only-internal "entry_symbol 仅测试可达"
  case="$t/case-e2e"; new_case "$case"; log="$t/e2e.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 1.1 e2e_anchor TestAbsentE2E
  closure_reject missing-e2e "e2e_anchor 缺失"
  case="$t/case-e2e-reference"; new_case "$case"; log="$t/e2e-reference.log"
  replace_once "$repo_case/internal/engine/entry_test.go" 'func TestOpenTierCommitRecovery(t *testing.T) { OpenTier(); helperOnly() }' 'func TestOpenTierCommitRecovery(t *testing.T) { fallbackIndex.Invalidate() }'
  closure_reject e2e-no-entry-reference "e2e 未引用 entry_symbol"
  case="$t/case-failure"; new_case "$case"; log="$t/failure.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 1.1 failure_anchor TestAbsentFailure
  closure_reject missing-failure "failure_anchor 缺失"
  case="$t/case-post-disk"; new_case "$case"; log="$t/post-disk.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 1.1 post_disk ""
  closure_reject empty-post-disk "post_disk 为空"
  case="$t/case-post-memory"; new_case "$case"; log="$t/post-memory.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 1.1 post_memory ""
  closure_reject empty-post-memory "post_memory 为空"
  case="$t/case-post-retry"; new_case "$case"; log="$t/post-retry.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 1.1 post_retry ""
  closure_reject empty-post-retry "post_retry 为空"
  case="$t/case-recovery"; new_case "$case"; log="$t/recovery.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 1.1 recovery_anchor TestAbsentRecovery
  closure_reject missing-recovery "recovery_anchor 缺失"
  case="$t/case-derived"; new_case "$case"; log="$t/derived.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 1.1 derived segmentIndex,MissingIndex
  closure_reject unregistered-derived "derived 未登记"
  case="$t/case-authority"; new_case "$case"; log="$t/authority.log"
  printf 'otherIndex\tjournal.kv\tInvalidate\tRebuild\tinternal/engine/entry.go\n' >> "$case/acceptance/derived.tsv"
  closure_reject duplicate-authority "authority 重复"
  case="$t/case-rebuild"; new_case "$case"; log="$t/rebuild.log"
  closure_field "$case/acceptance/derived.tsv" structure segmentIndex rebuilt_by MissingRebuild
  closure_reject missing-rebuild "rebuilt_by 未声明"
  case="$t/case-invalidate"; new_case "$case"; log="$t/invalidate.log"
  closure_field "$case/acceptance/derived.tsv" structure segmentIndex invalidated_by MissingInvalidate
  closure_reject missing-invalidate "invalidated_by 未声明"

  # Python 叶样例：skills/ 生产模块 + tests/ 测试
  local py_repo="$t/prepo" py_good
  py_good="$py_repo/openspec/changes/closure-demo"
  mkdir -p "$py_good/acceptance" "$py_repo/skills" "$py_repo/tests"
  printf '%s\n' '- [ ] 2.1 接线 —— 写面：skills/entry.py 读入口 —— 验证：python3 -m unittest tests/test_entry.py' '- [ ] 2.2 更新 docs/guide.md —— 验证：test -f docs/guide.md' > "$py_good/tasks.md"
  cat > "$py_repo/skills/entry.py" <<'PYEOF'
class TierIndex:
    def invalidate(self):
        pass

    def rebuild(self):
        pass


def open_tier():
    return TierIndex()


def _helper_only():
    return None


def run_tier():
    return open_tier()
PYEOF
  cat > "$py_repo/tests/test_entry.py" <<'PYEOF'
import unittest

from skills.entry import _helper_only, open_tier


class TestTier(unittest.TestCase):
    def test_open_tier_commit_recovery(self):
        result = open_tier()
        _helper_only()
        self.assertIsNotNone(result)

    def test_open_tier_commit_failure_keeps_disk_consistent(self):
        open_tier()

    def test_open_tier_reopen_consistent(self):
        open_tier()
PYEOF
  { printf 'leaf_id\tentry_file\tentry_symbol\te2e_anchor\tfailure_anchor\tpost_disk\tpost_memory\tpost_retry\trecovery_anchor\tderived\n'
    printf '2.1\tskills/entry.py\topen_tier\ttest_open_tier_commit_recovery\ttest_open_tier_commit_failure_keeps_disk_consistent\t写失败不留半段\t失败释放全部资源\t重试与重开一致\ttest_open_tier_reopen_consistent\ttierIndex\n'
  } > "$py_good/acceptance/closure.tsv"
  printf 'structure\tauthority\tinvalidated_by\trebuilt_by\tevidence_file\ntierIndex\tjournal.kv\tinvalidate\trebuild\tskills/entry.py\n' > "$py_good/acceptance/derived.tsv"
  if closure "$py_good" > "$t/py-good.log" 2>&1 && ! grep -q '^FAIL ' "$t/py-good.log"; then
    echo "PASS selftest:closure-py正例"
  else
    echo "FAIL selftest:closure-py正例"; cat "$t/py-good.log"; bad=$((bad + 1))
  fi

  new_py_case(){ local root=$1
    mkdir -p "$root"
    cp -R "$py_repo/." "$root/"
    repo_case="$root"
    case="$root/openspec/changes/closure-demo"
  }
  case="$t/case-py-product-path"; new_py_case "$case"; log="$t/py-product-path.log"
  closure_drop "$case/acceptance/closure.tsv" 2.1
  closure_reject py-product-path-no-go "产品叶缺账 2.1"
  case="$t/case-py-entry-test"; new_py_case "$case"; log="$t/py-entry-test.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 2.1 entry_file tests/test_entry.py
  closure_reject py-entry-file-test "entry_file 指测试文件"
  case="$t/case-py-symbol"; new_py_case "$case"; log="$t/py-symbol.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 2.1 entry_symbol MissingEntry
  closure_reject py-missing-symbol "entry_symbol 未声明"
  case="$t/case-py-e2e"; new_py_case "$case"; log="$t/py-e2e.log"
  replace_once "$repo_case/tests/test_entry.py" '        result = open_tier()' '        result = TierIndex()'
  closure_reject py-e2e-no-entry-reference "e2e 未引用 entry_symbol"
  case="$t/case-py-test-only"; new_py_case "$case"; log="$t/py-test-only.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 2.1 entry_symbol _helper_only
  closure_reject py-test-only-internal "entry_symbol 仅测试可达"

  # Rust 叶样例：crates/ 生产库 + crates/*/tests 集成测试（#[test]）
  local rs_repo="$t/rrepo" rs_good
  rs_good="$rs_repo/openspec/changes/closure-demo"
  mkdir -p "$rs_good/acceptance" "$rs_repo/crates/engine/src" "$rs_repo/crates/engine/tests"
  printf '%s\n' '- [ ] 3.1 接线 —— 写面：crates/engine/src/lib.rs 读入口 —— 验证：cargo test --manifest-path crates/engine/Cargo.toml' '- [ ] 3.2 更新 docs/guide.md —— 验证：test -f docs/guide.md' > "$rs_good/tasks.md"
  cat > "$rs_repo/crates/engine/src/lib.rs" <<'RSEOF'
pub struct TierIndex {
    pub level: u8,
}

impl TierIndex {
    pub fn invalidate(&mut self) {
        self.level = 0;
    }

    pub fn rebuild(&mut self) {
        self.level = 1;
    }
}

pub fn open_tier() -> TierIndex {
    TierIndex { level: 0 }
}

fn helper_only() -> u8 {
    inner_tier_level()
}

fn inner_tier_level() -> u8 {
    TierIndex { level: 1 }.level
}

pub fn run_tier() -> TierIndex {
    open_tier()
}
RSEOF
  cat > "$rs_repo/crates/engine/tests/entry.rs" <<'RSEOF'
use engine::{helper_only, open_tier};

#[test]
fn test_open_tier_commit_recovery() {
    let tier = open_tier();
    helper_only();
    let _ = tier;
}

#[test]
fn test_open_tier_commit_failure_keeps_disk_consistent() {
    open_tier();
}

#[test]
fn test_open_tier_reopen_consistent() {
    open_tier();
}
RSEOF
  { printf 'leaf_id\tentry_file\tentry_symbol\te2e_anchor\tfailure_anchor\tpost_disk\tpost_memory\tpost_retry\trecovery_anchor\tderived\n'
    printf '3.1\tcrates/engine/src/lib.rs\topen_tier\ttest_open_tier_commit_recovery\ttest_open_tier_commit_failure_keeps_disk_consistent\t写失败不留半段\t失败释放全部资源\t重试与重开一致\ttest_open_tier_reopen_consistent\ttierIndex\n'
  } > "$rs_good/acceptance/closure.tsv"
  printf 'structure\tauthority\tinvalidated_by\trebuilt_by\tevidence_file\ntierIndex\tjournal.kv\tinvalidate\trebuild\tcrates/engine/src/lib.rs\n' > "$rs_good/acceptance/derived.tsv"
  if closure "$rs_good" > "$t/rs-good.log" 2>&1 && ! grep -q '^FAIL ' "$t/rs-good.log"; then
    echo "PASS selftest:closure-rs正例"
  else
    echo "FAIL selftest:closure-rs正例"; cat "$t/rs-good.log"; bad=$((bad + 1))
  fi

  new_rs_case(){ local root=$1
    mkdir -p "$root"
    cp -R "$rs_repo/." "$root/"
    repo_case="$root"
    case="$root/openspec/changes/closure-demo"
  }
  case="$t/case-rs-product-path"; new_rs_case "$case"; log="$t/rs-product-path.log"
  closure_drop "$case/acceptance/closure.tsv" 3.1
  closure_reject rs-product-path-no-go "产品叶缺账 3.1"
  case="$t/case-rs-entry-test"; new_rs_case "$case"; log="$t/rs-entry-test.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 3.1 entry_file crates/engine/tests/entry.rs
  closure_reject rs-entry-file-test "entry_file 指测试文件"
  case="$t/case-rs-symbol"; new_rs_case "$case"; log="$t/rs-symbol.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 3.1 entry_symbol MissingEntry
  closure_reject rs-missing-symbol "entry_symbol 未声明"
  case="$t/case-rs-e2e"; new_rs_case "$case"; log="$t/rs-e2e.log"
  replace_once "$repo_case/crates/engine/tests/entry.rs" '    let tier = open_tier();' '    let tier = helper_only();'
  closure_reject rs-e2e-no-entry-reference "e2e 未引用 entry_symbol"
  case="$t/case-rs-test-only"; new_rs_case "$case"; log="$t/rs-test-only.log"
  closure_field "$case/acceptance/closure.tsv" leaf_id 3.1 entry_symbol helper_only
  closure_reject rs-test-only-internal "entry_symbol 仅测试可达"

  # 仓外多根样例：entry 位于 CLOSURE_EXTRA_ROOTS 追加根
  local xr_main="$t/xmain" xr_good xr_ext="$t/xtree"
  xr_good="$xr_main/openspec/changes/closure-demo"
  mkdir -p "$xr_good/acceptance" "$xr_ext/crates/ext/src" "$xr_ext/crates/ext/tests"
  printf '%s\n' '- [ ] 4.1 接线 —— 写面：crates/ext/src/lib.rs 读入口 —— 验证：cargo test' > "$xr_good/tasks.md"
  cat > "$xr_ext/crates/ext/src/lib.rs" <<'RSEOF'
pub fn open_ext() -> u8 {
    0
}

pub fn invalidate_ext() {}

pub fn rebuild_ext() {}
RSEOF
  cat > "$xr_ext/crates/ext/tests/entry.rs" <<'RSEOF'
use ext::open_ext;

#[test]
fn test_ext_commit_recovery() {
    let _ = open_ext();
}

#[test]
fn test_ext_commit_failure() {
    let _ = open_ext();
}

#[test]
fn test_ext_reopen() {
    let _ = open_ext();
}
RSEOF
  { printf 'leaf_id\tentry_file\tentry_symbol\te2e_anchor\tfailure_anchor\tpost_disk\tpost_memory\tpost_retry\trecovery_anchor\tderived\n'
    printf '4.1\tcrates/ext/src/lib.rs\topen_ext\ttest_ext_commit_recovery\ttest_ext_commit_failure\t写失败不留半段\t失败释放全部资源\t重试与重开一致\ttest_ext_reopen\textIndex\n'
  } > "$xr_good/acceptance/closure.tsv"
  printf 'structure\tauthority\tinvalidated_by\trebuilt_by\tevidence_file\nextIndex\tjournal.kv\tinvalidate_ext\trebuild_ext\tcrates/ext/src/lib.rs\n' > "$xr_good/acceptance/derived.tsv"
  if CLOSURE_EXTRA_ROOTS="$xr_ext" closure "$xr_good" > "$t/xroot-good.log" 2>&1 && ! grep -q '^FAIL ' "$t/xroot-good.log"; then
    echo "PASS selftest:closure跨根正例"
  else
    echo "FAIL selftest:closure跨根正例"; cat "$t/xroot-good.log"; bad=$((bad + 1))
  fi
  if CLOSURE_EXTRA_ROOTS= closure "$xr_good" > "$t/xroot-absent.log" 2>&1; then
    echo "FAIL selftest:closure跨根负例未拦"; cat "$t/xroot-absent.log"; bad=$((bad + 1))
  elif grep -Fq -- "entry_file 缺失" "$t/xroot-absent.log"; then
    echo "PASS selftest:closure负例:xroot-absent"
  else
    echo "FAIL selftest:closure负例原因不符:xroot-absent"; cat "$t/xroot-absent.log"; bad=$((bad + 1))
  fi

  rm -rf "$t"
  return "$bad"
}

leaf(){ python3 "$(cd "$(dirname "$0")" && pwd)/leaf.py" "$@"; }

selftest_leaf(){ local t bad=0 L
  L="$(cd "$(dirname "$0")" && pwd)/leaf.py"
  t=$(mktemp -d "${TMPDIR:-/tmp}/vst-leaf.XXXXXX")
  local ch dom
  ch="$t/repo/openspec/changes/demo"
  dom="$ch/changes/01-dom"
  mkdir -p "$dom" "$t/repo"
  printf 'marker\n' > "$t/repo/marker.txt"
  printf '%s\n' '- [ ] 1.1 写 X —— 验证（非测试）：test -f marker.txt' '- [ ] 1.2 坏 Y —— 验证（非测试）：test -f absent.txt' '- [ ] 1.2a 后缀叶 —— 验证（非测试）：test -f marker.txt' '- [x] 1.3 手勾 Z —— 验证（非测试）：test -f marker.txt' > "$dom/tasks.md"
  if python3 "$L" done "$dom" 1.2 --cwd "$t/repo" > "$t/n.log" 2>&1; then echo "FAIL selftest:leaf 红叶被勾"; bad=$((bad + 1)); else echo "PASS selftest:leaf 红叶不勾"; fi
  grep -q '^- \[ \] 1.2 ' "$dom/tasks.md" && echo "PASS selftest:leaf 红叶行未改" || { echo "FAIL selftest:leaf 红叶行被改写"; bad=$((bad + 1)); }
  awk -F'\t' '$3=="1.2"&&$6=="1"' "$ch/acceptance/ledger.tsv" | grep -q . && echo "PASS selftest:leaf 红叶留 exit 1 凭据" || { echo "FAIL selftest:leaf 红叶凭据缺失"; bad=$((bad + 1)); }
  python3 "$L" done "$dom" 1.1 --cwd "$t/repo" > "$t/p.log" 2>&1 && echo "PASS selftest:leaf 绿叶勾选" || { echo "FAIL selftest:leaf 绿叶未勾"; cat "$t/p.log"; bad=$((bad + 1)); }
  grep -q '^- \[x\] 1.1 ' "$dom/tasks.md" && echo "PASS selftest:leaf 绿叶行已勾" || { echo "FAIL selftest:leaf 绿叶行未勾"; bad=$((bad + 1)); }
  awk -F'\t' '$2=="01-dom"&&$3=="1.1"&&$6=="0"' "$ch/acceptance/ledger.tsv" | grep -q . && echo "PASS selftest:leaf 绿叶凭据在档" || { echo "FAIL selftest:leaf 绿叶凭据缺失"; bad=$((bad + 1)); }
  python3 "$L" done "$dom" 1.2a --cwd "$t/repo" > "$t/s.log" 2>&1 && echo "PASS selftest:leaf 字母后缀叶可单独完成" || { echo "FAIL selftest:leaf 字母后缀叶未完成"; cat "$t/s.log"; bad=$((bad + 1)); }
  grep -q '^- \[x\] 1.2a ' "$dom/tasks.md" && grep -q '^- \[ \] 1.2 ' "$dom/tasks.md" && echo "PASS selftest:leaf 后缀叶不误勾同号叶" || { echo "FAIL selftest:leaf 后缀叶误伤同号叶"; bad=$((bad + 1)); }
  if python3 "$L" guard "$dom" > "$t/g.log" 2>&1; then echo "FAIL selftest:leaf 手勾未拦"; bad=$((bad + 1)); else grep -q '1.3' "$t/g.log" && echo "PASS selftest:leaf 手勾被拦" || { echo "FAIL selftest:leaf 拦截原因不符"; cat "$t/g.log"; bad=$((bad + 1)); }; fi
  python3 "$L" ready "$ch" > "$t/r.log" 2>&1; grep -q '1.2' "$t/r.log" && echo "PASS selftest:leaf 就绪表列未勾叶" || { echo "FAIL selftest:leaf 就绪表缺未勾叶"; cat "$t/r.log"; bad=$((bad + 1)); }
  rm -f "$ch/acceptance/ledger.tsv"
  python3 "$L" guard "$dom" > /dev/null 2>&1 && echo "PASS selftest:leaf 台账未启用不拦" || { echo "FAIL selftest:leaf 台账未启用误拦"; bad=$((bad + 1)); }
  rm -rf "$t"
  return "$bad"
}

selftest(){ local t st_bad=0
  local sd dlog
  sd="$(cd "$(dirname "$0")/.." && pwd)"
  dlog=$(mktemp)
  if (cd "$sd" && python3 -m unittest discover -s tests -p 'test_*.py') > "$dlog" 2>&1; then echo "PASS selftest:unittest发现式钩子"; else echo "FAIL selftest:unittest发现式钩子"; tail -n 12 "$dlog"; st_bad=$((st_bad + 1)); fi
  rm -f "$dlog"
  selftest_leaf || st_bad=$((st_bad + 1))
  t=$(mktemp -d "${TMPDIR:-/tmp}/vst.XXXXXX")
  local g="$t/good"
  mkdir -p "$g/specs/orchestration" "$g/changes/01-dom/specs/cap" "$g/scripts"
  printf 'package main\n\nfunc Run() {}\n' > "$g/scripts/main.go"
  printf 'P\n' > "$g/proposal.md"
  printf '### D2 子域表\n### D3 波次表\n### D4 合并规则\n### D5 三级验收\n' > "$g/design.md"
  { echo '<!-- 只编排；启动门：前置 change 归档；波次=汇报分组，解锁=依赖入 main -->'
    printf '%s\n' '```mermaid' 'graph TD' '```'
    echo '- [ ] F1 契约 diff —— 验证：git diff'
    echo '- [ ] 01 域 changes/01-dom/ —— 验证：validate.sh sub changes/01-dom'
  } > "$g/tasks.md"
  printf '#### Scenario: orchestration\n' > "$g/specs/orchestration/spec.md"
  printf '## 一、结论\n## 二、编排四问\n## 三、明细\n## 四、台账\n' > "$g/ORCHESTRATION.md"
  printf '## 边界与依赖\n依赖：接口常数 X\n被依赖方：域 B\n接口面：fn(a)->b\n禁止事项：改他域文件\n' > "$g/changes/01-dom/proposal.md"
  printf '技术要点\n' > "$g/changes/01-dom/design.md"
  echo '- [ ] 1.1 写 X —— 验证：go test -run TestXErr（正锚：TestX）；负锚：TestXErr；消费者锚：scripts/main.go#Run' > "$g/changes/01-dom/tasks.md"
  printf '#### Scenario: cap\n' > "$g/changes/01-dom/specs/cap/spec.md"

  FAIL=0; PASS=0; cmd_review "$g" > "$t/good.log" 2>&1
  if [ "$FAIL" -eq 0 ]; then echo "PASS selftest:正例(FAIL=0)"; else echo "FAIL selftest:正例"; cat "$t/good.log"; st_bad=$((st_bad + 1)); fi

  local b="$t/bad"
  cp -R "$g" "$b"
  replace_once "$b/changes/01-dom/proposal.md" '边界与依赖' 'X边界X'
  replace_once "$b/changes/01-dom/tasks.md" ' —— 验证：go test -run TestXErr（正锚：TestX）' ''
  replace_once "$b/ORCHESTRATION.md" $'## 三、明细\n' ''
  FAIL=0; PASS=0; cmd_review "$b" > "$t/bad.log" 2>&1
  if [ "$FAIL" -gt 0 ]; then echo "PASS selftest:反例(FAIL=$FAIL)"; else echo "FAIL selftest:反例未拦"; cat "$t/bad.log"; st_bad=$((st_bad + 1)); fi

  local pg="$t/repo/openspec/changes/pdemo"
  mkdir -p "$pg/acceptance/mutations" "$pg/acceptance/red" "$pg/specs/orchestration" "$t/repo/src" "$t/repo/tests"
  printf 'MAGIC\n' > "$t/repo/src/marker.txt"
  printf '### Requirement: Y [C2]\n' > "$pg/specs/orchestration/spec.md"
  cat > "$t/repo/tests/test_sample.py" <<'PYEOF'
import unittest
from pathlib import Path


class TestSample(unittest.TestCase):
    def test_magic(self):
        marker = Path(__file__).resolve().parent.parent / "src" / "marker.txt"
        self.assertEqual(marker.read_text().strip(), "MAGIC")


if __name__ == "__main__":
    unittest.main()
PYEOF
  printf '× test_magic\nAssertionError: was red first\n' > "$pg/acceptance/red/C2.log"
  printf -- '--- a/src/marker.txt\n+++ b/src/marker.txt\n@@ -1 +1 @@\n-MAGIC\n+MUTATED\n' > "$pg/acceptance/mutations/C2.diff"
  { printf 'id\tkind\tspec\tstate\tleaf\ttest\tcommand\tred_log\tmutation\trequire\tforbid\n'
    printf 'C2\tMUST\ts\tgreen\t-\ttest_magic\t%s\tacceptance/red/C2.log\tacceptance/mutations/C2.diff\tMAGIC\tNOPE\n' \
      'python3 -m unittest tests/test_sample.py -v'
  } > "$pg/acceptance/claims.tsv"
  if CLAIMS_SRC="$t/repo/src" python3 "$(cd "$(dirname "$0")" && pwd)/claims.py" "$pg" f > "$t/claims-py1.log" 2>&1; then echo "PASS selftest:claims Python正例(含变异击杀)"; else echo "FAIL selftest:claims Python正例"; cat "$t/claims-py1.log"; st_bad=$((st_bad + 1)); fi
  rm -f "$pg/acceptance/mutations/C2.diff"
  if CLAIMS_SRC="$t/repo/src" python3 "$(cd "$(dirname "$0")" && pwd)/claims.py" "$pg" f > "$t/claims-py2.log" 2>&1; then echo "FAIL selftest:claims 缺变异未拦"; cat "$t/claims-py2.log"; st_bad=$((st_bad + 1)); else echo "PASS selftest:claims负例(缺变异)"; fi

  local vc="$t/repo/openspec/changes/vdemo" verify_good
  local vr="$vc/acceptance/verification/round-1.md"
  mkdir -p "$vc/acceptance/verification"
  verify_good='# round-1
verifier: subagent-double（独立，≠实施者，只读）
scope: files A/B
inputs: design/specs/claims.tsv
not-given: 上轮报告与 Ω 假设均未提供
envelope: acceptance/verification/envelope-1.md sha256=93e76735ef1e1572887f8604cc15e2d5a9bcc57a8d2c13938ba0b76b84b3772f
commands:
- npx vitest run x -t y → exit 1
- validate.sh claims vdemo s5 → exit 0
frontier: 空
observations: 无
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行'
  envelope_good='# 审核包络 r1

- changed: validator
- invariants:
  - a 类型严格相等
  - b 覆盖矩阵完成
- exclusions: 无关模块
- probe-budget: 3
- stop: 两条不变量均有凭据

- a：类型检查逐字段相等
- b：覆盖矩阵逐项有 exit'
  printf '# round-0\nverifier: legacy（独立，≠实施者，只读）\nscope: legacy scope\ninputs: legacy inputs\nnot-given: legacy history\ncommands:\n- legacy command without exit\nfrontier: 非空\nverdict: 不放行\n' > "$vc/acceptance/verification/round-0.md"
  printf '%s\n' "$verify_good" > "$vr"
  printf '%s\n' "$envelope_good" > "$vc/acceptance/verification/envelope-1.md"
  if python3 "$(cd "$(dirname "$0")" && pwd)/verify.py" "$vc" f > "$t/verify1.log" 2>&1; then echo "PASS selftest:verify正例(包络文件，历史缺exit不阻断)"; else echo "FAIL selftest:verify正例"; cat "$t/verify1.log"; st_bad=$((st_bad + 1)); fi
  replace_once "$vr" '- npx vitest run x -t y → exit 1' '- npx vitest run x -t y'
  if python3 "$(cd "$(dirname "$0")" && pwd)/verify.py" "$vc" f > "$t/verify-missing-exit.log" 2>&1; then echo "FAIL selftest:verify末轮缺exit未拦"; cat "$t/verify-missing-exit.log"; st_bad=$((st_bad + 1)); else echo "PASS selftest:verify末轮缺exit"; fi
  printf '%s\n' "$verify_good" > "$vr"
  replace_once "$vr" 'verdict: 放行' 'verdict: 不放行'
  if python3 "$(cd "$(dirname "$0")" && pwd)/verify.py" "$vc" f > "$t/verify2.log" 2>&1; then echo "FAIL selftest:verify反例未拦"; cat "$t/verify2.log"; st_bad=$((st_bad + 1)); else echo "PASS selftest:verify反例"; fi
  printf '# round-1\nverifier: <subagent-type>（独立，≠实施者，只读）\nscope: <扫描范围>\ninputs: <契约源>\nnot-given: <历史>\ncommands:\n- <command> → exit <N>\nfrontier: 空\nverdict: 放行\n' > "$vr"
  if python3 "$(cd "$(dirname "$0")" && pwd)/verify.py" "$vc" f > "$t/verify3.log" 2>&1; then echo "FAIL selftest:verify占位符反例未拦"; cat "$t/verify3.log"; st_bad=$((st_bad + 1)); else echo "PASS selftest:verify占位符反例"; fi
  printf '%s\n' "$verify_good" > "$vr"
  replace_once "$vr" 'envelope: acceptance/verification/envelope-1.md' ''
  if python3 "$(cd "$(dirname "$0")" && pwd)/verify.py" "$vc" f > "$t/verify4.log" 2>&1; then echo "FAIL selftest:verify缺包络指针未拦"; cat "$t/verify4.log"; st_bad=$((st_bad + 1)); else echo "PASS selftest:verify缺包络指针"; fi
  printf '%s\n' "$verify_good" > "$vr"
  replace_once "$vc/acceptance/verification/envelope-1.md" '- b：覆盖矩阵逐项有 exit' ''
  if python3 "$(cd "$(dirname "$0")" && pwd)/verify.py" "$vc" f > "$t/verify7.log" 2>&1; then echo "FAIL selftest:verify不变量无凭据未拦"; cat "$t/verify7.log"; st_bad=$((st_bad + 1)); else echo "PASS selftest:verify不变量无凭据"; fi
  printf '%s\n' "$envelope_good" > "$vc/acceptance/verification/envelope-1.md"
  printf 'verdict: 放行\nconvergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed\nobservations: 无\nfrontier: 空\nenvelope: acceptance/verification/envelope-1.md sha256=93e76735ef1e1572887f8604cc15e2d5a9bcc57a8d2c13938ba0b76b84b3772f\nnot-given: 上轮报告\ninputs: design\nscope: files A/B\ncommands:\n- npx vitest run x -t y → exit 1\nverifier: subagent-double（独立，≠实施者，只读）\n' > "$vr"
  if python3 "$(cd "$(dirname "$0")" && pwd)/verify.py" "$vc" f > "$t/verify8.log" 2>&1; then echo "PASS selftest:verify字段乱序"; else echo "FAIL selftest:verify字段乱序被拦"; cat "$t/verify8.log"; st_bad=$((st_bad + 1)); fi
  printf '%s\n' "$verify_good" > "$vr"
  replace_once "$vr" 'observations: 无' 'observations: <观察项>'
  if python3 "$(cd "$(dirname "$0")" && pwd)/verify.py" "$vc" f > "$t/verify5.log" 2>&1; then echo "FAIL selftest:verify观察项占位符未拦"; cat "$t/verify5.log"; st_bad=$((st_bad + 1)); else echo "PASS selftest:verify观察项占位符"; fi
  printf '%s\n' "$verify_good" > "$vr"
  replace_once "$vr" 'convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed' 'convergence: envelope-covered=no;prior-root-causes=closed;frontier=empty;observations=disposed'
  if python3 "$(cd "$(dirname "$0")" && pwd)/verify.py" "$vc" f > "$t/verify6.log" 2>&1; then echo "FAIL selftest:verify未收敛反例未拦"; cat "$t/verify6.log"; st_bad=$((st_bad + 1)); else echo "PASS selftest:verify未收敛反例"; fi

  selftest_runtime_evidence || st_bad=$((st_bad + 1))
  selftest_closure || st_bad=$((st_bad + 1))
  if python3 - "$t" "$(cd "$(dirname "$0")" && pwd)" > "$t/osmp-js.log" 2>&1 <<'PYEOF'
import sys
from pathlib import Path

t_dir = Path(sys.argv[1]) / "osmp-js-repo"
sys.path.insert(0, sys.argv[2])
import osmp

(t_dir / "lib").mkdir(parents=True)
(t_dir / "server.mjs").write_text(
    'import { splitRuntime } from "./lib/history.mjs";\n'
    'async function handleChat() { return splitRuntime("ok"); }\n',
    encoding="utf-8",
)
(t_dir / "lib" / "history.mjs").write_text(
    'export const PROMPT_SAFE_MAX_BYTES = 32_768;\n'
    'export function splitRuntime(s) { return s; }\n',
    encoding="utf-8",
)
(t_dir / "lib" / "mcp-server.mjs").write_text("let control;\n", encoding="utf-8")

plan = {
    "architecture": {
        "strict_edges": True,
        "modules": [
            {"id": "server", "path_prefix": "server.mjs", "op": "modify", "ports": [{"name": "chat", "symbols": ["handleChat"], "op": "modify", "leaves": ["03#3.1"]}]},
            {"id": "history", "path_prefix": "lib/history.mjs", "op": "modify", "ports": [{"name": "proj", "symbols": ["splitRuntime", "PROMPT_SAFE_MAX_BYTES"], "op": "modify", "leaves": ["02#2.1"]}]},
            {"id": "mcp", "path_prefix": "lib/mcp-server.mjs", "op": "modify", "ports": [{"name": "ctrl", "symbols": ["control"], "op": "add", "leaves": ["01#1.2"]}]},
        ],
        "edges": [
            {"from": "server", "to": "history", "op": "modify", "leaves": ["02#2.1"]},
        ],
        "forbidden_edges": [
            {"from": "history", "to": "server", "reason": "no reverse"},
        ],
    }
}
ok_lines = []
assert osmp._check_forbidden_edges(t_dir, plan, ok_lines) == 0, ok_lines
assert osmp._check_architecture_refinement(t_dir, plan, {"01#1.2", "02#2.1", "03#3.1"}, ok_lines) == 0, ok_lines

(t_dir / "lib" / "history.mjs").write_text(
    'import "../server.mjs";\nimport "./mcp-server.mjs";\n',
    encoding="utf-8",
)
f_lines, r_lines = [], []
assert osmp._check_forbidden_edges(t_dir, plan, f_lines) >= 1, f_lines
assert osmp._check_architecture_refinement(t_dir, plan, {"01#1.2", "02#2.1", "03#3.1"}, r_lines) >= 3, r_lines
joined = "\n".join(f_lines + r_lines)
for tag in ("[osmp:触犯禁止依赖边]", "[osmp:未声明跨模块暗边]", "[osmp:端口符号未兑现]"):
    assert tag in joined, joined
PYEOF
  then
    echo "PASS selftest:osmp-js正反样例"
  else
    echo "FAIL selftest:osmp-js正反样例"; cat "$t/osmp-js.log"; st_bad=$((st_bad + 1))
  fi

  local st_fail=0
  [ "$st_bad" -ne 0 ] && st_fail=1
  rm -rf "$t"
  return "$st_fail"
}

TOP_USAGE="usage: validate.sh top|sub|orch|sub/orch|review <dir> | r-ids <file|dir> | claims|verify <change-dir> <s5|f> | wave|witness <change-dir> | comments <change-dir> [--root DIR] | antipattern <report|diagnose|coverage|retire|escalate> ... (R01-R43 覆盖/四要素诊断) | model <init|status|validate|inspect|drift|render|preview|diff|contribute|research|recover|review> ... [--root DIR] [--json] | osmp <step|sign|done|compile|view|status> <change-dir> ... (model <init|status|validate|inspect|drift|render|preview|diff|contribute|research|recover|review> ... [--root DIR] [--json] | osmp review <change-dir> [--no-browser] [--once] | sign <change-dir> --sha256 <hex> --ack <hex> | osmp feedback <change-dir> --feedback-json '<json>' | v3: probe|reopen|check-harness|synth|rule|fold | archify 一等硬依赖 | 6-Hash truth_envelope/VIEW_STALE) | constants <change-dir> | checkcov <rules.tsv> | closure <change-dir> | runtime-evidence <manifest.tsv> | leaf ready <change-dir>|done <domain-dir> <叶号> [--cwd DIR]|status <change-dir>|guard <domain-dir> | selftest | doctor"

case "${1:-}" in
  top|sub|orch|review)
    [ $# -ge 2 ] && [ -d "$2" ] || { echo "usage: validate.sh $1 <dir>"; exit 2; }
    "cmd_$1" "$2"
    ;;
  sub/orch)
    [ $# -ge 2 ] && [ -d "$2" ] || { echo "usage: validate.sh sub/orch <top-dir>"; exit 2; }
    cmd_sub_orch "$2"
    ;;
  r-ids)
    [ $# -ge 2 ] || { echo "usage: validate.sh r-ids <file|dir>"; exit 2; }
    cmd_rids "$2"
    ;;
  claims)
    [ $# -ge 2 ] && [ -d "$2" ] || { echo "usage: validate.sh claims <change-dir> <s5|f>"; exit 2; }
    python3 "$(cd "$(dirname "$0")" && pwd)/claims.py" "$2" "${3:-s5}"
    exit $?
    ;;
  wave)
    [ $# -ge 2 ] && [ -d "$2" ] || { echo "usage: validate.sh wave <change-dir>"; exit 2; }
    python3 "$(cd "$(dirname "$0")" && pwd)/wave.py" "$2"
    exit $?
    ;;
  verify)
    [ $# -ge 2 ] && [ -d "$2" ] || { echo "usage: validate.sh verify <change-dir> <s5|f>"; exit 2; }
    python3 "$(cd "$(dirname "$0")" && pwd)/verify.py" "$2" "${3:-s5}"
    exit $?
    ;;
  witness)
    [ $# -ge 2 ] && [ -d "$2" ] || { echo "usage: validate.sh witness <change-dir>"; exit 2; }
    python3 "$(cd "$(dirname "$0")" && pwd)/witness.py" "$2"
    exit $?
    ;;
  comments)
    [ $# -ge 2 ] && [ -d "$2" ] || { echo "usage: validate.sh comments <change-dir> [--root DIR]"; exit 2; }
    shift
    python3 "$(cd "$(dirname "$0")" && pwd)/comments.py" "$@"
    exit $?
    ;;
  antipattern|antipatterns)
    [ $# -ge 2 ] || { echo "usage: validate.sh antipattern <report|diagnose|coverage|retire|escalate> ... (R01-R43 覆盖/四要素诊断)"; exit 2; }
    shift
    python3 "$(cd "$(dirname "$0")" && pwd)/antipattern.py" "$@"
    exit $?
    ;;
  model)
    [ $# -ge 2 ] || { echo "usage: validate.sh model <init|status|validate|inspect|drift|render|preview|diff|contribute|research|recover|review> ... [--root DIR] [--json]"; exit 2; }
    python3 "$(cd "$(dirname "$0")" && pwd)/osmp.py" model "${@:2}"
    exit $?
    ;;
  osmp)
    [ $# -ge 2 ] || { echo "usage: validate.sh osmp <step|sign|done|compile|view|status> <change-dir> ... (model <init|status|validate|inspect|drift|render|preview|diff|contribute|research|recover|review> ... [--root DIR] [--json] | osmp review <change-dir> [--no-browser] [--once] | sign <change-dir> --sha256 <hex> --ack <hex> | osmp feedback <change-dir> --feedback-json '<json>' | v3: probe|reopen|check-harness|synth|rule|fold | archify 一等硬依赖 | 6-Hash truth_envelope/VIEW_STALE)"; exit 2; }
    shift
    python3 "$(cd "$(dirname "$0")" && pwd)/osmp.py" "$@"
    exit $?
    ;;
  constants)
    [ $# -ge 2 ] && [ -d "$2" ] || { echo "usage: validate.sh constants <change-dir>"; exit 2; }
    python3 "$(cd "$(dirname "$0")" && pwd)/constants.py" "$2"
    exit $?
    ;;
  checkcov)
    [ $# -ge 2 ] && [ -f "$2" ] || { echo "usage: validate.sh checkcov <rules.tsv>"; exit 2; }
    python3 "$(cd "$(dirname "$0")" && pwd)/checkcov.py" "$2"
    exit $?
    ;;
  closure)
    [ $# -ge 2 ] && [ -d "$2" ] || { echo "usage: validate.sh closure <change-dir>"; exit 2; }
    closure "$2"
    exit $?
    ;;
  leaf)
    [ $# -ge 2 ] || { echo "usage: validate.sh leaf ready <change-dir> | done <domain-dir> <叶号> [--cwd DIR] | status <change-dir> | guard <domain-dir>"; exit 2; }
    leaf "${@:2}"
    exit $?
    ;;
  runtime-evidence)
    [ $# -ge 2 ] && [ -f "$2" ] || { echo "usage: validate.sh runtime-evidence <manifest.tsv>"; exit 2; }
    runtime_evidence "$2"
    exit $?
    ;;
  doctor)
    python3 "$(cd "$(dirname "$0")" && pwd)/osmp.py" doctor "${@:2}"
    exit $?
    ;;
  selftest)
    selftest
    exit $?
    ;;
  -h|--help)
    echo "$TOP_USAGE"
    exit 0
    ;;
  *)
    echo "$TOP_USAGE"
    exit 2
    ;;
esac
[ "$FAIL" -eq 0 ] || exit 1
exit 0

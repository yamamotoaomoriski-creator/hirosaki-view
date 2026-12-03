#!/usr/bin/env python3
"""観測記録の門番。判定だけする。ファイルは書き換えない。
使い方:
  python scripts/check_observations.py            # observations/ 全件
  python scripts/check_observations.py a.md b.md  # 指定ファイルだけ
終了コード: 赤(ERROR)が1件でもあれば 1、なければ 0。

feed生成・監査も、ここの collect() を使う（対象と赤の判断を1か所にそろえるため）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontmatter import split_front_matter

REQUIRED = ["id", "date", "location", "title", "type", "observer", "direct_observation"]

# 暫定の対象外（観測記録ではない／残す理由が未確認）
EXCLUDE = {
    "observations/index.md",
    "observations/test-2026-11-15.md",
    "observations/2026/test-observation.md",
    "observations/2026-11-03-jules-operation-change.md",
}

def parse_keys(fm_lines):
    """トップレベルの key: value だけ拾う。値は前後の空白と引用符を外す。"""
    keys = {}
    for line in fm_lines:
        if not line or line[0] in " \t-":
            continue
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        keys[k.strip()] = v.strip().strip('"').strip("'").strip()
    return keys

def first_heading(body):
    for line in body.splitlines():
        s = line.strip()
        if s:
            return s if s.startswith("#") else None
    return None

def check(path):
    errors, warnings = [], []
    try:
        text = Path(path).read_text(encoding="utf-8")
    except Exception as e:
        return [f"ファイルを読めない: {e}"], warnings
    fm, body, state = split_front_matter(text)
    if state == "none":
        errors.append("front matterが先頭にない（1行目が---でない）")
        return errors, warnings
    if state == "unclosed":
        errors.append("front matterの閉じの---がない")
        return errors, warnings
    keys = parse_keys(fm)
    for k in REQUIRED:
        if k not in keys:
            errors.append(f"必須項目 {k} がない")
        elif keys[k] == "":          # false / 0 は空扱いしない
            errors.append(f"必須項目 {k} の値が空")
    stem = Path(path).stem
    if keys.get("id") and keys["id"] != f"hv-{stem}":
        errors.append(f"id が hv-{stem} と一致しない")   # 2026-12-03 赤に変更（暫定）
    h = first_heading(body)
    if h is None:
        warnings.append("本文の最初の見出しに # がない")
    elif h.startswith("##"):
        warnings.append("本文が ## から始まる（# タイトルなし）")
    return errors, warnings

def collect(root="."):
    """observations/ を全件判定する。feed生成・監査と共通。
    戻り値: dict(ok=[Path], red={相対パス: [理由]}, warn={相対パス: [理由]}, excluded=[相対パス])"""
    root = Path(root)
    res = {"ok": [], "red": {}, "warn": {}, "excluded": []}
    for p in sorted((root / "observations").rglob("*.md")):
        rel = p.relative_to(root).as_posix()
        if rel in EXCLUDE:
            res["excluded"].append(rel)
            continue
        errs, warns = check(p)
        if warns:
            res["warn"][rel] = warns
        if errs:
            res["red"][rel] = errs
        else:
            res["ok"].append(p)
    return res

def main(argv):
    if argv:
        red = 0
        for a in argv:
            errs, warns = check(a)
            for e in errs:
                print(f"ERROR   {a}: {e}")
            for w in warns:
                print(f"WARNING {a}: {w}")
            red += bool(errs)
        print(f"-- 赤 {red} 件")
        return 1 if red else 0
    res = collect(".")
    for rel, warns in res["warn"].items():
        for w in warns:
            print(f"WARNING {rel}: {w}")
    for rel, errs in res["red"].items():
        for e in errs:
            print(f"ERROR   {rel}: {e}")
    n = len(res["ok"]) + len(res["red"])
    print(f"-- 検査 {n} 本 / 赤 {len(res['red'])} 件 / 対象外 {len(res['excluded'])} 本")
    return 1 if res["red"] else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

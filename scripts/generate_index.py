#!/usr/bin/env python3
"""
Hirosaki View: observations/index.md 生成スクリプト（試作）

入口は generate_feed.collect_items()。門番（check_observations.collect）を通った
記録だけが対象で、feed と同じ対象外ルール・パーサーを共有する。除外ルールは複製しない。

- observations/ は読み取りだけ。
- 既定の出力先は tmp/index-preview.md。
- observations/ 配下への書き込みは拒否する。例外は observations/index.md で、
  --allow-production-index を付けたときだけ許す。
- 出力先が既にあるときは --overwrite がなければ書かない。
- エラーが1つでもあれば何も書かない（部分的なindexは作らない）。
- 出力に日時を入れない。同じ入力なら同じ出力になる（差分が出たときだけコミットできる）。

使い方:
  python scripts/generate_index.py
  python scripts/generate_index.py --output tmp/index-preview.md --overwrite
"""

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from generate_feed import collect_items  # noqa: E402

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NO_SERIES = "(series未設定)"


class Report:
    def __init__(self):
        self.errors = []
        self.warnings = []
        self._seen = set()

    def error(self, msg):
        self.errors.append(msg)

    def warn(self, msg):
        if msg not in self._seen:
            self._seen.add(msg)
            self.warnings.append(msg)


def check_output_path(out, repo_root, allow_prod):
    """書き込み先の安全確認。問題があれば理由の文字列、なければ None。"""
    obs = (repo_root / "observations").resolve()
    out = out.resolve()
    if out == obs / "index.md":
        if allow_prod:
            return None
        return "observations/index.md への書き込みには --allow-production-index が必要です"
    if out == obs or obs in out.parents:
        return "observations/ 配下には index.md 以外を書き込めません（観測記録を守るため）"
    return None


def write_summary(lines):
    """GitHub Actions の実行結果ページに表示する要約を書く（Actions 以外では何もしない）。"""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass


def label_of(mapping, kind, slug, report):
    labels = mapping.get(kind, {})
    if slug in labels:
        return labels[slug]
    report.warn(f"{kind} に未登録の値: {slug}（スラッグをそのまま表示します）")
    return slug


def cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def build_records(items, report):
    """collect_items() の items を、生成用の平らな記録に直す。問題があれば report.error。"""
    records = []
    ids = {}
    for it in items:
        fm = it["front_matter"]
        fname = it["filename"]
        if "locations" in fm:
            report.error(f"{fname}: locations: は未対応です（feedのパーサーは配列を読めません）")
            continue
        rid = fm.get("id", "")
        date = it["date_str"]
        location = fm.get("location", "")
        rtype = fm.get("type", "")
        missing = [k for k, v in (("id", rid), ("location", location), ("type", rtype)) if not v]
        if missing:
            report.error(f"{fname}: 必須項目がありません: {', '.join(missing)}")
            continue
        if not DATE_RE.match(date or ""):
            report.error(f"{fname}: 日付が YYYY-MM-DD ではありません: {date!r}")
            continue
        if rid in ids:
            report.error(f"{fname}: id が重複しています: {rid}（{ids[rid]} と同じ）")
            continue
        ids[rid] = fname
        series = fm.get("series", "")
        if not series:
            report.warn(f"{fname}: series がありません（{NO_SERIES} に入れます）")
        records.append({
            "id": rid,
            "date": date,
            "location": location,
            "type": rtype,
            "series": series or NO_SERIES,
            "title": it["title"],
            "filename": fname,
        })
    records.sort(key=lambda r: (r["date"], r["id"]))
    return records


def link(r):
    return f"[{r['title']}]({r['filename']})"


def render_series_section(records, mapping, report):
    by_series = {}
    for r in records:
        by_series.setdefault(r["series"], []).append(r)

    main, spots = [], []
    for s, recs in by_series.items():
        # 1件だけで series と location が同じ記録は「その他のスポット」にまとめる
        if s != NO_SERIES and len(recs) == 1 and recs[0]["location"] == s:
            spots.extend(recs)
        else:
            main.append((s, recs))
    main.sort(key=lambda x: (x[1][0]["date"], x[0]))

    lines = ["## 1. 観測シリーズ別インデックス", "", mapping["page"]["series_intro"], ""]
    series_meta = mapping.get("series", {})

    def entry(r):
        t = label_of(mapping, "type_labels", r["type"], report)
        return f"- **{r['date']}** ({t}): {link(r)}"

    for s, recs in main:
        meta = series_meta.get(s)
        if meta:
            heading = f"{meta['label']}（`{s}`）"
        elif s == NO_SERIES:
            heading = "series 未設定の記録"
        else:
            report.warn(f"series に未登録の値: {s}（スラッグをそのまま表示します）")
            heading = f"`{s}`"
        lines += [f"### {heading}"]
        if meta and meta.get("description"):
            lines += [meta["description"]]
        elif s == NO_SERIES:
            lines += ["front matter に series がない記録です（series は補完していません）。"]
        lines += [""] + [entry(r) for r in recs] + ["", "---", ""]

    if spots:
        sp = mapping["spots"]
        lines += [f"### {sp['label']}", sp["description"], ""]
        lines += [entry(r) for r in sorted(spots, key=lambda r: (r["date"], r["id"]))]
        lines += ["", "---", ""]
    return lines


def render_table(records, mapping, report):
    lines = [
        "## 2. 全観測記録の時系列一覧", "",
        "| 観測日時 | 観測ID | タイトル | 場所 | タイプ | 観測記録ファイル |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in records:
        loc = label_of(mapping, "location_labels", r["location"], report)
        typ = label_of(mapping, "type_labels", r["type"], report)
        lines.append(
            f"| {r['date']} | `{r['id']}` | {cell(r['title'])} | "
            f"{cell(loc)} (`{r['location']}`) | {cell(typ)} (`{r['type']}`) | "
            f"[{r['filename']}]({r['filename']}) |"
        )
    return lines + ["", "---", ""]


def render_areas(records, mapping, report):
    loc_to_area = {}
    for a in mapping["areas"]:
        for loc in a["locations"]:
            loc_to_area[loc] = a["label"]
    for r in records:
        if r["location"] not in loc_to_area:
            report.error(
                f"{r['filename']}: location '{r['location']}' がエリア対応表にありません"
                "（index-mapping.json の areas に追加してください）"
            )
    lines = ["## 3. 地点（エリア）別インデックス", ""]
    for a in mapping["areas"]:
        recs = [r for r in records if r["location"] in a["locations"]]
        if not recs:
            continue
        slugs = ", ".join(f"`{x}`" for x in a["locations"])
        lines.append(f"* **{a['label']}** ({slugs}):")
        for r in recs:
            lines.append(f"  * [{r['date']}: {r['title']}]({r['filename']})")
    return lines + ["", "---", ""]


def render_jsonld(records, mapping):
    d = mapping["dataset"]
    dates = [r["date"] for r in records]
    obj = {
        "@context": "https://schema.org",
        "@type": "Dataset",
        "name": d["name"],
        "description": d["description"],
        "url": d["url"],
        "sameAs": d["sameAs"],
        "keywords": d["keywords"],
        "license": d["license"],
        "creator": {"@type": "Organization", "name": d["creator_name"]},
        "spatialCoverage": {"@type": "Place", "name": d["spatial_coverage_name"]},
        "temporalCoverage": f"{min(dates)}/{max(dates)}",
    }
    body = json.dumps(obj, ensure_ascii=False, indent=2)
    return [
        "## 4. 機械可読メタデータ (Schema.org Dataset JSON-LD)", "",
        '<script type="application/ld+json">', body, "</script>", "",
    ]


def render_index(records, mapping, report):
    p = mapping["page"]
    dates = [r["date"] for r in records]
    lines = [
        "---",
        f"layout: {p['layout']}",
        f'title: "{p["title"]}"',
        f'description: "{p["description"]}"',
        "---",
        "",
        f"# {p['heading']}",
        "",
        f"> {p['source_of_truth_note']}",
        f"> {p['generated_note']}",
        "",
        f"観測記録数: {len(records)} 件 / 期間: {min(dates)} 〜 {max(dates)}",
        "",
        "---",
        "",
    ]
    lines += render_series_section(records, mapping, report)
    lines += render_table(records, mapping, report)
    lines += render_areas(records, mapping, report)
    lines += render_jsonld(records, mapping)
    lines += ["## 5. 関連ドキュメント"]
    lines += [f"- [{x['label']}]({x['path']})" for x in mapping["footer_links"]]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="observations/index.md の生成（試作）")
    ap.add_argument("--repo-root", default=str(SCRIPT_DIR.parent))
    ap.add_argument("--mapping", default=str(SCRIPT_DIR / "index-mapping.json"))
    ap.add_argument("--output", default="tmp/index-preview.md")
    ap.add_argument("--overwrite", action="store_true", help="既存の出力先を上書きする")
    ap.add_argument("--allow-production-index", action="store_true",
                    help="observations/index.md への書き込みを許可する")
    args = ap.parse_args()

    repo_root = Path(args.repo_root).resolve()
    out = Path(args.output)
    if not out.is_absolute():
        out = repo_root / out

    problem = check_output_path(out, repo_root, args.allow_production_index)
    if problem:
        print(f"::error::{problem}")
        return 2
    if out.exists() and not args.overwrite:
        print(f"::error::出力先が既にあります: {out}（上書きするなら --overwrite）")
        return 2

    try:
        with open(args.mapping, "r", encoding="utf-8") as f:
            mapping = json.load(f)
    except (OSError, ValueError) as e:
        print(f"::error::対応表を読めません: {e}")
        return 2

    items, info = collect_items(str(repo_root))
    report = Report()

    for rel, reasons in info["red"].items():
        for r in reasons:
            report.warn(f"{rel}: 門番で赤のため index から除外: {r}")
    for rel in info["subdir"]:
        report.warn(f"{rel}: サブフォルダのため index に載せていません（feedと同じ扱い）")

    records = build_records(items, report)
    if not records and not report.errors:
        report.error("対象の観測記録が0件です")

    text = ""
    if not report.errors:
        text = render_index(records, mapping, report)

    for w in report.warnings:
        print(f"::warning::{w}")
    if report.errors:
        for e in report.errors:
            print(f"::error::{e}")
        write_summary(["## index 生成: 中止", ""] + [f"- ❌ {e}" for e in report.errors]
                      + [f"- ⚠️ {w}" for w in report.warnings] + ["", "何も書き込んでいません。"])
        print(f"生成を中止しました（エラー {len(report.errors)} 件）。何も書き込んでいません。")
        return 1

    out.parent.mkdir(parents=True, exist_ok=True)
    # 固定名の一時ファイルは使わない。mkstemp は必ず新規ファイルを作る（既存ファイルやリンクを再利用しない）
    fd, tmp_name = tempfile.mkstemp(prefix=out.name + ".", suffix=".part", dir=str(out.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, out)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    counts = (f"採用 {len(records)} 件 / 門番赤 {len(info['red'])} 件 / "
              f"対象外 {len(info['excluded'])} 件 / サブフォルダ {len(info['subdir'])} 件")
    print(f"生成しました: {out}（{counts}）")
    write_summary(["## index 生成: 成功", "", f"- {counts}"] + [f"- ⚠️ {w}" for w in report.warnings])
    return 0


if __name__ == "__main__":
    sys.exit(main())

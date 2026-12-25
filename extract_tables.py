# -*- coding: utf-8 -*-
import json
import re
from pathlib import Path

import pymupdf

PDF = Path(r"C:\Users\PC\Downloads\12735120.pdf")
OUT = Path(__file__).with_name("tables.json")


def clean(text):
    if text is None:
        return ""
    text = str(text).replace("\n", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def compact(text):
    return re.sub(r"\s+", "", clean(text))


def is_number(text):
    try:
        float(str(text).replace(",", "").strip())
        return True
    except (TypeError, ValueError):
        return False


def to_num(text):
    text = str(text).replace(",", "").strip()
    if is_number(text):
        value = float(text)
        return int(value) if value.is_integer() else value
    return text


def main():
    doc = pymupdf.open(PDF)
    headings = []
    chunks = []

    for pno in range(9, len(doc)):
        page = doc[pno]
        # headings (large font) in reading order
        page_heads = []
        for block in page.get_text("dict")["blocks"]:
            if block["type"] != 0:
                continue
            for line in block["lines"]:
                text = "".join(s["text"] for s in line["spans"]).strip()
                if not text:
                    continue
                size = max(s["size"] for s in line["spans"])
                if size >= 13.5:
                    page_heads.append((block["bbox"][1], text))
        page_heads.sort(key=lambda item: item[0])

        for y, text in page_heads:
            headings.append((pno + 1, y, text))

        for ti, table in enumerate(page.find_tables().tables):
            rows = [[clean(c) for c in row] for row in table.extract()]
            rows = [row for row in rows if any(cell != "" for cell in row)]
            if not rows:
                continue

            header_end = None
            for i, row in enumerate(rows):
                if any(cell.strip() == "序号" for cell in row):
                    header_end = i
                    break
            if header_end is None:
                continue

            header = rows[: header_end + 1]
            rest = rows[header_end + 1 :]

            # Wage / cost-level / cost-mix tables have a second header row with percentages.
            if rest and any("%" in cell for cell in rest[0][2:]):
                header.append(rest[0])
                rest = rest[1:]
            header = [[compact(c) for c in row] for row in header]

            data = []
            for row in rest:
                cells = [compact(c) for c in row]
                if not any(cells):
                    continue
                index = cells[0] if cells else ""
                if not index.isdigit():
                    # fragment rows (page-break continuation of a long name) are kept for merging
                    data.append(cells)
                    continue
                data.append(cells)

            if not data:
                continue

            # title = most recent heading before this table's top edge
            title = ""
            for hp, hy, text in reversed(headings):
                if hp < pno + 1 or (hp == pno + 1 and hy < table.bbox[1]):
                    title = text
                    break

            chunks.append(
                {
                    "page": pno + 1,
                    "table_index": ti,
                    "title": title,
                    "y": round(table.bbox[1], 1),
                    "header": header,
                    "data": data,
                }
            )

    # Group chunks into logical tables using row-number continuity.
    logical = []
    for chunk in chunks:
        rows = [row for row in chunk["data"] if row and row[0].isdigit()]
        if not rows:
            continue
        first = int(rows[0][0])
        last = int(rows[-1][0])

        # Determine whether this chunk continues the previous logical table.
        continuation = False
        if logical:
            prev = logical[-1]
            prev_last = prev["rows"][-1]["i"]
            if first == prev_last + 1:
                continuation = True
            # A fragment row at the top of the chunk can precede the true continuation row.
            if chunk["data"] and not chunk["data"][0][0].isdigit() and rows and rows[0][0]:
                if int(rows[0][0]) == prev_last + 1:
                    continuation = True

        if not continuation:
            logical.append(
                {
                    "page": chunk["page"],
                    "title": chunk["title"],
                    "header": chunk["header"],
                    "rows": [],
                    "header_cols": max(len(r) for r in chunk["header"]),
                }
            )
        target = logical[-1]

        # Merge leading fragment row(s) into the previous data row.
        if chunk["data"] and not chunk["data"][0][0].isdigit():
            for row in chunk["data"]:
                if row[0].isdigit():
                    break
                if target["rows"]:
                    frag = row[1] if len(row) > 1 else ""
                    if frag:
                        target["rows"][-1]["name"] += frag

        for row in chunk["data"]:
            if not row[0].isdigit():
                continue
            idx = int(row[0])
            name = row[1] if len(row) > 1 else ""
            vals = row[2:]
            target["rows"].append({"i": idx, "name": name, "vals": [to_num(v) for v in vals]})

    # Classify tables by their position in the report (verified against the PDF).
    # 1-5: overall; 6-10: overall occupations; 11-13: industry summary;
    # 14 & the 15 "N.industry" tables: industry classes; the rest 15-55: industry majors;
    # 56-58: skills; 59: shortage; 60-63: strategic; 64-65: eldercare;
    # 66-68: cost by industry; 69-71: cost by enterprise size; 72-74: manufacturing; 75: mapping.
    out_tables = []
    industry_class_ids = {14, 24, 28, 31, 35, 38, 41, 43, 45, 46, 48, 50, 52, 53, 55}
    for idx, t in enumerate(logical, start=1):
        cols = t["header_cols"]
        unit = ""
        for row in t["header"]:
            joined = "".join(row)
            m = re.search(r"单位[：:]([^，, ]+)", joined)
            if m:
                unit = m.group(1)

        t["kind"] = "wage"
        if idx == 67 or idx == 70 or idx == 73:
            t["kind"] = "cost_mix"
        elif idx == 68 or idx == 71 or idx == 74:
            t["kind"] = "cost_eff"
        elif idx == 66 or idx == 69 or idx == 72:
            t["kind"] = "cost_level"
        elif idx == 75:
            t["kind"] = "mapping"

        raw = t["title"]
        kind = t["kind"]
        if kind == "mapping":
            t["group"] = "mapping"
            t["display_title"] = "部分职业的市场工种/岗位映射"
            t["unit"] = ""
        elif kind.startswith("cost_"):
            if idx <= 68:
                major, group = "行业门类与行业大类", "cost_industry"
            elif idx <= 71:
                major, group = "行业门类与企业规模", "cost_size"
            else:
                major, group = "制造业大类与企业规模", "cost_mfg"
            sub = {"cost_level": "人工成本水平", "cost_mix": "人工成本构成", "cost_eff": "人工成本效益"}[kind]
            t["group"] = group
            t["display_title"] = f"{major} · {sub}"
            t["unit"] = unit
        elif idx <= 5:
            t["group"] = "wage_overall"
            t["display_title"] = f"整体 · {raw}"
            t["unit"] = unit
        elif idx <= 10:
            t["group"] = "wage_overall_occ"
            t["display_title"] = f"整体 · 分职业细类 · {raw}"
            t["unit"] = unit
        elif idx <= 13:
            t["group"] = "wage_industry_summary"
            t["display_title"] = f"行业门类总表 · {raw}"
            t["unit"] = unit
        elif idx in industry_class_ids:
            t["group"] = "wage_industry"
            t["display_title"] = f"行业门类 · {raw}"
            t["unit"] = unit
        elif idx <= 55:
            t["group"] = "wage_industry_major"
            t["display_title"] = f"行业大类 · {raw}"
            t["unit"] = unit
        elif idx <= 58:
            t["group"] = "wage_skill"
            t["display_title"] = f"技能人才 · {raw}"
            t["unit"] = unit
        elif idx == 59:
            t["group"] = "wage_shortage"
            t["display_title"] = "技能人才引进紧缺职业目录"
            t["unit"] = unit
        elif idx <= 63:
            t["group"] = "wage_strategic"
            t["display_title"] = f"战略性新兴产业 · {raw}"
            t["unit"] = unit
        elif idx <= 65:
            t["group"] = "wage_eldercare"
            t["display_title"] = f"养老服务业机构 · {raw}"
            t["unit"] = unit
        out_tables.append(t)

    result = {
        "source": str(PDF),
        "total": len(out_tables),
        "tables": [
            {
                "id": f"t{i + 1:02d}",
                "page": t["page"],
                "kind": t["kind"],
                "group": t["group"],
                "title": t["display_title"],
                "raw_title": t["title"],
                "unit": t["unit"],
                "columns": t["header_cols"],
                "header": t["header"],
                "rows": t["rows"],
                "unit_note": (
                    "原表表头写“万元/人.年”，但数值量级为元；图表按元 ÷ 10000 展示为万元。"
                    if i + 1 == 72
                    else ""
                ),
            }
            for i, t in enumerate(out_tables)
        ],
    }

    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print("tables:", len(out_tables))
    for i, t in enumerate(out_tables):
        rows = t["rows"]
        print(
            f"{i+1:02d} p{t['page']:>2} {t['kind']:<10} {len(rows):>3} "
            f"{t['group']:<22} {t['display_title']} | {rows[0]['name']} -> {rows[-1]['name']}"
        )


if __name__ == "__main__":
    main()

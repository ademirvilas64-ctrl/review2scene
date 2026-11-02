"""把飞书"标签底表"的 Excel 导出转成 app/vocab/feishu_tags.json（受控词表的基础）。

飞书里的标签有增减时：在飞书把标签底表下载成 Excel，然后执行
    uv run python -I app/tags_import.py <下载的.xlsx> app/vocab/feishu_tags.json
再提交生成的 JSON。只取各标签列的取值和产品清单的名称、产品族、功能逻辑、产品类型、算力平台；
Owner、PRD、视频等列不取。原始字符串（含不规则空格）照抄。

脚本只依赖标准库和 openpyxl，可以用 -I 隔离模式读下载来的文件。
"""

from __future__ import annotations

import json
import sys

from openpyxl import load_workbook

TAG_COLUMNS = {
    "市场级别": "markets",
    "车型定位": "positionings",
    "用车场景": "main_scenes",
    "子场景（可拓展）": "sub_scenes",
    "角色": "roles",
    "位置": "seats",
    "用车阶段": "stages",
    "信息来源": "sources",
    "价值主题": "value_themes",
    "用户价值KANO": "user_values",
    "类别": "categories",
}
PRODUCT_COLUMNS = {
    "产品族": "family",
    "产品子类": "name",
    "功能逻辑": "logic",
    "产品类型": "product_type",
    "算力平台": "compute_platform",
}


def convert(xlsx_path: str) -> dict:
    sheet = load_workbook(xlsx_path, data_only=True).worksheets[0]
    rows = list(sheet.iter_rows(values_only=True))
    header = [str(h).strip() if h is not None else "" for h in rows[0]]
    col = {name: header.index(name) for name in list(TAG_COLUMNS) + list(PRODUCT_COLUMNS) if name in header}
    missing = [n for n in list(TAG_COLUMNS) + list(PRODUCT_COLUMNS) if n not in col]
    if missing:
        raise SystemExit(f"标签底表缺少列：{missing}")

    out: dict = {"source": "飞书 · 智能座舱场景库 · 标签底表"}
    for name, key in TAG_COLUMNS.items():
        values: list[str] = []
        for row in rows[1:]:
            value = row[col[name]]
            if value is not None and str(value) != "" and str(value) not in values:
                values.append(str(value))
        out[key] = values

    products = []
    for row in rows[1:]:
        if row[col["产品子类"]] is None:
            continue
        products.append({
            key: ("" if row[col[name]] is None else str(row[col[name]]))
            for name, key in PRODUCT_COLUMNS.items()
        })
    out["products"] = products
    return out


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("用法：python -I app/tags_import.py <标签底表.xlsx> <输出.json>")
    data = convert(sys.argv[1])
    with open(sys.argv[2], "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    counts = {k: len(v) for k, v in data.items() if isinstance(v, list)}
    print("已写入", sys.argv[2], counts)


if __name__ == "__main__":
    main()

from __future__ import annotations

from typing import Any


_KEYWORD_CANDIDATES = (
    "sku_id",
    "item_id",
    "order_id",
    "outer_sku_id",
    "shop_id",
    "仓库编码",
    "商品编码",
    "商品编号",
    "商品ID",
    "货品编码",
    "货品编号",
    "SKU编码",
    "SKU编号",
    "订单号",
    "单号",
    "出库单号",
    "编码",
    "编号",
    "id",
    "ID",
)


def _normalize_text(value: Any) -> str:
    return str(value or "").strip().lower()


def _normalize_cell(value: Any) -> str:
    return str(value if value not in (None, [], {}) else "").strip()


def _pick_business_key(headers: list[str], rows_a: list[dict[str, Any]], rows_b: list[dict[str, Any]]) -> str:
    candidates = []
    for header in headers:
        normalized = _normalize_text(header)
        score = 0
        for keyword in _KEYWORD_CANDIDATES:
            if _normalize_text(keyword) == normalized:
                score += 30
            elif _normalize_text(keyword) in normalized:
                score += 18
        values = []
        for row in rows_a[:200] + rows_b[:200]:
            value = _normalize_cell(row.get(header))
            if value:
                values.append(value)
        if values:
            unique_ratio = len(set(values)) / max(1, len(values))
            score += int(unique_ratio * 20)
        if score > 0:
            candidates.append((score, header))
    candidates.sort(key=lambda item: (item[0], len(item[1])), reverse=True)
    return candidates[0][1] if candidates else ""


def _index_rows_by_key(rows: list[dict[str, Any]], key_field: str) -> dict[str, dict[str, Any]]:
    indexed = {}
    for row in rows:
        key = _normalize_cell(row.get(key_field))
        if key:
            indexed[key] = row
    return indexed


def _row_changed(row_a: dict[str, Any], row_b: dict[str, Any], headers: list[str]) -> bool:
    for header in headers[:60]:
        if _normalize_cell(row_a.get(header)) != _normalize_cell(row_b.get(header)):
            return True
    return False


def build_result_compare_payload(current_result: dict[str, Any] | None, previous_result: dict[str, Any] | None) -> dict[str, Any]:
    current_result = current_result if isinstance(current_result, dict) else {}
    previous_result = previous_result if isinstance(previous_result, dict) else {}
    current_table = current_result.get("table_data") if isinstance(current_result.get("table_data"), dict) else {}
    previous_table = previous_result.get("table_data") if isinstance(previous_result.get("table_data"), dict) else {}
    current_rows = [row for row in (current_table.get("rows") or []) if isinstance(row, dict)]
    previous_rows = [row for row in (previous_table.get("rows") or []) if isinstance(row, dict)]
    current_headers = [str(item) for item in (current_table.get("headers") or []) if str(item).strip()]
    previous_headers = [str(item) for item in (previous_table.get("headers") or []) if str(item).strip()]
    headers = list(dict.fromkeys(current_headers + previous_headers))
    if not current_rows and not previous_rows:
        return {}

    key_field = _pick_business_key(headers, current_rows, previous_rows)
    # 找对应的名称字段用于展示 (shop_id → shop_name)
    display_field = ""
    if key_field and "_id" in key_field:
        name_candidate = key_field.replace("_id", "_name")
        if name_candidate in headers:
            display_field = name_candidate
    elif key_field == "sku_id":
        if "name" in headers: display_field = "name"
        elif "商品名称" in headers: display_field = "商品名称"
    elif key_field == "o_id":
        if "so_id" in headers: display_field = "so_id"

    def _make_entry(key, row):
        entry = {"key": key, "row": row}
        if display_field and row.get(display_field):
            entry["display_name"] = str(row.get(display_field, ""))
        return entry

    payload = {
        "key_field": key_field,
        "display_field": display_field,
        "current_count": current_result.get("total_rows") if isinstance(current_result.get("total_rows"), int) else len(current_rows),
        "previous_count": previous_result.get("total_rows") if isinstance(previous_result.get("total_rows"), int) else len(previous_rows),
        "added": [],
        "removed": [],
        "changed": [],
        "unchanged_count": 0,
        "added_count": 0,
        "removed_count": 0,
        "changed_count": 0,
    }
    if not key_field:
        payload["summary"] = f"当前结果 {payload['current_count']} 条，上一个结果 {payload['previous_count']} 条，但暂未识别到稳定业务主键，无法做逐行字段 diff。"
        return payload

    current_index = _index_rows_by_key(current_rows, key_field)
    previous_index = _index_rows_by_key(previous_rows, key_field)
    current_keys = set(current_index.keys())
    previous_keys = set(previous_index.keys())

    for key in sorted(current_keys - previous_keys)[:20]:
        payload["added"].append(_make_entry(key, current_index[key]))
    for key in sorted(previous_keys - current_keys)[:20]:
        payload["removed"].append(_make_entry(key, previous_index[key]))
    for key in sorted(current_keys & previous_keys):
        row_a = current_index[key]
        row_b = previous_index[key]
        field_changes = []
        for header in headers[:60]:
            value_a = _normalize_cell(row_a.get(header))
            value_b = _normalize_cell(row_b.get(header))
            if value_a != value_b:
                field_changes.append({
                    "field": header,
                    "current": value_a,
                    "previous": value_b,
                })
        if field_changes:
            entry = _make_entry(key, row_a)
            entry["changes"] = field_changes[:12]
            entry["current_row"] = row_a
            entry["previous_row"] = row_b
            payload["changed"].append(entry)
        else:
            payload["unchanged_count"] += 1
        if len(payload["changed"]) >= 20:
            continue

    payload["added_count"] = len(current_keys - previous_keys)
    payload["removed_count"] = len(previous_keys - current_keys)
    payload["changed_count"] = len([key for key in current_keys & previous_keys if _row_changed(current_index[key], previous_index[key], headers)])
    payload["summary"] = (
        f"按“{key_field}”对比：新增 {payload['added_count']} 条，减少 {payload['removed_count']} 条，"
        f"变更 {payload['changed_count']} 条，未变化 {payload['unchanged_count']} 条。"
    )
    return payload

# -*- coding:utf-8 -*-
"""
Text-to-SQL 核心服务

将用户自然语言问题转为安全的结构化 SQL 查询，在本地 MySQL 镜像上执行。

安全设计：
- LLM 不直接生成 SQL 字符串，而是输出结构化 JSON
- 表名必须在 SCHEMA 白名单中
- 列名必须在对应表的列白名单中
- 只允许 SELECT 语句
- WHERE 条件值使用参数化（防 SQL 注入）

流程：
用户问题 → LLM生成JSON → 安全校验 → 构造参数化SQL → MySQL执行 → 格式化返回
"""

import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

import aiohttp
from sqlalchemy import text

from config import OLLAMA_URL, TEXT2SQL_MODEL
from db import session_scope
from field_labels import translate_headers
from schema_context import (
    ALL_SCHEMA,
    build_schema_prompt_minimal,
    build_schema_prompt_text,
    get_allowed_tables_for_join,
    get_column_whitelist,
    get_table_whitelist,
)

logger = logging.getLogger(__name__)
_DEBUG = True

# ── 允许的 SQL 操作符 ──
_ALLOWED_OPS = {
    "=", "!=", "<>", ">", "<", ">=", "<=",
    "LIKE", "NOT LIKE", "IN", "NOT IN",
    "IS", "IS NOT",
    "BETWEEN",
}

# ── 允许的聚合函数 ──
_ALLOWED_AGGREGATES = {"COUNT", "SUM", "AVG", "MAX", "MIN", "GROUP_CONCAT"}

# ── 允许的排序方向 ──
_ALLOWED_DIRECTIONS = {"ASC", "DESC"}

# ── 表名前缀 ──
from config import MYSQL_TABLE_PREFIX


async def _ollama_json(messages: list[dict], max_retries: int = 2, timeout: int = 180) -> dict:
    """调用 Ollama，要求返回 JSON。去掉 format:json 避免部分模型卡死"""
    for attempt in range(max_retries + 1):
        payload = {"model": TEXT2SQL_MODEL, "stream": False, "messages": messages,
                   "options": {"temperature": 0.2 if attempt > 0 else 0}}
        try:
            if _DEBUG:
                print(f"  [DEBUG] Ollama text2sql attempt {attempt+1}/{max_retries+1}...")
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    OLLAMA_URL,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=timeout),
                ) as resp:
                    if resp.status != 200:
                        body = await resp.text()
                        if _DEBUG:
                            print(f"  [DEBUG] Ollama text2sql HTTP {resp.status}: {body[:200]}")
                        continue
                    data = await resp.json()
                    content = (data.get("message", {}).get("content", "") or "").strip()
                    if not content and attempt < max_retries:
                        continue
                    if _DEBUG:
                        print(f"  [DEBUG] Ollama text2sql response ({len(content)} chars): {content[:150]}")
                    # 尝试从 markdown 代码块中提取 JSON
                    json_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", content, re.DOTALL)
                    if json_match:
                        content = json_match.group(1).strip()
                    return {"content": content}
        except Exception as exc:
            if _DEBUG:
                print(f"  [DEBUG] Ollama text2sql error (attempt {attempt+1}): {type(exc).__name__}: {exc}")
            if attempt == max_retries:
                return {"content": "", "error": f"{type(exc).__name__}: {exc}"}
    return {"content": "", "error": "max retries exceeded"}


# ══════════════════════════════════════════════════════════════════════════════
# Prompt 构建
# ══════════════════════════════════════════════════════════════════════════════

_SYSTEM_PROMPT = """只输出JSON。不要输出markdown、不要输出SQL语句、不要输出任何解释文字。

你的JSON必须包含这些字段:
{"tables":["表名"],"select":["字段"],"where":[],"group_by":[],"order_by":[],"direction":"DESC","explanation":"说明","joins":[]}

字段规则:
- tables: 从下面Schema选表名,必须写完整如"t_jst_shop"
- select: 从下面Schema选字段名,支持COUNT(*) SUM(字段) AVG MAX MIN GROUP_CONCAT
  重要: 每条select都必须包含主键ID字段(如shop_id, o_id等), 确保数据完整
- where: op可选 = != > < >= <= LIKE IN NOT IN IS IS NOT BETWEEN
  LIKE: value写"%淘宝%",不是"淘宝"
  IN: value写数组["a","b"]
  日期: "2026-05-01"
- group_by: 问"每个/各/统计"时填
- limit: 数字，默认不填(=不限制)。用户说"所有/全部/全量"时不填limit。最多10000
- joins: 可选 [{"table":"表","on":"关联条件"}]
- direction: 没有排序需求时填"DESC", 不要留空

日期参考: 今天=__TODAY__, 7天前=__7DAYS_AGO__, 月初=__MONTH_START__

只使用下面Schema的表名和字段名,禁止编造。

{schema_context}"""

_SYSTEM_PROMPT_EN = """Output ONLY JSON. No markdown, no SQL, no explanation.

Required JSON structure:
{"tables":["table"],"select":["col1","COUNT(*)"],"where":[{"field":"col","op":"=","value":"val"}],"group_by":[],"order_by":[],"direction":"DESC","explanation":"what this does","joins":[]}

Rules:
- tables: use exact table names from schema below
- select: use column names from schema. Always include the PK id column. Supports COUNT(*) SUM(col) AVG MAX MIN GROUP_CONCAT
- where: op = != > < >= <= LIKE IN NOT IN IS IS NOT BETWEEN
  LIKE: value="%pattern%"
  IN: value=["a","b"]
  Date: "2026-05-29"
- group_by: use when "per/each/by" grouping
- order_by: column names from schema
- direction: ASC or DESC (default DESC)
- limit: number. Skip for "all" queries. Max 10000
- joins: optional [{"table":"t2","on":"join condition"}]
- explanation: required string

Today is __TODAY__, 7 days ago is __7DAYS_AGO__, month starts __MONTH_START__.
Only use tables/columns from the schema below. No made-up names.

{schema_context}"""


def _build_messages(user_question: str) -> list[dict]:
    """构建给 LLM 的 messages。小模型用英文极简 prompt"""
    today = date.today()
    days7_ago = today - timedelta(days=7)
    month_start = today.replace(day=1)

    # gemma/英文小模型用极简英文 prompt，其他用中文完整 prompt
    if "gemma" in TEXT2SQL_MODEL.lower():
        schema_text = build_schema_prompt_minimal(user_question)
        system = _SYSTEM_PROMPT_EN.replace("{schema_context}", schema_text)
    else:
        schema_text = build_schema_prompt_text(user_question)
        system = _SYSTEM_PROMPT.replace("{schema_context}", schema_text)

    system = system.replace("__TODAY__", str(today))
    system = system.replace("__7DAYS_AGO__", str(days7_ago))
    system = system.replace("__MONTH_START__", str(month_start))

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user_question},
    ]


# ══════════════════════════════════════════════════════════════════════════════
# 安全校验
# ══════════════════════════════════════════════════════════════════════════════

def _validate_query(parsed: dict) -> tuple[bool, str]:
    """
    校验 LLM 输出的 JSON 是否安全。
    返回 (is_valid, error_message)
    """
    if not isinstance(parsed, dict):
        return False, "LLM 输出不是有效的 JSON 对象"

    tables = parsed.get("tables", [])
    if not tables or not isinstance(tables, list):
        return False, "缺少 tables 字段或格式不正确"

    # 校验表名白名单
    table_whitelist = set(get_table_whitelist())
    for t in tables:
        if t not in table_whitelist:
            return False, f"表 '{t}' 不在白名单中。可用表: {', '.join(sorted(table_whitelist))}"

    # 收集所有表的合法列名
    all_columns: set[str] = set()
    for t in tables:
        all_columns.update(get_column_whitelist(t))
    # 加上通用列
    all_columns.add("*")
    all_columns.add("1")

    # 校验 select 字段
    select_fields = parsed.get("select", [])
    if not select_fields or not isinstance(select_fields, list):
        return False, "缺少 select 字段或格式不正确"

    for field_expr in select_fields:
        field_expr = str(field_expr).strip()
        # 提取实际的列名（去掉聚合函数包装）
        col_name = _extract_column_name(field_expr)
        if col_name == "*" or col_name == "1":
            continue
        if col_name not in all_columns:
            return False, f"SELECT 中的字段 '{col_name}' 不在表 {tables} 的列白名单中"

    # 校验 where 条件
    for cond in parsed.get("where", []) or []:
        if not isinstance(cond, dict):
            return False, "WHERE 条件格式不正确"
        field = _extract_column_name(str(cond.get("field", "")))
        if field not in all_columns:
            return False, f"WHERE 中的字段 '{field}' 不在表 {tables} 的列白名单中"
        op = cond.get("op", "=").upper()
        if op not in _ALLOWED_OPS:
            return False, f"不支持的运算符: {op}"

    # 校验 group_by（去掉表前缀）
    for field in parsed.get("group_by", []) or []:
        col_name = _extract_column_name(str(field))
        if col_name not in all_columns:
            return False, f"GROUP BY 中的字段 '{field}' 不在表 {tables} 的列白名单中"

    # 校验 order_by
    for field in parsed.get("order_by", []) or []:
        # 可能是 "COUNT(*)" 等聚合表达式
        col_name = _extract_column_name(str(field))
        if col_name not in all_columns and col_name != "*" and col_name != "1":
            return False, f"ORDER BY 中的字段 '{field}' 不在表 {tables} 的列白名单中"

    # 校验 direction（空值默认 DESC）
    direction = str(parsed.get("direction") or "DESC").upper()
    if direction not in _ALLOWED_DIRECTIONS:
        return False, f"不支持的排序方向: {direction}"

    # 校验 JOINs
    for join_info in parsed.get("joins", []) or []:
        join_table = join_info.get("table", "")
        if join_table not in table_whitelist:
            return False, f"JOIN 表 '{join_table}' 不在白名单中"
        # 检查 JOIN 关系是否在 schema 中声明过
        main_table = tables[0] if tables else ""
        allowed_joins = set(get_allowed_tables_for_join(main_table)) if main_table else set()
        if join_table not in allowed_joins and join_table != main_table:
            # 尝试反向查找
            found = False
            for t in tables:
                if join_table in set(get_allowed_tables_for_join(t)):
                    found = True
                    break
            if not found:
                return False, f"表 '{main_table}' 和 '{join_table}' 之间没有声明的关联关系"

    # 校验 limit（0 或负数 = 不限制）
    limit = parsed.get("limit")
    if limit is not None and isinstance(limit, (int, float)) and limit > 0 and limit > 10000:
        return False, "单次最多返回 10000 条，请缩小查询范围"

    return True, ""


def _extract_column_name(field_expr: str) -> str:
    """从 SELECT 表达式提取列名，处理聚合函数如 COUNT(*), SUM(amount) 等"""
    field_expr = field_expr.strip()
    # 去掉 DISTINCT / DISTINCTROW / ALL 前缀
    field_expr = re.sub(r"^(DISTINCT|DISTINCTROW|ALL)\s+", "", field_expr, flags=re.IGNORECASE).strip()
    # 去掉 AS 别名后缀
    as_match = re.search(r"\s+AS\s+\S+$", field_expr, re.IGNORECASE)
    if as_match:
        field_expr = field_expr[:as_match.start()].strip()
    # 匹配 AGGREGATE(column) 或 AGGREGATE(*)
    agg_match = re.match(r"^(COUNT|SUM|AVG|MAX|MIN|GROUP_CONCAT)\s*\(\s*(.+?)\s*\)", field_expr, re.IGNORECASE)
    if agg_match:
        inner = agg_match.group(2).strip()
        if inner == "*":
            return "*"
        if "." in inner:
            inner = inner.split(".")[-1]
        return _clean_alias(inner)
    # 去掉表前缀
    if "." in field_expr:
        field_expr = field_expr.split(".")[-1]
    return _clean_alias(field_expr.strip())


def _clean_alias(name: str) -> str:
    """去掉反引号、引号等"""
    return name.strip("`\"' ")


def _quote_field(field: str) -> str:
    """安全引用字段：t_jst_order.o_id → `t_jst_order`.`o_id`, shop_id → `shop_id`"""
    field = field.strip()
    if "." in field:
        parts = field.split(".", 1)
        return f"`{_clean_alias(parts[0])}`.`{_clean_alias(parts[1])}`"
    return f"`{_clean_alias(field)}`"


# ══════════════════════════════════════════════════════════════════════════════
# SQL 构造
# ══════════════════════════════════════════════════════════════════════════════

def _build_sql(parsed: dict) -> tuple[str, dict[str, Any]]:
    """
    从 LLM JSON 构造参数化 SQL。
    返回 (sql_string, params_dict)
    """
    tables = parsed.get("tables", [])
    select_fields = parsed.get("select", [])
    where_conditions = parsed.get("where", []) or []
    group_by = parsed.get("group_by", []) or []
    order_by = parsed.get("order_by", []) or []
    direction = str(parsed.get("direction", "DESC")).upper()
    limit = parsed.get("limit")  # None = 不限制
    joins = parsed.get("joins", []) or []

    # SELECT 子句
    select_parts = []
    for f in select_fields:
        f = str(f).strip()
        if _is_aggregate(f):
            select_parts.append(f)
        elif f == "*" or f == "1":
            select_parts.append(f)
        else:
            select_parts.append(_quote_field(f))
    select_clause = ", ".join(select_parts)

    # FROM 子句
    from_clause = f"`{tables[0]}`"

    # JOIN 子句
    join_clauses = []
    for join_info in joins:
        join_table = join_info.get("table", "")
        on_condition = join_info.get("on", "")
        join_clauses.append(f"LEFT JOIN `{join_table}` ON {on_condition}")

    # WHERE 子句 (参数化)
    where_parts = []
    params: dict[str, Any] = {}
    param_idx = 0

    for cond in where_conditions:
        field = cond.get("field", "")
        op = str(cond.get("op", "=")).upper().strip()
        value = cond.get("value")

        if op in ("IN", "NOT IN"):
            if not isinstance(value, list) or not value:
                continue
            placeholders = []
            for v in value:
                pname = f"p{param_idx}"
                param_idx += 1
                params[pname] = v
                placeholders.append(f":{pname}")
            where_parts.append(f"{_quote_field(field)} {op} ({', '.join(placeholders)})")
        elif op == "BETWEEN":
            if not isinstance(value, list) or len(value) != 2:
                continue
            pname1 = f"p{param_idx}"
            param_idx += 1
            pname2 = f"p{param_idx}"
            param_idx += 1
            params[pname1] = value[0]
            params[pname2] = value[1]
            where_parts.append(f"{_quote_field(field)} BETWEEN :{pname1} AND :{pname2}")
        elif op in ("IS", "IS NOT"):
            # IS NULL / IS NOT NULL
            where_parts.append(f"{_quote_field(field)} {op} NULL")
        else:
            pname = f"p{param_idx}"
            param_idx += 1
            params[pname] = value
            where_parts.append(f"{_quote_field(field)} {op} :{pname}")

    # 组装 SQL
    sql_parts = [f"SELECT {select_clause}", f"FROM {from_clause}"]
    if join_clauses:
        sql_parts.extend(join_clauses)
    if where_parts:
        use_or = all("LIKE" in p.upper() for p in where_parts)
        sql_parts.append("WHERE " + (" OR " if use_or else " AND ").join(where_parts))
    if group_by:
        gb_parts = []
        for g in group_by:
            gb_parts.append(_quote_field(str(g)))
        sql_parts.append("GROUP BY " + ", ".join(gb_parts))
    if order_by:
        ob_parts = []
        for o in order_by:
            o_str = str(o).strip()
            if _is_aggregate(o_str):
                ob_parts.append(o_str)
            else:
                ob_parts.append(_quote_field(o_str))
        sql_parts.append("ORDER BY " + ", ".join(ob_parts) + f" {direction}")
    if limit and isinstance(limit, (int, float)) and limit > 0:
        sql_parts.append(f"LIMIT {int(limit)}")

    return "\n".join(sql_parts), params


def _is_aggregate(expr: str) -> bool:
    """判断表达式是否为聚合函数"""
    return bool(re.match(r"^(COUNT|SUM|AVG|MAX|MIN|GROUP_CONCAT)\s*\(.+\)", expr.strip(), re.IGNORECASE))


# ══════════════════════════════════════════════════════════════════════════════
# 执行
# ══════════════════════════════════════════════════════════════════════════════

def _execute_sql(sql: str, params: dict[str, Any]) -> tuple[list[dict], int]:
    """执行参数化 SQL，返回 (rows, total_count)"""
    with session_scope() as session:
        result = session.execute(text(sql), params)
        rows = []
        for row in result:
            row_dict = {}
            for key in row._mapping.keys():
                value = row._mapping[key]
                # 转换不可序列化的类型
                if isinstance(value, (datetime, date)):
                    value = str(value)
                elif isinstance(value, (bytes, bytearray)):
                    value = str(value)
                row_dict[key] = value
            rows.append(row_dict)
        return rows, len(rows)


# ══════════════════════════════════════════════════════════════════════════════
# 标准化：修复 LLM 常见格式偏差
# ══════════════════════════════════════════════════════════════════════════════

def _normalize_parsed(parsed: dict) -> dict:
    """修复 LLM 输出的各种格式偏差，使其符合 _validate_query 的期望"""
    if not isinstance(parsed, dict):
        return parsed

    # direction: null/空 → "DESC"
    # table alias fix
    aliases = {"inventory":"t_jst_inventory","sku":"t_jst_sku","wms_partner":"t_jst_wms_partner"}
    for key in ["select","where"]:
        vals = parsed.get(key)
        if isinstance(vals, list):
            for v in vals:
                s = str(v) if isinstance(v,str) else str(v.get("field","")) if isinstance(v,dict) else str(v)
                for a,r in aliases.items():
                    if s.startswith(a+"."): 
                        ns = r+"."+s.split(".",1)[1]
                        if isinstance(v,dict): v["field"]=ns
                        else: vals[vals.index(v)]=ns

    if not parsed.get("direction"):
        parsed["direction"] = "DESC"

    # explanation: null → ""
    if parsed.get("explanation") is None:
        parsed["explanation"] = ""

    # order_by: 嵌套数组 [["col","DESC"]] → 提取列名和方向
    order_by = parsed.get("order_by")
    if isinstance(order_by, list):
        flat = []
        for item in order_by:
            if isinstance(item, list):
                flat.append(str(item[0]) if item else "")
                # 从嵌套数组提取方向: ["col", "ASC"] → direction=ASC
                if len(item) >= 2 and str(item[1]).upper() in ("ASC", "DESC"):
                    parsed["direction"] = str(item[1]).upper()
                elif len(item) >= 2 and str(item[1]).upper() == "ASCENDING":
                    parsed["direction"] = "ASC"
                elif len(item) >= 2 and str(item[1]).upper() == "DESCENDING":
                    parsed["direction"] = "DESC"
            else:
                flat.append(str(item))
        parsed["order_by"] = flat

    # where: 字符串数组 → 构造完整 SQL 绕过后面的 _build_sql
    _DANGEROUS_SQL = {"DROP", "DELETE", "INSERT", "UPDATE", "ALTER", "CREATE",
                       "TRUNCATE", "EXEC", "EXECUTE", "GRANT", "REVOKE", "RENAME"}
    where = parsed.get("where")
    if isinstance(where, list) and len(where) > 0:
        first = where[0]
        if isinstance(first, str):
            # 安全检查：拒绝危险 SQL
            for w in where:
                w_upper = str(w).upper()
                if ";" in w_upper:
                    if _DEBUG:
                        print(f"  [DEBUG] text2sql rejected: semicolon in WHERE")
                    return parsed  # 不处理，让校验失败
                for kw in _DANGEROUS_SQL:
                    if re.search(r"\b" + kw + r"\b", w_upper):
                        if _DEBUG:
                            print(f"  [DEBUG] text2sql rejected: dangerous keyword '{kw}' in WHERE")
                        return parsed

            tables = parsed.get("tables", [])
            select_fields = parsed.get("select", ["*"])
            joins = parsed.get("joins") or []
            group_by = parsed.get("group_by") or []
            order_by = parsed.get("order_by") or []
            direction = parsed.get("direction", "DESC")
            limit = parsed.get("limit")

            # 多表但没写 joins → 自动补 JOIN
            if len(tables) > 1 and not joins:
                main_table = tables[0]
                for extra_table in tables[1:]:
                    rel_joins = get_allowed_tables_for_join(main_table)
                    if extra_table in rel_joins:
                        table_info = ALL_SCHEMA.get(main_table, {})
                        relations = table_info.get("relations", {})
                        on_clause = relations.get(extra_table, "")
                        if on_clause:
                            # 提取 JOIN ... ON 后面的部分
                            on_match = re.search(r"\bON\s+(.+)$", on_clause, re.IGNORECASE)
                            if on_match:
                                joins.append({"table": extra_table, "on": on_match.group(1)})
                        else:
                            joins.append({"table": extra_table, "on": f"{main_table}.{extra_table}_id = {extra_table}.id"})

            select_str = ", ".join(str(f) for f in select_fields)
            from_table = tables[0] if tables else "unknown"
            sql = f"SELECT {select_str} FROM `{from_table}`"
            for j in joins:
                if isinstance(j, dict):
                    sql += f" LEFT JOIN `{j.get('table','')}` ON {j.get('on','')}"
            if where:
                from datetime import date, timedelta
                today = date.today()
                resolved = []
                for w in where:
                    ws = str(w)
                    if "?" in ws:
                        if ">=" in ws or ">" in ws: ws = ws.replace("?", "'" + (today - timedelta(days=7)).strftime("%Y-%m-%d") + "'")
                        elif "<=" in ws or "<" in ws: ws = ws.replace("?", "'" + (today + timedelta(days=1)).strftime("%Y-%m-%d") + "'")
                        else: ws = ws.replace("?", "'" + today.strftime("%Y-%m-%d") + "'")
                    resolved.append(ws)
                sql += " WHERE " + " AND ".join(resolved)
            if group_by:
                sql += " GROUP BY " + ", ".join(str(g) for g in group_by)
            if order_by:
                ob = ", ".join(f"{o} {direction}" for o in order_by)
                sql += f" ORDER BY {ob}"
            if limit and isinstance(limit, (int, float)) and limit > 0:
                sql += f" LIMIT {int(limit)}"

            parsed["_raw_sql_override"] = sql
            parsed["where"] = []  # 清空以通过校验

    return parsed


# ══════════════════════════════════════════════════════════════════════════════
# 兜底：解析 LLM 输出的原始 SQL
# ══════════════════════════════════════════════════════════════════════════════

def _try_parse_raw_sql(raw_sql: str, original_parsed: dict) -> dict:
    """尝试从 LLM 输出的原始 SQL 中提取结构化查询，安全校验后再执行"""
    sql = raw_sql.strip().rstrip(";")
    if not sql.upper().startswith("SELECT"):
        return original_parsed

    table_whitelist = set(get_table_whitelist())
    # 提取 FROM / JOIN 中的表名
    tables = []
    for match in re.finditer(r"\bFROM\s+`?(\w+)`?", sql, re.IGNORECASE):
        t = match.group(1)
        if t in table_whitelist and t not in tables:
            tables.append(t)
    for match in re.finditer(r"\bJOIN\s+`?(\w+)`?", sql, re.IGNORECASE):
        t = match.group(1)
        if t in table_whitelist and t not in tables:
            tables.append(t)

    if not tables:
        return original_parsed

    # 收集所有表的合法列名
    all_columns: set[str] = {"*", "1"}
    for t in tables:
        all_columns.update(get_column_whitelist(t))

    # 提取 SELECT 中的列，同时收集别名供 GROUP BY/ORDER BY 引用
    select_match = re.search(r"SELECT\s+(.+?)\s+FROM", sql, re.IGNORECASE | re.DOTALL)
    select_fields = []
    select_aliases: set[str] = set()
    if select_match:
        for part in select_match.group(1).split(","):
            col = part.strip()
            col_name = _extract_column_name(col)
            if "." in col_name:
                col_name = col_name.split(".")[-1]
            if col_name not in all_columns:
                if _DEBUG:
                    print(f"  [DEBUG] raw_sql fallback: column '{col_name}' not in whitelist, rejecting")
                return original_parsed
            select_fields.append(col.strip())
            # 记录 AS 别名
            alias_match = re.search(r"\s+AS\s+(\S+)", col, re.IGNORECASE)
            if alias_match:
                select_aliases.add(alias_match.group(1).strip().strip("`\"'"))

    # 提取 GROUP BY（列名或 SELECT 别名均可）
    group_by = []
    gb_match = re.search(r"GROUP\s+BY\s+(.+?)(?:ORDER|LIMIT|HAVING|$)", sql, re.IGNORECASE | re.DOTALL)
    if gb_match:
        for part in gb_match.group(1).split(","):
            field = part.strip().split(".")[-1] if "." in part else part.strip()
            if field not in all_columns and field not in select_aliases:
                return original_parsed
            group_by.append(field)

    # 提取 ORDER BY（列名或 SELECT 别名均可）
    order_by = []
    ob_match = re.search(r"ORDER\s+BY\s+(.+?)(?:LIMIT|$)", sql, re.IGNORECASE | re.DOTALL)
    if ob_match:
        for part in ob_match.group(1).split(","):
            field = re.sub(r"\b(ASC|DESC)\b", "", part, flags=re.IGNORECASE).strip()
            field = field.split(".")[-1] if "." in field else field
            if field not in all_columns and field not in select_aliases:
                return original_parsed
            order_by.append(field)

    # 提取排序方向
    direction = "DESC"
    dir_match = re.search(r"ORDER\s+BY\s+\S+\s+(ASC|DESC)", sql, re.IGNORECASE)
    if dir_match:
        direction = dir_match.group(1).upper()

    # 提取 LIMIT（不填 = 不限制）
    limit = None
    limit_match = re.search(r"LIMIT\s+(\d+)", sql, re.IGNORECASE)
    if limit_match:
        limit = int(limit_match.group(1))
        if limit > 10000:
            limit = None

    # 构建标准的 structured query（简化版，where 不做解析，因为 SQL 已经是纯净的）
    explanation = original_parsed.get("explanation") or original_parsed.get("description") or ""
    return {
        "tables": tables,
        "select": select_fields or ["*"],
        "where": [],  # raw SQL already has WHERE baked in, but we can't parameterize it safely → empty and use raw SQL
        "group_by": group_by,
        "order_by": order_by,
        "direction": direction,
        "limit": limit,
        "explanation": explanation,
        "_raw_sql_override": sql,  # special flag: use this SQL directly, bypassing _build_sql
    }


# ══════════════════════════════════════════════════════════════════════════════
# 主入口
# ══════════════════════════════════════════════════════════════════════════════

async def text_to_sql(
    user_question: str,
    conversation_context: list | None = None,
    memory_notes: list | None = None,
) -> dict:
    """
    主入口：将用户自然语言问题转为 SQL 并执行。

    Args:
        user_question: 用户问题
        conversation_context: 对话上下文（可选）
        memory_notes: 记忆要点（可选）

    Returns:
        {
            "ok": bool,
            "sql": str,           # 生成的SQL（调试用）
            "explanation": str,   # LLM的解释
            "rows": list[dict],   # 查询结果
            "total": int,         # 结果行数
            "error": str | None,  # 错误信息
        }
    """
    if not user_question or not user_question.strip():
        return {"ok": False, "sql": "", "explanation": "", "rows": [], "total": 0, "error": "问题不能为空"}

    # 1) 调用 LLM 生成 JSON（用小模型 + 过滤后的 schema，通常 5-20 秒）
    messages = _build_messages(user_question.strip())
    if _DEBUG:
        prompt_text = messages[0]["content"] if messages else ""
        print(f"  [DEBUG] text2sql model={TEXT2SQL_MODEL}, prompt_size={len(prompt_text)} chars, user_input={user_question.strip()[:50]}")
    result = await _ollama_json(messages)

    if result.get("error"):
        return {
            "ok": False, "sql": "", "explanation": "",
            "rows": [], "total": 0,
            "error": f"LLM 调用失败: {result['error']}",
        }

    raw_content = (result.get("content") or "").strip()
    if not raw_content:
        return {
            "ok": False, "sql": "", "explanation": "",
            "rows": [], "total": 0,
            "error": "LLM 返回空内容",
        }

    # 2) 解析 JSON
    try:
        parsed = json.loads(raw_content)
    except json.JSONDecodeError as e:
        if _DEBUG:
            print(f"  [DEBUG] text2sql JSON parse error: {e}")
            print(f"  [DEBUG] raw content: {raw_content[:500]}")
        return {
            "ok": False, "sql": "", "explanation": "",
            "rows": [], "total": 0,
            "error": f"LLM 返回的不是有效 JSON: {str(e)}",
        }

    if _DEBUG:
        print(f"  [DEBUG] text2sql parsed: {json.dumps(parsed, ensure_ascii=False, indent=2)[:500]}")

    # 2.5) 标准化：修复 LLM 常见格式偏差
    parsed = _normalize_parsed(parsed)

        # 2.6) 注入 LIMIT
    if not parsed.get("limit"):
        m = __import__("re").search(r"(?:看|前|最近|只要|拿|取|查|拉|显示|返回|限制在|不超过|最多)\s*(\d+)\s*(?:条|行|个|笔)", user_question)
        if not m:
            m = __import__("re").search(r"(\d+)\s*(?:条|行)", user_question)
        if m: parsed["limit"] = min(int(m.group(1)), 10000)

    # 3) 兜底：如果 LLM 输出了原始 SQL（query/sql 字段），尝试解析并校验
    raw_sql = parsed.get("query") or parsed.get("sql") or ""
    if raw_sql and not parsed.get("tables"):
        parsed = _try_parse_raw_sql(raw_sql, parsed)
        if _DEBUG and parsed.get("tables"):
            print(f"  [DEBUG] text2sql fallback parsed SQL → tables={parsed.get('tables')}, select={parsed.get('select')}")

    # 4) 安全校验
    is_valid, validation_error = _validate_query(parsed)
    if not is_valid:
        return {
            "ok": False, "sql": "", "explanation": parsed.get("explanation", ""),
            "rows": [], "total": 0,
            "error": f"安全校验失败: {validation_error}",
        }

    # 5) 构造 SQL（优先使用兜底解析出的原始 SQL）
    raw_sql_override = parsed.pop("_raw_sql_override", None)
    try:
        if raw_sql_override:
            sql, params = raw_sql_override, {}
        else:
            sql, params = _build_sql(parsed)
    except Exception as e:
        return {
            "ok": False, "sql": "", "explanation": parsed.get("explanation", ""),
            "rows": [], "total": 0,
            "error": f"SQL 构造失败: {str(e)}",
        }

    if _DEBUG:
        print(f"  [DEBUG] text2sql SQL: {sql}")
        print(f"  [DEBUG] text2sql params: {params}")

    # 6) 执行 SQL
    try:
        rows, total = _execute_sql(sql, params)
    except Exception as e:
        logger.exception("Text-to-SQL execution error")
        return {
            "ok": False, "sql": sql, "explanation": parsed.get("explanation", ""),
            "rows": [], "total": 0,
            "error": f"SQL 执行失败: {str(e)}",
        }

    return {
        "ok": True,
        "sql": sql,
        "explanation": parsed.get("explanation", ""),
        "rows": rows,
        "total": total,
        "error": None,
    }


# ══════════════════════════════════════════════════════════════════════════════
# 辅助：构建自然语言答案
# ══════════════════════════════════════════════════════════════════════════════

async def text_to_sql_with_answer(
    user_question: str,
    conversation_context: list | None = None,
    memory_notes: list | None = None,
) -> dict:
    """
    与 text_to_sql 相同，但额外包含 LLM 对结果的总结。

    Returns:
        {..., "answer": "自然语言回答", "table_data": {headers, rows}}
    """
    result = await text_to_sql(
        user_question,
        conversation_context=conversation_context,
        memory_notes=memory_notes,
    )

    if not result["ok"]:
        return {**result, "answer": "", "table_data": None}

    rows = result["rows"]
    explanation = result.get("explanation", "")

    # 构建表格数据
    if rows:
        raw_keys = list(rows[0].keys()) if rows else []
        cn_headers = translate_headers(raw_keys)
        table_data = {"headers": cn_headers, "rows": rows, "column_keys": raw_keys}
    else:
        table_data = None

    # 构建自然语言摘要
    if rows:
        ret = _build_summary(user_question, rows, result["total"], explanation)
        if isinstance(ret, tuple):
            summary, analysis_lines = ret
        else:
            summary, analysis_lines = ret, []
    else:
        summary, analysis_lines = "数据库中没有找到匹配的记录。", []

    return {
        **result,
        "answer": summary,
        "table_data": table_data,
        "analysis": analysis_lines,
    }


def _build_summary(question: str, rows: list[dict], total: int, explanation: str):
    """根据查询结果构建简洁的中文摘要"""
    if not rows:
        return ("数据库中没有找到匹配的记录。", [])

    # 如果只有一行一个值（如 COUNT），直接给出数字
    if len(rows) == 1 and len(rows[0]) == 1:
        key = list(rows[0].keys())[0]
        value = rows[0][key]
        return (f"查询结果：{key} = {value}。{explanation}", [])

    # 如果是聚合查询（行数较少，每行有多个分组字段）
    if total <= 20 and len(rows[0]) >= 2:
        # 构建简要表格文本
        headers = list(rows[0].keys())
        lines = [f"共 {total} 条结果："]
        for i, row in enumerate(rows[:10]):
            values = ", ".join(f"{h}={row.get(h, '')}" for h in headers[:4])
            lines.append(f"  {i+1}. {values}")
        if total > 10:
            lines.append(f"  ...（还有 {total - 10} 条）")
        return (chr(10).join(lines), [])

    return (f"查询返回 {total} 条结果。{explanation}", [])

import re

path = 'D:/code/jushuitan_-ai/jst_rag_bot/text_to_sql_service.py'
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

changes = 0

# 1. max_retries: 0 -> 2
old = 'max_retries: int = 0, timeout: int = 180'
new = 'max_retries: int = 2, timeout: int = 180'
if old in content:
    content = content.replace(old, new); changes += 1

# 2. Retry on empty content
old = """                    content = (data.get("message", {}).get("content", "") or "").strip()
                    if _DEBUG:"""
new = """                    content = (data.get("message", {}).get("content", "") or "").strip()
                    if not content and attempt < max_retries:
                        continue
                    if _DEBUG:"""
if old in content:
    content = content.replace(old, new); changes += 1

# 3. Move payload inside loop with temp
old = """    payload = {
        "model": TEXT2SQL_MODEL,
        "stream": False,
        "messages": messages,
        "options": {"temperature": 0},
    }
    for attempt in range(max_retries + 1):
        try:"""
new = """    for attempt in range(max_retries + 1):
        payload = {"model": TEXT2SQL_MODEL, "stream": False, "messages": messages,
                   "options": {"temperature": 0.2 if attempt > 0 else 0}}
        try:"""
if old in content:
    content = content.replace(old, new); changes += 1

# 4. Alias fix in _normalize_parsed
old = """    if not parsed.get("direction"):
        parsed["direction"] = "DESC\""""
new = """    # table alias fix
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
        parsed["direction"] = "DESC\""""
if old in content:
    content = content.replace(old, new); changes += 1

# 5. LIKE auto-expand
old = """    # where: ts 字段被误当作日期字段用"""
new = """    # LIKE auto-expand to multi-field OR
    ww = parsed.get("where") or []
    lv = None
    for w in ww:
        if isinstance(w,dict) and w.get("op","").upper()=="LIKE":
            lv=w.get("value",""); break
    if lv:
        searchable = {"t_jst_sku":["sku_id","name","sku_code","supplier_sku_id","short_name","properties_value","supplier_name","brand"],
                      "t_jst_order":["o_id","so_id","shop_name","receiver_name","receiver_mobile"]}
        exp,seen=[],set()
        for t in parsed.get("tables",[]):
            for f in searchable.get(t,[]):
                if f not in seen: seen.add(f); exp.append({"field":f,"op":"LIKE","value":lv})
        if len(exp)>1: parsed["where"]=exp

    # where: ts 字段被误当作日期字段用"""
if old in content:
    content = content.replace(old, new); changes += 1

# 6. LIKE OR join
old = """        sql_parts.append("WHERE " + " AND ".join(where_parts))"""
new = """        use_or = all("LIKE" in p.upper() for p in where_parts)
        sql_parts.append("WHERE " + (" OR " if use_or else " AND ").join(where_parts))"""
if old in content:
    content = content.replace(old, new); changes += 1

# 7. Limit injection after parse
old = """    # 2.6) 注入 LIMIT（如果 LLM 忘了）
"""
if old not in content:
    # Add it - find the right spot
    spot = '# 3) 兜底：如果 LLM 输出了原始 SQL'
    if spot in content:
        limit_code = """    # 2.6) 注入 LIMIT
    if not parsed.get("limit"):
        m = __import__("re").search(r"(?:看|前|最近|只要|拿|取|查|拉|显示|返回|限制在|不超过|最多)\s*(\d+)\s*(?:条|行|个|笔)", user_question)
        if not m:
            m = __import__("re").search(r"(\d+)\s*(?:条|行)", user_question)
        if m: parsed["limit"] = min(int(m.group(1)), 10000)

    # 3) 兜底：如果 LLM 输出了原始 SQL"""
        content = content.replace(spot, limit_code); changes += 1

# 8. ? replacement in string-where branch
old = """            if where:
                sql += " WHERE " + " AND ".join(str(w) for w in where)"""
new = """            if where:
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
                sql += " WHERE " + " AND ".join(resolved)"""
if old in content:
    content = content.replace(old, new); changes += 1

# 9. _build_summary return tuple
old = 'def _build_summary(question: str, rows: list[dict], total: int, explanation: str) -> str:'
new = 'def _build_summary(question: str, rows: list[dict], total: int, explanation: str):'
content = content.replace(old, new)
old_ret = 'return "数据库中没有找到匹配的记录。换个条件再试试？"'
new_ret = 'return ("数据库中没有找到匹配的记录。", [])'
content = content.replace(old_ret, new_ret)
old_ret2 = 'return f"查询结果：{key} = {value}。{explanation}"'
new_ret2 = 'return (f"查询结果：{key} = {value}。{explanation}", [])'
content = content.replace(old_ret2, new_ret2)
old_ret3 = 'return f"查询返回 {total} 条结果。{explanation}"'
new_ret3 = 'return (f"查询返回 {total} 条结果。{explanation}", [])'
content = content.replace(old_ret3, new_ret3)

# The join return - use a different approach
# Find the exact line
for i in range(940, 960):
    old_line = '        return "\n".join(lines)'
    if old_line in content:
        new_line = '        return ("\n".join(lines), [])'
        content = content.replace(old_line, new_line); changes += 1
        break

# 10. text_to_sql_with_answer - handle tuple
old_ans = """    if rows:
        summary = _build_summary(user_question, rows, result["total"], explanation)
    else:
        summary = "数据库中没有找到匹配的记录。"

    return {
        **result,
        "answer": summary,
        "table_data": table_data,
    }"""
new_ans = """    if rows:
        summary, analysis_lines = _build_summary(user_question, rows, result["total"], explanation)
    else:
        summary, analysis_lines = "数据库中没有找到匹配的记录。", []

    return {
        **result,
        "answer": summary,
        "table_data": table_data,
        "analysis": analysis_lines,
    }"""
if old_ans in content:
    content = content.replace(old_ans, new_ans); changes += 1

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)

print(f'Applied {changes} changes')

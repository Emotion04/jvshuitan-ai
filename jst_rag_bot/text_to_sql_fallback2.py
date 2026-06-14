def _fallback_fuzzy(text):
    import re
    m = re.search(r"["']([^"']{2,20})["']", text)
    if m: return _make_fallback_result(m.group(1).strip())
    m = re.search(r"(?:叫|是|名)\s*([一-鿿\w]{2,6})", text)
    if m:
        kw = m.group(1).strip()
        if kw not in ("什么","怎么","多少"): return _make_fallback_result(kw)
    for m in re.finditer(r"([一-鿿]{2,4})", text):
        kw = m.group(1)
        skip = {"最近","看看","有没有","是不是","查询","帮我","我要","告诉","多少","怎么","什么","几天","今天","日期","订单","商品","库存","里面","信息","数据","显示","返回","七天","三天"}
        if kw not in skip: return _make_fallback_result(kw)
    return None
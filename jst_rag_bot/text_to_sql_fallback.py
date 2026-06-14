def _fallback_fuzzy(text):
    import re
    m = re.search(r"""["']([^"']{2,20})["']""", text)
    if m:
        return _make_fallback_result(m.group(1).strip())
    m = re.search(r'(?:叫|是|名为|为)\\s*([一-鿿\\w]{2,10})', text)
    if m:
        kw = m.group(1).strip()
        if kw not in ("什么","怎么","为什么"):
            return _make_fallback_result(kw)
    words = re.findall(r'[一-鿿\\w]{2,8}', text)
    skip = {"最近","看看","有没有","是不是","查询","帮我","我要","告诉","多少","怎么","什么","几天","几号","今天","日期","订单","商品","库存","里面","信息","数据","显示","返回"}
    for w in words:
        if w not in skip:
            return _make_fallback_result(w)
    return None

def _make_fallback_result(kw):
    s = "SELECT 'sku' AS t,sku_id,name,properties_value,sale_price FROM t_jst_sku WHERE sku_id LIKE :kw OR name LIKE :kw LIMIT 10"
    s += " UNION ALL SELECT 'shop',CAST(shop_id AS CHAR),shop_name,shop_site FROM t_jst_shop WHERE shop_name LIKE :kw LIMIT 10"
    s += " UNION ALL SELECT 'order',CAST(o_id AS CHAR),so_id,shop_name,receiver_name,status,order_date FROM t_jst_order WHERE CAST(o_id AS CHAR) LIKE :kw OR so_id LIKE :kw OR receiver_name LIKE :kw OR receiver_mobile LIKE :kw OR shop_name LIKE :kw LIMIT 10"
    return {"sql": s, "params": {"kw": "%" + kw + "%"}, "tables": ["t_jst_sku","t_jst_shop","t_jst_order"], "explanation": "fallback: " + kw}
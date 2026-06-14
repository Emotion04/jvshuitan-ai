def _normalize_parsed(parsed: dict) -> dict:
    if not isinstance(parsed, dict):
        return parsed

    if not parsed.get('direction'):
        parsed['direction'] = 'DESC'
    if parsed.get('explanation') is None:
        parsed['explanation'] = ''

    # order_by flatten
    order_by = parsed.get('order_by')
    if isinstance(order_by, list):
        flat = []
        for item in order_by:
            if isinstance(item, list):
                flat.append(str(item[0]) if item else '')
                if len(item) >= 2 and str(item[1]).upper() in ('ASC', 'DESC'):
                    parsed['direction'] = str(item[1]).upper()
            else:
                flat.append(str(item))
        parsed['order_by'] = flat

    # where: ? and ts fixes
    where_raw = parsed.get('where') or []
    for w in where_raw:
        if isinstance(w, dict):
            val = w.get('value')
            if val == '?' or val == '':
                field = str(w.get('field', '')).lower()
                w['value'] = '2020-01-01' if ('date' in field or 'time' in field) else '0'
    for w in where_raw:
        if isinstance(w, dict) and str(w.get('field', '')).strip().lower() == 'ts':
            val = str(w.get('value', ''))
            if val and ('-' in val or ':' in val):
                w['field'] = 'modified'

    # alias fix: inventory.id -> t_jst_inventory.id
    alias_map = {'inventory': 't_jst_inventory', 'sku': 't_jst_sku', 'wms_partner': 't_jst_wms_partner',
                 'wms': 't_jst_wms_partner', 'order': 't_jst_order', 'shop': 't_jst_shop',
                 'item': 't_jst_item', 'supplier': 't_jst_supplier', 'logistic': 't_jst_logistic'}
    for key in ['select', 'where', 'group_by', 'order_by']:
        vals = parsed.get(key)
        if isinstance(vals, list):
            fixed = []
            for v in vals:
                s = str(v) if isinstance(v, str) else str(v.get('field', '')) if isinstance(v, dict) else str(v)
                for alias, real in alias_map.items():
                    if s.startswith(alias + '.'):
                        s = real + '.' + s.split('.', 1)[1]
                if isinstance(v, dict):
                    v['field'] = s; fixed.append(v)
                else:
                    fixed.append(s)
            parsed[key] = fixed

    return parsed

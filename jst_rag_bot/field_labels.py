# -*- coding:utf-8 -*-
"""JST API / 镜像表字段名 -> 中文标签映射表。llm_service.py 和 text_to_sql_service.py 共用。"""

FIELD_LABELS: dict[str, str] = {
    "id": "编号", "name": "名称", "code": "编码", "status": "状态",
    "enabled": "状态", "created": "创建时间", "modified": "修改时间",
    "co_name": "名称", "remark": "备注", "type": "类型", "qty": "数量",
    "unit": "单位", "price": "单价", "amount": "金额", "total": "合计",
    "weight": "重量", "pic": "图片", "labels": "标签", "currency": "币种",
    "o_id": "订单编号", "so_id": "外部单号", "shop_id": "店铺编号",
    "shop_name": "店铺名称", "order_date": "下单时间", "order_status": "订单状态",
    "pay_amount": "支付金额", "pay_date": "支付时间", "paid": "实付金额",
    "paid_amount": "实付金额", "payment": "支付方式", "freight": "运费",
    "free_amount": "优惠金额", "send_date": "发货时间", "end_time": "完成时间",
    "order_from": "订单来源", "shop_status": "平台状态", "shop_site": "平台站点",
    "shop_buyer_id": "平台买家ID", "receiver_name": "收货人",
    "receiver_mobile": "收货手机", "receiver_phone": "收货电话",
    "receiver_address": "收货地址", "receiver_city": "收货城市",
    "receiver_state": "收货省份", "receiver_district": "收货区县",
    "receiver_country": "收货国家", "receiver_zip": "邮编",
    "receiver_email": "邮箱", "logistics_company": "快递公司",
    "lc_id": "快递公司编码", "l_id": "快递单号", "is_cod": "是否货到付款",
    "seller_flag": "旗帜", "node": "订单节点", "merge_so_id": "合并单号",
    "oid": "子订单号", "oi_id": "子订单号", "sku_id": "商品编码",
    "i_id": "款式编码", "sku_type": "商品类型", "item_type": "商品类型",
    "properties_value": "规格属性", "sale_price": "售价",
    "sale_amount": "销售金额", "base_price": "原始单价",
    "refund_status": "退款状态", "refund_qty": "退款数量",
    "refund_id": "退款单号", "refund": "退款金额", "is_gift": "是否赠品",
    "shop_sku_id": "平台SKU", "raw_so_id": "原始单号",
    "combine_sku_id": "组合装编码", "show_sku_id": "显示SKU",
    "outer_oi_id": "平台明细ID", "outer_io_id": "平台出库明细ID",
    "sku_code": "商家编码", "short_name": "简称", "cost_price": "成本价",
    "market_price": "市场价", "brand": "品牌", "category": "类目",
    "c_id": "类目编号", "c_name": "类目名称", "vc_name": "虚拟仓",
    "supplier_id": "供应商编号", "supplier_name": "供应商名称",
    "supplier_code": "供应商编码", "supplier_sku_id": "供应商SKU",
    "supplier_i_id": "供应商款式", "stock_disabled": "停用库存",
    "shelf_life": "保质期", "batch_enabled": "批次管理",
    "is_series_number": "串号管理", "l": "长", "w": "宽", "h": "高",
    "color": "颜色", "pic_big": "大图", "creator": "创建人",
    "wms_co_id": "仓库编号", "wms_co_name": "仓库名称",
    "warehouse": "仓库", "bin": "库位", "order_lock": "订单占用",
    "pick_lock": "拣货占用", "lock_qty": "锁定数量",
    "virtual_qty": "虚拟库存", "purchase_qty": "采购在途",
    "return_qty": "退货在途", "in_qty": "待入库",
    "defective_qty": "次品数量", "allocate_qty": "调拨在途",
    "min_qty": "库存下限", "max_qty": "库存上限",
    "sale_refund_qty": "售后退货",
    "as_id": "售后单号", "outer_as_id": "外部售后单号",
    "as_date": "售后发起时间", "as_status": "售后状态",
    "good_status": "货物状态", "question_type": "问题类型",
    "confirm_date": "确认时间", "question_desc": "问题描述",
    "r_qty": "退货数量", "recieve_date": "收货时间",
    "io_id": "出入库单号", "io_date": "出入库时间",
    "io_type": "出入库类型", "outbound_status": "出库状态",
    "io_i_id": "明细编号", "io_i_price": "出库单价",
    "batch_no": "批次号", "batch_id": "批次编号",
    "product_date": "生产日期", "produced_date": "生产日期",
    "expiration_date": "过期日期",
    "po_id": "采购单号", "po_date": "采购日期", "poi_id": "采购明细编号",
    "purchase_status": "采购状态", "purchaser_name": "采购员",
    "receive_status": "收货状态", "tax_rate": "税率",
    "tax_code": "税号", "payment_method": "付款方式",
    "delivery_date": "预计到货", "plan_delivery_date": "预计发货",
    "buyer_message": "买家留言", "finish_time": "完成时间",
    "more_rate": "超收比例", "source_o_id": "来源订单",
    "merge_po_id": "合并采购单",
    "drp_co_id_from": "分销来源", "drp_co_id_to": "分销目标",
    "drp_co_name": "分销方", "partner_co_id": "合作方编号",
    "partner_type": "合作类型",
    "order_count": "订单数", "total_amount": "总金额",
    "refund_count": "退款数", "refund_amount": "退款金额",
    "as_count": "售后数", "item_quantity": "商品件数",
    "outbound_count": "出库数", "sku_quantity": "SKU数量",
    "purchase_count": "采购数", "sku_count": "SKU数",
    "total_qty": "总库存", "total_lock_qty": "总锁定",
    "total_defective_qty": "总次品", "total_virtual_qty": "总虚拟库存",
    "cod_count": "货到付款数", "stat_date": "统计日期",
    "group_id": "分组编号", "group_name": "分组名称",
    "shop_url": "店铺链接", "nick": "店铺昵称",
    "session_expired": "授权过期时间", "session_uid": "授权用户",
    "session_status": "授权状态",
    "lc_name": "快递公司", "wave_id": "波次编号", "shipment": "配送方式",
    "u_id": "用户编号", "loginId": "登录账号",
    "creator_name": "创建人", "modifier_name": "修改人",
    "emp_id": "工号", "roles": "角色", "role_ids": "角色ID",
    "pwd_modified": "密码修改时间", "last_login_time": "最后登录",
    "first_freight": "首重运费", "outerwms_freight": "外部仓储费",
    "f_weight": "计费重", "f_volume": "计费体积",
    "f_status": "财务状态", "archived": "归档时间",
    "stock_enabled": "库存同步", "business_staff": "业务员",
    "owner_oid": "主订单号",
    "invoice_title": "发票抬头", "invoice_type": "发票类型",
    "invoice_amount": "发票金额", "buyer_tax_no": "税号",
    "purchaseout_status": "退货状态",
    "volume": "体积", "pack_qty": "装箱数", "pack_volume": "装箱体积",
    "rm_qty": "用料数",
    "link_warehouse": "目标仓库", "link_wms_co_id": "目标仓库编号",
    "link_wh_id": "目标仓ID", "link_io_id": "关联单号",
    "outer_sku_id": "原料编码", "map_sku_id": "映射商品",
    "map_name": "映射名称",
    "sn": "唯一码", "pack_sn": "箱码", "sku_sns_json": "关联唯一码",
    "source_io_id": "来源单号", "source_io_type": "来源类型",
    "udi": "UDI码",
    "declare_name_z_n": "中文报关名", "declare_name_e_n": "英文报关名",
    "declare_amount": "报关金额", "declare_weight": "报关重量",
    "hs_code": "海关编码", "delivery_id": "物流商ID",
    "delivery_name": "物流商名称", "open_channels_json": "开通渠道",
    "other_price_json": "其他价格", "other_attr_json": "其他属性",
    "raw_json": "原始数据",
    "ts": "时间戳", "autoid": "自增ID",
}

import re

# SQL 聚合函数 → 中文前缀
_SQL_FUNC = {"count":"计数","sum":"合计","avg":"平均","max":"最高","min":"最低","group_concat":"汇总"}
# 聚合函数内字段 → 中文
_SQL_INNER = {"pay_amount":"支付金额","paid_amount":"实付金额","paid":"实付金额","amount":"金额",
    "total_amount":"总金额","freight":"运费","refund_amount":"退款金额","refund":"退款金额",
    "qty":"数量","price":"单价","sale_price":"售价","cost_price":"成本价","weight":"重量",
    "order_count":"订单数","*":"","1":"","sku_id":"商品编码","o_id":"订单编号","shop_name":"店铺名称"}

def get_label(field_name: str) -> str:
    key = str(field_name or "").strip().lower()
    if not key:
        return str(field_name or "")
    if key in FIELD_LABELS:
        return FIELD_LABELS[key]
    # SQL 聚合函数: COUNT(*), SUM(pay_amount) 等
    m = re.match(r'^(count|sum|avg|max|min|group_concat)\s*\(\s*(.+?)\s*\)$', key)
    if m:
        func, inner = m.group(1), m.group(2).strip().lower()
        fl = _SQL_FUNC.get(func, func.upper())
        # 剥离 DISTINCT 前缀
        distinct_prefix = ""
        if inner.startswith("distinct "):
            distinct_prefix = "去重"
            inner = inner[9:].strip()
        il = _SQL_INNER.get(inner, "") if inner in _SQL_INNER else (FIELD_LABELS.get(inner) or "")
        if il != "":
            return f"{distinct_prefix}{il}{fl}"
        if inner in ("*", "1"):
            return f"{distinct_prefix}{fl}"
        return f"{distinct_prefix}{fl}({inner})"
    # SQL 反引号: `shop_name`
    m2 = re.match(r'^`(.+)`$', key)
    if m2:
        return FIELD_LABELS.get(m2.group(1).strip().lower(), m2.group(1))
    return str(field_name or "")

def translate_headers(headers: list[str]) -> list[str]:
    return [get_label(h) for h in headers]

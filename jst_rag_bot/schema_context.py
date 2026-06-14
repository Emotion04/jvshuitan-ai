# -*- coding:utf-8 -*-
"""
数据库 Schema 中文描述

为 LLM 提供能理解的中文 schema 上下文，用于 Text-to-SQL 生成。
只覆盖核心业务表（25-30 张），不包括同步/日志等基础设施表。

每张表包含：
- description: 表的中文描述
- columns: 字段名 → 中文描述
- relations: 与其他表的关联关系（用于 JOIN）
- common_queries: 常见查询示例（帮助 LLM 理解典型用法）
"""

# ══════════════════════════════════════════════════════════════════════════════
# 店铺域
# ══════════════════════════════════════════════════════════════════════════════

SHOP_SCHEMA = {
    "t_jst_shop": {
        "description": "店铺表，存储所有销售渠道的店铺信息（淘宝、京东、抖音、拼多多等）",
        "columns": {
            "shop_id": "店铺ID（主键，唯一标识）",
            "shop_name": "店铺名称",
            "co_id": "公司ID",
            "shop_site": "站点/平台名称，如'淘宝'、'京东'、'抖音'、'拼多多'（这是用户说「站点」时指的就是这个字段）",
            "shop_url": "店铺链接URL",
            "created": "店铺创建时间",
            "nick": "店铺昵称",
            "session_expired": "会话过期时间",
            "session_uid": "会话UID",
            "short_name": "店铺简称",
            "group_id": "店铺分组ID",
            "group_name": "店铺分组名称",
            "session_status": "会话状态",
        },
        "relations": {
            "t_jst_order": "JOIN ON t_jst_shop.shop_id = t_jst_order.shop_id",
            "t_jst_outbound": "JOIN ON t_jst_shop.shop_id = t_jst_outbound.shop_id",
            "t_jst_aftersale": "JOIN ON t_jst_shop.shop_id = t_jst_aftersale.shop_id",
            "t_jst_skumap": "JOIN ON t_jst_shop.shop_id = t_jst_skumap.shop_id",
        },
        "common_queries": [
            "查询所有店铺列表",
            "按站点/平台统计店铺数量: GROUP BY shop_site",
            "查询某个平台下所有店铺: WHERE shop_site='淘宝'",
        ],
        "note": "用户说'站点'、'平台'、'渠道'时，指的是 shop_site 字段。不是 platform（此表没有 platform 字段）",
    },
}

# ══════════════════════════════════════════════════════════════════════════════
# 订单域
# ══════════════════════════════════════════════════════════════════════════════

ORDER_SCHEMA = {
    "t_jst_order": {
        "description": "订单表，存储所有销售订单的完整信息（订单头）",
        "columns": {
            "o_id": "订单内部ID（主键，唯一标识一个订单）",
            "so_id": "订单编号（业务单号，对外展示的订单号）",
            "shop_id": "店铺ID（关联 t_jst_shop）",
            "shop_name": "店铺名称",
            "co_id": "公司ID",
            "wms_co_id": "仓库公司ID（关联 t_jst_wms_partner，表示订单所属仓库）",
            "status": "订单状态，如 WaitSend（待发货）、Shipped（已发货）、WaitPay（待付款）、Cancel（取消）等",
            "shop_status": "店铺端订单状态",
            "type": "订单类型",
            "order_from": "订单来源渠道",
            "order_date": "下单时间",
            "created": "创建时间",
            "modified": "最后修改时间",
            "pay_date": "支付时间",
            "send_date": "发货时间",
            "end_time": "订单完成时间",
            "pay_amount": "实付金额（用户实际支付金额）",
            "paid_amount": "已付金额",
            "freight": "运费",
            "first_freight": "首重运费",
            "outerwms_freight": "外部仓运费",
            "free_amount": "优惠金额/免邮金额",
            "remark": "订单备注",
            "node": "订单节点描述",
            "labels": "订单标签",
            "seller_flag": "卖家标记",
            "shop_buyer_id": "平台买家ID",
            "open_id": "买家OpenID",
            "receiver_country": "收货国家",
            "receiver_state": "收货省份",
            "receiver_city": "收货城市",
            "receiver_district": "收货区县",
            "receiver_town": "收货街道/镇",
            "receiver_address": "收货详细地址",
            "receiver_name": "收货人姓名",
            "receiver_mobile": "收货人手机号",
            "receiver_phone": "收货人电话",
            "receiver_email": "收货人邮箱",
            "receiver_zip": "收货邮编",
            "logistics_company": "物流公司名称",
            "lc_id": "物流公司ID",
            "l_id": "运单号/物流单号",
            "question_type": "问题类型",
            "question_desc": "问题描述",
            "outer_pay_id": "外部支付单号",
            "invoice_title": "发票抬头",
            "invoice_type": "发票类型",
            "invoice_amount": "发票金额",
            "buyer_tax_no": "买家税号",
            "currency": "币种",
            "plan_delivery_date": "预计发货日期",
            "shipment": "配送方式",
            "merge_so_id": "合并订单号",
            "is_cod": "是否货到付款",
            "ts": "时间戳",
        },
        "relations": {
            "t_jst_shop": "JOIN ON t_jst_order.shop_id = t_jst_shop.shop_id",
            "t_jst_order_item": "JOIN ON t_jst_order.o_id = t_jst_order_item.o_id",
            "t_jst_order_pay": "JOIN ON t_jst_order.o_id = t_jst_order_pay.o_id",
            "t_jst_aftersale": "JOIN ON t_jst_order.o_id = t_jst_aftersale.o_id",
            "t_jst_logistic": "JOIN ON t_jst_order.o_id = t_jst_logistic.o_id",
            "t_jst_outbound": "JOIN ON t_jst_order.o_id = t_jst_outbound.o_id",
        },
        "common_queries": [
            "按状态统计订单数量: GROUP BY status",
            "按时间范围查询订单: WHERE order_date >= '...' AND order_date <= '...'",
            "按店铺统计销售额: SELECT shop_name, SUM(pay_amount) GROUP BY shop_name",
            "按日期统计订单量和金额: SELECT DATE(order_date), COUNT(*), SUM(pay_amount) GROUP BY DATE(order_date)",
            "查询某店铺的订单: WHERE shop_id = ?",
            "按收货省份统计订单分布: GROUP BY receiver_state",
            "查询待发货订单: WHERE status = 'WaitSend'",
        ],
        "note": "金额相关字段（pay_amount、freight 等）类型为 DECIMAL，可直接做 SUM/AVG 聚合",
    },
    "t_jst_order_item": {
        "description": "订单明细表，存储每个订单中每个商品SKU的详细信息（订单行）",
        "columns": {
            "oid": "订单明细ID（主键）",
            "o_id": "订单ID（关联 t_jst_order）",
            "sku_id": "SKU编码（关联 t_jst_sku）",
            "i_id": "商品编码（关联 t_jst_item）",
            "name": "商品名称",
            "properties_value": "商品规格属性（如颜色、尺码）",
            "qty": "购买数量",
            "amount": "商品行总金额",
            "price": "商品单价",
            "base_price": "商品原价",
            "refund_qty": "已退款数量",
            "refund_status": "退款状态",
            "refund_id": "退款单号",
            "item_status": "商品行状态",
            "outer_oi_id": "外部平台商品行ID",
            "raw_so_id": "原始订单号",
            "shop_sku_id": "店铺SKU编码",
            "show_sku_id": "展示SKU编码",
            "src_combine_sku_id": "来源组合SKU编码",
            "sku_type": "SKU类型",
            "shop_type": "店铺类型",
            "is_gift": "是否赠品",
            "remark": "商品行备注",
            "produced_date": "生产日期",
            "batch_id": "批次号",
            "expiration_date": "过期日期",
            "ts": "时间戳",
        },
        "relations": {
            "t_jst_order": "JOIN ON t_jst_order_item.o_id = t_jst_order.o_id",
            "t_jst_sku": "JOIN ON t_jst_order_item.sku_id = t_jst_sku.sku_id",
        },
        "common_queries": [
            "查询某订单的所有商品明细: WHERE o_id = ?",
            "统计某SKU的总销量: SELECT sku_id, SUM(qty) GROUP BY sku_id",
            "查询某订单中金额最高的商品: WHERE o_id = ? ORDER BY amount DESC LIMIT 1",
        ],
    },
    "t_jst_order_pay": {
        "description": "订单支付表，存储订单的支付记录",
        "columns": {
            "id": "支付记录ID（主键）",
            "o_id": "订单ID（关联 t_jst_order）",
            "is_order_pay": "是否为订单支付",
            "buyer_account": "买家支付账号",
            "amount": "支付金额",
            "pay_date": "支付时间",
            "outer_pay_id": "外部支付单号",
            "pay_id": "支付ID",
            "payment": "支付方式（如支付宝、微信）",
            "status": "支付状态",
            "pay_type": "支付类型",
        },
        "relations": {
            "t_jst_order": "JOIN ON t_jst_order_pay.o_id = t_jst_order.o_id",
        },
        "common_queries": [
            "查询某订单的支付记录: WHERE o_id = ?",
            "按支付方式统计金额: GROUP BY payment",
        ],
    },
}

# ══════════════════════════════════════════════════════════════════════════════
# 售后域
# ══════════════════════════════════════════════════════════════════════════════

AFTERSALE_SCHEMA = {
    "t_jst_aftersale": {
        "description": "售后表（退款/退货/换货），存储所有售后单信息",
        "columns": {
            "as_id": "售后单ID（主键）",
            "outer_as_id": "外部平台售后单号",
            "o_id": "关联订单ID（关联 t_jst_order）",
            "so_id": "订单编号",
            "type": "售后类型（退款/退货/换货）",
            "created": "售后单创建时间",
            "modified": "最后修改时间",
            "as_date": "售后申请日期",
            "status": "售后状态",
            "shop_status": "店铺端售后状态",
            "remark": "售后备注",
            "question_type": "问题类型",
            "warehouse": "仓库名称",
            "refund": "退款金额",
            "payment": "赔付金额",
            "free_amount": "免邮金额",
            "good_status": "货物状态",
            "node": "售后节点",
            "order_status": "关联订单状态",
            "shop_id": "店铺ID（关联 t_jst_shop）",
            "logistics_company": "退回物流公司",
            "l_id": "退回运单号",
            "wh_id": "仓库ID",
            "wms_co_id": "仓库公司ID",
            "confirm_date": "确认日期",
            "freight": "运费",
            "drp_co_id_from": "分销来源公司ID",
            "drp_co_id_to": "分销目标公司ID",
            "drp_co_name": "分销公司名称",
            "receiver_mobile": "收货人手机号",
            "receiver_name": "收货人姓名",
            "shop_buyer_id": "平台买家ID",
            "labels": "标签",
            "ts": "时间戳",
        },
        "relations": {
            "t_jst_order": "JOIN ON t_jst_aftersale.o_id = t_jst_order.o_id",
            "t_jst_shop": "JOIN ON t_jst_aftersale.shop_id = t_jst_shop.shop_id",
            "t_jst_aftersale_received": "JOIN ON t_jst_aftersale.as_id = t_jst_aftersale_received.as_id",
        },
        "common_queries": [
            "按售后类型统计: GROUP BY type",
            "按状态统计售后单: GROUP BY status",
            "查询某订单的售后记录: WHERE o_id = ?",
            "统计售后总退款金额: SELECT SUM(refund)",
        ],
    },
    "t_jst_aftersale_received": {
        "description": "售后收货表，记录买家退回商品后的仓库收货信息",
        "columns": {
            "io_id": "收货单ID（主键）",
            "o_id": "关联订单ID",
            "so_id": "订单编号",
            "as_id": "售后单ID（关联 t_jst_aftersale）",
            "owner_co_id": "货主公司ID",
            "owner_co_name": "货主公司名",
            "l_id": "退回运单号",
            "logistics_company": "退回物流公司",
            "creator": "创建人ID",
            "creator_name": "创建人姓名",
            "io_date": "收货日期",
            "warehouse": "仓库名称",
            "modified": "最后修改时间",
            "lc_id": "物流公司ID",
            "shop_id": "店铺ID",
            "aftersale_remark": "售后备注",
            "ts": "时间戳",
            "status": "状态",
            "wh_id": "仓库ID",
            "wms_co_id": "仓库公司ID",
            "drp_co_name": "分销公司名",
            "drp_co_id_to": "分销目标公司ID",
            "drp_co_id_from": "分销来源公司ID",
            "type": "类型",
        },
        "relations": {
            "t_jst_aftersale": "JOIN ON t_jst_aftersale_received.as_id = t_jst_aftersale.as_id",
        },
        "common_queries": [
            "查询某售后单的收货记录: WHERE as_id = ?",
        ],
    },
}

# ══════════════════════════════════════════════════════════════════════════════
# 库存域
# ══════════════════════════════════════════════════════════════════════════════

INVENTORY_SCHEMA = {
    "t_jst_inventory": {
        "description": "库存表，存储每个SKU在各仓库的实时库存数量（核心库存数据）",
        "columns": {
            "id": "记录ID（主键）",
            "sku_id": "SKU编码（关联 t_jst_sku）",
            "wms_co_id": "仓库公司ID（关联 t_jst_wms_partner，代表一个仓库）",
            "ts": "时间戳",
            "i_id": "商品编码（关联 t_jst_item）",
            "qty": "库存总数（在库数量）",
            "order_lock": "订单占用数（已下单未出库）",
            "pick_lock": "拣货占用数",
            "virtual_qty": "虚拟库存数",
            "purchase_qty": "采购在途数（已采购未入库）",
            "return_qty": "退货待入库数",
            "in_qty": "采购入库待上架数",
            "defective_qty": "残次品数量",
            "customize_qty_1": "自定义数量1",
            "customize_qty_2": "自定义数量2",
            "customize_qty_3": "自定义数量3",
            "allocate_qty": "调拨在途数（已调拨未入库）",
            "sale_refund_qty": "销售退货数",
            "min_qty": "库存下限（安全库存）",
            "max_qty": "库存上限",
            "lock_qty": "锁定库存数",
            "name": "商品名称",
            "modified": "最后修改时间",
        },
        "relations": {
            "t_jst_sku": "JOIN ON t_jst_inventory.sku_id = t_jst_sku.sku_id",
            "t_jst_wms_partner": "JOIN ON t_jst_inventory.wms_co_id = t_jst_wms_partner.wms_co_id",
        },
        "common_queries": [
            "查询某SKU在所有仓库的库存: WHERE sku_id = ?",
            "查询某仓库所有SKU库存: WHERE wms_co_id = ?",
            "查询库存不足的SKU: WHERE qty < min_qty",
            "按仓库统计总库存量: SELECT wms_co_id, SUM(qty) GROUP BY wms_co_id",
            "查询有库存的商品: WHERE qty > 0",
            "用户说'可用库存'时，指的是 qty（实际可用的在库数量）",
        ],
        "note": "库存相关数值字段（qty、order_lock 等）类型为 BIGINT，可直接做 SUM/AVG 聚合",
        "important": "用户问'商品库存'时，必须: 1) JOIN t_jst_sku 获取商品名称/颜色/尺码/售价等完整信息 2) WHERE qty > 0 过滤掉无库存的 3) 选 t_jst_sku 的 name/sku_id/properties_value/sale_price/cost_price 和 t_jst_inventory 的 qty/order_lock 4) ORDER BY qty DESC",

    },
}

# ══════════════════════════════════════════════════════════════════════════════
# 商品域
# ══════════════════════════════════════════════════════════════════════════════

PRODUCT_SCHEMA = {
    "t_jst_sku": {
        "description": "SKU表（Stock Keeping Unit），存储每个SKU的详细信息（规格级别的商品）",
        "columns": {
            "sku_id": "SKU编码（主键，唯一标识一个SKU规格）",
            "i_id": "商品编码（关联 t_jst_item，一个商品可以有多个SKU）",
            "name": "SKU名称",
            "short_name": "SKU简称",
            "sale_price": "销售价格",
            "cost_price": "成本价格",
            "properties_value": "规格属性（如'红色 M码'）",
            "color": "颜色",
            "c_id": "分类ID（关联 t_jst_category）",
            "category": "分类名称",
            "pic": "图片URL",
            "pic_big": "大图URL",
            "enabled": "是否启用（1=启用, 0=禁用）",
            "weight": "重量(kg)",
            "market_price": "市场价格",
            "brand": "品牌",
            "supplier_id": "供应商ID",
            "supplier_name": "供应商名称",
            "modified": "最后修改时间",
            "sku_code": "商家编码（自定义编码，常用于查询）",
            "supplier_sku_id": "供应商SKU编码",
            "supplier_i_id": "供应商商品编码",
            "vc_name": "虚拟仓名称",
            "sku_type": "SKU类型",
            "creator": "创建人ID",
            "created": "创建时间",
            "remark": "备注",
            "item_type": "商品类型",
            "stock_disabled": "是否停用库存",
            "unit": "单位（个/件/箱等）",
            "shelf_life": "保质期(天)",
            "labels": "标签",
            "l": "长度(cm)",
            "w": "宽度(cm)",
            "h": "高度(cm)",
            "is_series_number": "是否序列号管理",
            "batch_enabled": "是否批次管理",
            "bin": "默认货位",
            "min_qty": "最小库存",
            "max_qty": "最大库存",
            "pack_qty": "装箱数量",
        },
        "relations": {
            "t_jst_item": "JOIN ON t_jst_sku.i_id = t_jst_item.i_id",
            "t_jst_category": "JOIN ON t_jst_sku.c_id = t_jst_category.c_id",
            "t_jst_inventory": "JOIN ON t_jst_sku.sku_id = t_jst_inventory.sku_id",
            "t_jst_order_item": "JOIN ON t_jst_sku.sku_id = t_jst_order_item.sku_id",
        },
        "common_queries": [
            "查询所有SKU列表",
            "按品牌统计SKU数: GROUP BY brand",
            "查询某供应商的SKU: WHERE supplier_name LIKE ?",
            "查询启用的SKU: WHERE enabled = 1",
            "按分类统计SKU: GROUP BY category",
            "查询价格最高的N个SKU: ORDER BY sale_price DESC LIMIT N",
        ],
    },
    "t_jst_item": {
        "description": "商品表（SPU级别），存储商品主信息，一个商品可以包含多个SKU规格",
        "columns": {
            "i_id": "商品编码（主键）",
            "co_id": "公司ID",
            "name": "商品名称",
            "c_id": "分类ID（关联 t_jst_category）",
            "c_name": "分类名称",
            "s_price": "标准售价",
            "c_price": "标准成本价",
            "remark": "备注",
            "pic": "商品图片URL",
            "created": "创建时间",
            "modified": "最后修改时间",
            "brand": "品牌",
            "weight": "重量(kg)",
            "market_price": "市场价格",
            "vc_name": "虚拟仓名称",
            "item_type": "商品类型",
            "shelf_life": "保质期(天)",
        },
        "relations": {
            "t_jst_sku": "JOIN ON t_jst_item.i_id = t_jst_sku.i_id",
            "t_jst_category": "JOIN ON t_jst_item.c_id = t_jst_category.c_id",
        },
        "common_queries": [
            "查询所有商品列表",
            "按品牌统计商品数: GROUP BY brand",
            "按分类统计商品数: GROUP BY c_name",
        ],
    },
    "t_jst_category": {
        "description": "商品分类/类目表，存储商品的分类层级结构",
        "columns": {
            "c_id": "分类ID（主键）",
            "parent_c_id": "父分类ID（指向自身，用于构建分类树）",
            "name": "分类名称",
            "sort": "排序值",
            "is_pv": "是否启用属性值",
            "pv_names_json": "属性值名称（JSON）",
            "enable": "是否启用",
            "modified": "最后修改时间",
        },
        "relations": {
            "t_jst_sku": "JOIN ON t_jst_category.c_id = t_jst_sku.c_id",
            "t_jst_item": "JOIN ON t_jst_category.c_id = t_jst_item.c_id",
        },
        "common_queries": [
            "查询顶级分类: WHERE parent_c_id IS NULL",
            "查询某分类的子分类: WHERE parent_c_id = ?",
        ],
    },
    "t_jst_combine_sku": {
        "description": "组合SKU表（组合商品/套装），由多个普通SKU组合而成的虚拟商品",
        "columns": {
            "sku_id": "组合SKU编码（主键）",
            "i_id": "商品编码",
            "name": "组合商品名称",
            "short_name": "简称",
            "vc_name": "虚拟仓名称",
            "pic": "图片URL",
            "properties_value": "规格属性",
            "sale_price": "组合销售价格",
            "weight": "组合重量",
            "modified": "最后修改时间",
            "created": "创建时间",
            "enty_sku_id": "实体SKU编码",
            "labels": "标签",
            "brand": "品牌",
            "cost_price": "成本价",
            "enabled": "是否启用",
            "sku_code": "商家编码",
            "item_type": "商品类型",
            "remark": "备注",
            "sku_qty": "组合内SKU种数",
        },
        "relations": {},
        "common_queries": [
            "查询所有组合商品",
            "查询启用的组合商品: WHERE enabled = 1",
        ],
    },
}

# ══════════════════════════════════════════════════════════════════════════════
# 出库域
# ══════════════════════════════════════════════════════════════════════════════

OUTBOUND_SCHEMA = {
    "t_jst_outbound": {
        "description": "出库单表，存储所有出库单据信息（订单发货出库、采购退货出库等）",
        "columns": {
            "io_id": "出库单ID（主键）",
            "o_id": "关联订单ID（关联 t_jst_order）",
            "so_id": "订单编号",
            "shop_id": "店铺ID（关联 t_jst_shop）",
            "co_id": "公司ID",
            "created": "创建时间",
            "modified": "最后修改时间",
            "status": "出库单状态（如 WaitSend=待发货, Shipped=已发货）",
            "order_type": "订单类型",
            "invoice_title": "发票抬头",
            "shop_buyer_id": "平台买家ID",
            "open_id": "买家OpenID",
            "receiver_country": "收货国家",
            "receiver_state": "收货省份",
            "receiver_city": "收货城市",
            "receiver_district": "收货区县",
            "receiver_town": "收货街道",
            "receiver_address": "收货详细地址",
            "receiver_name": "收货人姓名",
            "receiver_phone": "收货人电话",
            "receiver_mobile": "收货人手机号",
            "buyer_message": "买家留言",
            "remark": "出库备注",
            "is_cod": "是否货到付款",
            "pay_amount": "实付金额",
            "paid_amount": "已付金额",
            "free_amount": "优惠金额",
            "freight": "运费",
            "first_freight": "首重运费",
            "outerwms_freight": "外部仓运费",
            "weight": "重量",
            "f_weight": "计费重量",
            "f_volume": "计费体积",
            "l_id": "运单号/物流单号",
            "lc_id": "物流公司ID",
            "io_date": "出库日期",
            "stock_enabled": "库存是否扣减",
            "labels": "标签",
            "wms_co_id": "仓库公司ID（关联 t_jst_wms_partner）",
            "owner_oid": "货主订单ID",
            "business_staff": "业务员",
            "currency": "币种",
            "pay_date": "支付时间",
            "logistics_company": "物流公司名称",
            "wave_id": "波次ID",
            "seller_flag": "卖家标记",
            "merge_so_id": "合并订单号",
            "node": "出库节点描述",
            "ts": "时间戳",
        },
        "relations": {
            "t_jst_order": "JOIN ON t_jst_outbound.o_id = t_jst_order.o_id",
            "t_jst_shop": "JOIN ON t_jst_outbound.shop_id = t_jst_shop.shop_id",
            "t_jst_wms_partner": "JOIN ON t_jst_outbound.wms_co_id = t_jst_wms_partner.wms_co_id",
        },
        "common_queries": [
            "查询某订单的出库记录: WHERE o_id = ?",
            "按仓库统计出库量: SELECT wms_co_id, COUNT(*) GROUP BY wms_co_id",
            "按日期统计出库单: SELECT DATE(io_date), COUNT(*) GROUP BY DATE(io_date)",
            "查询待发货出库单: WHERE status = 'WaitSend'",
        ],
    },
}

# ══════════════════════════════════════════════════════════════════════════════
# 入库域
# ══════════════════════════════════════════════════════════════════════════════

INBOUND_SCHEMA = {
    "t_jst_purchasein": {
        "description": "采购入库单表，记录采购到货后的入库信息",
        "columns": {
            "io_id": "入库单ID（主键）",
            "po_id": "采购单ID（关联 t_jst_purchase）",
            "io_date": "入库日期",
            "warehouse": "仓库名称",
            "type": "入库类型",
            "tax_rate": "税率",
            "remark": "备注",
            "labels": "标签",
            "archived": "归档时间",
            "merge_so_id": "合并单号",
            "wms_co_id": "仓库公司ID",
            "modified": "最后修改时间",
        },
        "relations": {
            "t_jst_purchase": "JOIN ON t_jst_purchasein.po_id = t_jst_purchase.po_id",
        },
        "common_queries": [
            "按日期统计入库次数: SELECT DATE(io_date), COUNT(*) GROUP BY DATE(io_date)",
            "查询某采购单的入库记录: WHERE po_id = ?",
        ],
    },
    "t_jst_purchase": {
        "description": "采购单表，存储所有采购订单信息",
        "columns": {
            "po_id": "采购单ID（主键）",
            "so_id": "采购单号",
            "po_date": "采购日期",
            "remark": "备注",
            "status": "采购状态",
            "supplier_id": "供应商ID（关联 t_jst_supplier）",
            "seller": "销售方",
            "tax_rate": "税率",
            "purchaser_name": "采购员",
            "send_address": "发货地址",
            "plat_so_id": "平台采购单号",
            "outer_status": "外部状态",
            "member_id": "会员ID",
            "member_name_1688": "1688会员名",
            "item_type": "商品类型",
            "confirm_date": "确认日期",
            "finish_time": "完成时间",
            "modified": "最后修改时间",
            "wms_co_id": "仓库公司ID",
            "receive_status": "收货状态",
            "more_rate": "附加费率",
            "freight": "运费",
            "payment_method": "付款方式",
            "merge_po_id": "合并采购单号",
            "source_o_id": "来源订单ID",
        },
        "relations": {
            "t_jst_supplier": "JOIN ON t_jst_purchase.supplier_id = t_jst_supplier.supplier_id",
        },
        "common_queries": [
            "按状态统计采购单: GROUP BY status",
            "按供应商统计采购金额: SELECT supplier_id, COUNT(*), SUM(freight) GROUP BY supplier_id",
            "查询某供应商的采购单: WHERE supplier_id = ?",
        ],
    },
}

# ══════════════════════════════════════════════════════════════════════════════
# 基础数据域
# ══════════════════════════════════════════════════════════════════════════════

MASTER_DATA_SCHEMA = {
    "t_jst_supplier": {
        "description": "供应商表，存储所有供应商的基础信息",
        "columns": {
            "supplier_id": "供应商ID（主键）",
            "supplier_code": "供应商编码",
            "name": "供应商名称（用户搜索供应商时通常用这个字段）",
            "modified": "最后修改时间",
            "remark": "备注",
            "remark2": "备注2",
            "remark3": "备注3",
            "group_name": "供应商分组",
            "enabled": "是否启用",
            "depositbank": "开户银行",
            "bankaccount": "银行账号",
            "acountnumber": "账户号码",
        },
        "relations": {
            "t_jst_purchase": "JOIN ON t_jst_supplier.supplier_id = t_jst_purchase.supplier_id",
        },
        "common_queries": [
            "查询所有供应商: SELECT supplier_id, name FROM t_jst_supplier WHERE enabled = 1",
            "按分组统计供应商: GROUP BY group_name",
        ],
    },
    "t_jst_wms_partner": {
        "description": "仓库表（WMS合作伙伴），存储所有仓库信息。用户说'仓库'时就是指这张表",
        "columns": {
            "wms_co_id": "仓库ID（主键，关联库存表、订单表等的 wms_co_id 字段）",
            "name": "仓库名称",
            "co_id": "公司ID",
            "is_main": "是否主仓库",
            "status": "状态",
            "remark1": "备注1",
            "remark2": "备注2",
        },
        "relations": {
            "t_jst_inventory": "JOIN ON t_jst_wms_partner.wms_co_id = t_jst_inventory.wms_co_id",
            "t_jst_order": "JOIN ON t_jst_wms_partner.wms_co_id = t_jst_order.wms_co_id",
        },
        "common_queries": [
            "查询所有仓库列表",
            "查询主仓库: WHERE is_main = 1",
        ],
    },
    "t_jst_logistics_company": {
        "description": "物流公司表，存储合作的快递/物流公司信息",
        "columns": {
            "lc_id": "物流公司ID（主键）",
            "lc_name": "物流公司名称（如顺丰、中通、圆通等）",
            "modified": "最后修改时间",
            "wms_co_id": "仓库公司ID",
        },
        "relations": {},
        "common_queries": [
            "查询所有物流公司",
        ],
    },
    "t_jst_company_user": {
        "description": "公司用户表，存储系统用户信息",
        "columns": {
            "u_id": "用户ID（主键）",
            "name": "用户姓名",
            "enabled": "是否启用",
            "created": "创建时间",
            "modified": "最后修改时间",
            "last_login_time": "最后登录时间",
            "ug_names_json": "用户组名称（JSON）",
            "roles": "角色",
            "remark": "备注",
            "creator": "创建人",
            "modifier": "修改人",
        },
        "relations": {},
        "common_queries": [
            "查询所有用户: WHERE enabled = '1'",
        ],
    },
}

# ══════════════════════════════════════════════════════════════════════════════
# 物流域
# ══════════════════════════════════════════════════════════════════════════════

LOGISTICS_SCHEMA = {
    "t_jst_logistic": {
        "description": "物流/发货记录表，存储订单的发货物流信息（运单号、物流公司等）",
        "columns": {
            "o_id": "订单ID（主键，关联 t_jst_order）",
            "shop_id": "店铺ID",
            "so_id": "订单编号",
            "as_id": "售后单ID",
            "send_date": "发货日期",
            "freight": "运费",
            "weight": "重量",
            "wms_co_id": "仓库公司ID",
            "lc_id": "物流公司ID",
            "l_id": "运单号",
            "logistics_company": "物流公司名称",
        },
        "relations": {
            "t_jst_order": "JOIN ON t_jst_logistic.o_id = t_jst_order.o_id",
        },
        "common_queries": [
            "查询某订单的物流信息: WHERE o_id = ?",
            "按物流公司统计发货量: GROUP BY logistics_company",
            "按日期统计发货量: SELECT DATE(send_date), COUNT(*) GROUP BY DATE(send_date)",
        ],
    },
}

# ══════════════════════════════════════════════════════════════════════════════
# 调拨域
# ══════════════════════════════════════════════════════════════════════════════

ALLOCATE_SCHEMA = {
    "t_jst_allocate": {
        "description": "调拨单表，记录仓库之间商品调拨的信息",
        "columns": {
            "io_id": "调拨单ID（主键）",
            "wms_co_id": "出库仓库ID",
            "co_id": "公司ID",
            "io_date": "调拨日期",
            "modified": "最后修改时间",
            "status": "调拨单状态",
            "warehouse": "出库仓库名称",
            "link_warehouse": "入库仓库名称",
            "f_status": "财务状态",
            "type": "调拨类型",
            "wh_id": "出库仓库内部ID",
            "link_wh_id": "入库仓库内部ID",
            "link_wms_co_id": "入库仓库公司ID",
            "link_io_id": "关联调拨单ID",
            "so_id": "调拨单号",
            "wave_id": "波次ID",
            "remark": "备注",
            "creator_name": "创建人",
            "out_io_id": "关联出库单号",
            "labels_json": "标签(JSON)",
            "receiver_state": "收货省份",
            "receiver_city": "收货城市",
            "receiver_district": "收货区县",
            "receiver_address": "收货地址",
            "l_id": "运单号",
            "lc_id": "物流公司ID",
            "logistics_company": "物流公司名称",
        },
        "relations": {
            "t_jst_wms_partner": "JOIN ON t_jst_allocate.wms_co_id = t_jst_wms_partner.wms_co_id (出库仓)",
        },
        "common_queries": [
            "查询所有调拨单",
            "按状态统计调拨单: GROUP BY status",
            "查询某仓库发起的调拨: WHERE wms_co_id = ?",
        ],
    },
}

# ══════════════════════════════════════════════════════════════════════════════
# 生产域
# ══════════════════════════════════════════════════════════════════════════════

MANUFACTURE_SCHEMA = {
    "t_jst_manufacture": {
        "description": "生产单表，存储生产加工单信息",
        "columns": {
            "po_id": "生产单ID（主键）",
            "po_date": "生产日期",
            "seller": "销售方",
            "send_address": "发货地址",
            "status": "生产状态",
            "purchaser_name": "采购员",
            "labels": "标签",
            "print_count": "打印次数",
            "sub_type": "子类型",
            "weight": "重量",
            "volume": "体积",
            "wms_co_id": "仓库公司ID",
            "receipt_wms_co_id": "收货仓库公司ID",
            "modified": "最后修改时间",
            "created": "创建时间",
        },
        "relations": {},
        "common_queries": [
            "按状态统计生产单: GROUP BY status",
        ],
    },
}

# ══════════════════════════════════════════════════════════════════════════════
# 其他域
# ══════════════════════════════════════════════════════════════════════════════

OTHER_SCHEMA = {
    "t_jst_skumap": {
        "description": "SKU店铺映射表，记录平台SKU和系统SKU的对应关系",
        "columns": {
            "id": "记录ID（主键）",
            "shop_id": "店铺ID（关联 t_jst_shop）",
            "channel": "渠道/平台",
            "i_id": "商品编码",
            "sku_id": "系统SKU编码",
            "shop_i_id": "平台商品ID",
            "shop_sku_id": "平台SKU编码",
            "modified": "最后修改时间",
            "enabled": "是否启用",
            "c_id": "分类ID",
            "raw_sku_id": "原始SKU编码",
            "shop_price": "店铺价格",
            "name": "商品名称",
            "properties_value": "规格属性",
            "pic": "图片URL",
            "created": "创建时间",
            "sale_price_min": "最低售价",
            "sale_price_max": "最高售价",
        },
        "relations": {
            "t_jst_shop": "JOIN ON t_jst_skumap.shop_id = t_jst_shop.shop_id",
            "t_jst_sku": "JOIN ON t_jst_skumap.sku_id = t_jst_sku.sku_id",
        },
        "common_queries": [
            "查询某店铺的SKU映射: WHERE shop_id = ?",
            "按渠道统计SKU数: GROUP BY channel",
        ],
    },
    "t_jst_drp_partner": {
        "description": "分销合作伙伴表，存储分销商和供应商关系",
        "columns": {
            "id": "记录ID（主键）",
            "partner_type": "合作伙伴类型（supplier=供应商, channel=分销商）",
            "status": "状态",
            "co_name": "公司名称",
            "partner_co_id": "合作伙伴公司ID",
            "apply_time": "申请时间",
            "confirm_time": "确认时间",
            "bill_name": "账单名称",
            "contact_name": "联系人姓名",
            "contact_phone": "联系人电话",
            "supplier_remark": "供应商备注",
            "supplier_salesman_name": "供应商业务员",
            "dis_level": "分销等级",
            "updated": "更新时间",
        },
        "relations": {},
        "common_queries": [
            "查询所有分销商: WHERE partner_type = 'channel'",
            "查询所有供应商: WHERE partner_type = 'supplier'",
        ],
    },
    "t_jst_inventory_count": {
        "description": "库存盘点单表，记录库存盘点任务",
        "columns": {
            "io_id": "盘点单ID（主键）",
            "type": "盘点类型",
            "io_date": "盘点日期",
            "status": "盘点状态",
            "warehouse": "仓库名称",
            "creator_name": "创建人",
            "remark": "备注",
            "wh_id": "仓库ID",
            "wms_co_id": "仓库公司ID",
            "modified": "最后修改时间",
            "f_status": "财务状态",
            "labels": "标签",
        },
        "relations": {},
        "common_queries": [
            "按仓库统计盘点次数: GROUP BY warehouse",
            "按状态查询盘点单: WHERE status = ?",
        ],
    },
    "t_jst_pack_inventory": {
        "description": "箱/包装库存表，记录库位级别的库存明细（比 t_jst_inventory 更细粒度）",
        "columns": {
            "pack_item_id": "箱库存记录ID（主键）",
            "pack_id": "箱/包装ID",
            "wh_id": "仓库ID",
            "pack_type": "箱类型（如'箱'、'托盘'）",
            "bin": "库位编码",
            "bin_group": "库位组",
            "sku_id": "SKU编码",
            "qty": "数量",
            "batch_id": "批次号",
            "supplier_id": "供应商ID",
            "produced_date": "生产日期",
            "expiration_date": "过期日期",
            "wms_co_id": "仓库公司ID",
            "msg": "消息/备注",
            "request_id": "请求ID",
        },
        "relations": {},
        "common_queries": [
            "查询某SKU的库位分布: SELECT bin, SUM(qty) WHERE sku_id = ? GROUP BY bin",
            "查询某库位的所有SKU: WHERE bin = ?",
        ],
    },
    "t_jst_otherinout": {
        "description": "其他出入库单表，记录非采购、非销售类的出入库（如盘点调整、赠送等）",
        "columns": {
            "io_id": "出入库单ID（主键）",
            "io_date": "出入库日期",
            "status": "状态",
            "so_id": "单号",
            "type": "类型（入库/出库）",
            "f_status": "财务状态",
            "warehouse": "仓库名称",
            "receiver_name": "收货人",
            "receiver_mobile": "收货人手机号",
            "receiver_state": "收货省份",
            "receiver_city": "收货城市",
            "receiver_district": "收货区县",
            "receiver_address": "收货地址",
            "wh_id": "仓库ID",
            "remark": "备注",
            "modified": "最后修改时间",
            "created": "创建时间",
            "labels": "标签",
            "wms_co_id": "仓库公司ID",
            "creator_name": "创建人",
            "wave_id": "波次ID",
            "l_id": "运单号",
            "lc_id": "物流公司ID",
            "logistics_company": "物流公司名称",
            "ts": "时间戳",
        },
        "relations": {},
        "common_queries": [
            "按类型统计出入库: GROUP BY type",
        ],
    },
    "t_jst_purchaseout": {
        "description": "采购退货出库单表，记录退回给供应商的出库信息",
        "columns": {
            "io_id": "出库单ID（主键）",
            "io_date": "出库日期",
            "created_po_id": "来源采购单ID",
            "status": "出库状态",
            "so_id": "单据号",
            "f_status": "财务状态",
            "warehouse": "仓库名称",
            "receiver_name": "收货人",
            "receiver_mobile": "收货人手机号",
            "receiver_state": "收货省份",
            "receiver_city": "收货城市",
            "receiver_district": "收货区县",
            "receiver_address": "收货地址",
            "wh_id": "仓库ID",
            "remark": "备注",
            "modified": "最后修改时间",
            "po_id": "关联采购单ID",
            "wms_co_id": "仓库公司ID",
            "seller_id": "供应商ID",
            "seller_name": "供应商名称",
            "labels": "标签",
            "logistics_company": "物流公司名称",
            "lc_id": "物流公司ID",
            "l_id": "运单号",
            "creator_name": "创建人",
        },
        "relations": {
            "t_jst_supplier": "JOIN ON t_jst_purchaseout.seller_id = t_jst_supplier.supplier_id",
        },
        "common_queries": [
            "查询某供应商的退货记录: WHERE seller_id = ?",
        ],
    },
}

# ══════════════════════════════════════════════════════════════════════════════
# 汇总：完整 Schema（给 LLM 看）
# ══════════════════════════════════════════════════════════════════════════════

ALL_SCHEMA = {
    **SHOP_SCHEMA,
    **ORDER_SCHEMA,
    **AFTERSALE_SCHEMA,
    **INVENTORY_SCHEMA,
    **PRODUCT_SCHEMA,
    **OUTBOUND_SCHEMA,
    **INBOUND_SCHEMA,
    **MASTER_DATA_SCHEMA,
    **LOGISTICS_SCHEMA,
    **ALLOCATE_SCHEMA,
    **MANUFACTURE_SCHEMA,
    **OTHER_SCHEMA,
}

# ══════════════════════════════════════════════════════════════════════════════
# 从 Schema 提取安全白名单
# ══════════════════════════════════════════════════════════════════════════════

def get_table_whitelist():
    """返回所有表的表名白名单"""
    return list(ALL_SCHEMA.keys())


def get_column_whitelist(table_name):
    """返回指定表的列名白名单"""
    table = ALL_SCHEMA.get(table_name, {})
    return list(table.get("columns", {}).keys())


def get_allowed_tables_for_join(table_name):
    """返回可与指定表 JOIN 的表列表"""
    table = ALL_SCHEMA.get(table_name, {})
    relations = table.get("relations", {})
    related_tables = list(relations.keys())
    return related_tables


# 中文关键词 → 表名映射，用于智能过滤 schema（避免每次送全部 27 张表给 LLM）
_KEYWORD_TABLE_MAP = {
    "店铺": "t_jst_shop", "站点": "t_jst_shop", "平台": "t_jst_shop", "淘宝": "t_jst_shop",
    "京东": "t_jst_shop", "抖音": "t_jst_shop", "拼多多": "t_jst_shop", "shop": "t_jst_shop",
    "订单": "t_jst_order", "order": "t_jst_order", "已发货": "t_jst_order",
    "待发货": "t_jst_order", "status": "t_jst_order",
    "订单明细": "t_jst_order_item", "订单商品": "t_jst_order_item", "item": "t_jst_order_item",
    "支付": "t_jst_order_pay", "pay": "t_jst_order_pay", "退款": "t_jst_order_pay",
    "售后": "t_jst_aftersale", "退货": "t_jst_aftersale", "aftersale": "t_jst_aftersale",
    "售后收货": "t_jst_aftersale_received",
    "库存": "t_jst_inventory", "inventory": "t_jst_inventory", "仓库": "t_jst_wms_partner",
    "SKU": "t_jst_sku", "sku": "t_jst_sku", "商品": "t_jst_item",
    "分类": "t_jst_category", "类别": "t_jst_category", "category": "t_jst_category",
    "组合商品": "t_jst_combine_sku", "组合": "t_jst_combine_sku",
    "出库": "t_jst_outbound", "outbound": "t_jst_outbound",
    "入库": "t_jst_purchasein", "采购入库": "t_jst_purchasein", "purchasein": "t_jst_purchasein",
    "采购": "t_jst_purchase", "purchase": "t_jst_purchase",
    "供应商": "t_jst_supplier", "supplier": "t_jst_supplier",
    "物流": "t_jst_logistic", "快递": "t_jst_logistic", "logistic": "t_jst_logistic",
    "物流公司": "t_jst_logistics_company",
    "调拨": "t_jst_allocate", "allocate": "t_jst_allocate",
    "生产": "t_jst_manufacture", "manufacture": "t_jst_manufacture",
    "SKU映射": "t_jst_skumap", "skumap": "t_jst_skumap",
    "分销": "t_jst_drp_partner", "drp": "t_jst_drp_partner",
    "盘点": "t_jst_inventory_count", "库存盘点": "t_jst_inventory_count",
    "打包": "t_jst_pack_inventory",
    "其他出入库": "t_jst_otherinout",
    "采购退货": "t_jst_purchaseout", "purchaseout": "t_jst_purchaseout",
    "用户": "t_jst_company_user", "员工": "t_jst_company_user",
}


def _pick_relevant_tables(user_question: str, max_tables: int = 4) -> set[str]:
    """根据用户问题中的关键词，提取最相关的表名"""
    if not user_question:
        return set()
    tables = set()
    question_lower = user_question.lower()
    for keyword, table_name in _KEYWORD_TABLE_MAP.items():
        if keyword.lower() in question_lower or keyword in user_question:
            tables.add(table_name)
    # 如果关键词没命中或者太多，限制数量
    if not tables:
        tables = {"t_jst_order", "t_jst_sku"}
    if len(tables) > max_tables:
        tables = set(list(tables)[:max_tables])
    # 补充最重要的 1 个 JOIN 关联表
    priority_joins = {'t_jst_shop', 't_jst_sku', 't_jst_inventory', 't_jst_wms_partner'}
    extra = set()
    for t in tables:
        table_info = ALL_SCHEMA.get(t, {})
        for rel_table in (table_info.get("relations") or {}):
            if rel_table in priority_joins and len(extra) < 2:
                extra.add(rel_table)
    tables.update(extra)
    return tables


def build_schema_prompt_text(user_question: str = None):
    """构建给 LLM 看的 schema 描述文本。传入 user_question 时只返回相关表，否则返回全部。"""
    lines = []
    lines.append("以下是本地 MySQL 数据库的 Schema 描述。请根据用户问题，选择合适的表和字段生成查询。")
    lines.append("")
    lines.append("== 重要规则 ==")
    lines.append("1. 只能使用下面列出的表名和字段名")
    lines.append("2. 只能生成 SELECT 查询")
    lines.append("3. 如果用户问的是聚合/统计类问题，使用 GROUP BY + COUNT/SUM/AVG")
    lines.append("4. 如果用户问具体明细，不要用聚合函数")
    lines.append("5. WHERE 条件中的值使用参数化（用 ? 占位），不要直接拼接字符串")
    lines.append("6. 表名必须用完整名称（如 t_jst_shop 而不是 shop）")
    lines.append("7. 优先选择最相关的表，不要做不必要的 JOIN")
    lines.append("8. 如果无法确定用哪张表，在 explanation 中说明")
    lines.append("")

    if user_question:
        relevant = _pick_relevant_tables(user_question.strip())
        tables_to_show = {k: v for k, v in ALL_SCHEMA.items() if k in relevant}
        lines.append(f"== 表结构（根据问题「{user_question[:40]}...」筛选了 {len(tables_to_show)} 张相关表）==")
    else:
        tables_to_show = ALL_SCHEMA
        lines.append("== 表结构 ==")
    lines.append("")

    for table_name, table_info in tables_to_show.items():
        lines.append(f"--- {table_name} ---")
        lines.append(f"描述: {table_info['description']}")
        lines.append("字段:")
        skip_cols = {'raw_json', 'ts', 'l', 'w', 'h', 'created_at', 'updated_at',
                     'embedding_model', 'embedding_dim', 'embedding_text_hash', 'embedding_vector_json'}
        for col_name, col_desc in table_info["columns"].items():
            if col_name not in skip_cols:
                lines.append(f"  {col_name}: {col_desc}")
        if table_info.get("relations"):
            lines.append("关联关系:")
            for rel_table, rel_sql in table_info["relations"].items():
                lines.append(f"  {rel_table}: {rel_sql}")
        if table_info.get("common_queries"):
            lines.append("常见查询:")
            for q in table_info["common_queries"]:
                lines.append(f"  - {q}")
        if table_info.get("note"):
            lines.append(f"注意: {table_info['note']}")
        lines.append("")

    return "\n".join(lines)


def build_schema_prompt_minimal(user_question: str = None) -> str:
    """极简 schema，给小模型用：只含表名+字段名+JOIN关系，不含描述和示例"""
    lines = ["Tables (field names only):", ""]
    if user_question:
        relevant = _pick_relevant_tables(user_question.strip())
        tables_to_show = {k: v for k, v in ALL_SCHEMA.items() if k in relevant}
    else:
        tables_to_show = ALL_SCHEMA

    for table_name, table_info in tables_to_show.items():
        cols = ", ".join(table_info["columns"].keys())
        lines.append(f"{table_name}: {cols}")
        if table_info.get("relations"):
            for rel_table, rel_sql in table_info["relations"].items():
                lines.append(f"  JOIN {rel_table}: {rel_sql}")
        lines.append("")
    return "\n".join(lines)


def build_table_index():
    """构建表名索引（中文关键词 → 表名），帮助 LLM 快速定位"""
    index = {}
    for table_name, table_info in ALL_SCHEMA.items():
        desc = table_info.get("description", "")
        index[table_name] = desc
    return index

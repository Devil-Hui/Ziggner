/**
 * 前端权限码 —— **唯一真源是后端** `backend/apps/rbac/constants.py` 的 PERMISSIONS。
 *
 * 本文件只做两件事：
 *   1. 把后端权限码原样导出（不做任何改名/别名，避免两套枚举漂移）；
 *   2. 提供类型，让 TS 在拼错权限码时直接报错。
 *
 * 契约测试：backend/tests/test_rbac_matrix.py::FrontendPermissionContractTests
 * 会扫描本目录与业务页面，断言"前端用到的每个权限码都存在于后端注册表"。
 *
 * 判定入口：useAdminAuth().hasPermission(code)，数据来自 GET /api/v1/rbac/me
 * （后端返回当前用户的**有效**权限点，与后端 HasPerm 判定同源）。
 */
export const PERM = {
  // 商品域
  GOODS_SPU_READ: 'goods.spu.read',
  GOODS_SPU_WRITE: 'goods.spu.write',
  GOODS_SPU_AUDIT: 'goods.spu.audit',
  GOODS_SKU_WRITE: 'goods.sku.write',
  GOODS_CATEGORY_WRITE: 'goods.category.write',
  GOODS_BRAND_WRITE: 'goods.brand.write',
  GOODS_TAG_WRITE: 'goods.tag.write',
  GOODS_MEDIA_WRITE: 'goods.media.write',
  GOODS_IMPORT_EXECUTE: 'goods.import.execute',
  GOODS_RECYCLE_RESTORE: 'goods.recycle.restore',
  GOODS_STATS_READ: 'goods.stats.read',
  GOODS_GROUP_WRITE: 'goods.group.write',
  GOODS_APPLICATION_REVIEW: 'goods.application.review',
  // 用户域
  USERS_EMAIL_TEMPLATE_READ: 'users.email_template.read',
  USERS_EMAIL_TEMPLATE_WRITE: 'users.email_template.write',
  // 订单域
  ORDER_READ: 'order.read',
  ORDER_SHIP: 'order.ship',
  ORDER_CANCEL: 'order.cancel',
  ORDER_AFTERSALE_REVIEW: 'order.aftersale.review',
  // 营销域
  PROMOTION_COUPON_WRITE: 'promotion.coupon.write',
  PROMOTION_ACTIVITY_WRITE: 'promotion.activity.write',
  // 客服域
  CS_CONVERSATION_READ: 'cs.conversation.read',
  CS_CONVERSATION_TAKEOVER: 'cs.conversation.takeover',
  CS_CONVERSATION_CLOSE: 'cs.conversation.close',
  CS_MESSAGE_WRITE: 'cs.message.write',
  // 工单域
  SUPPORT_TICKET_READ: 'support.ticket.read',
  SUPPORT_TICKET_WRITE: 'support.ticket.write',
  // 通知域
  NOTIFICATION_BROADCAST: 'notification.broadcast',
  // 权限域
  RBAC_MATRIX_READ: 'rbac.matrix.read',
  RBAC_MATRIX_WRITE: 'rbac.matrix.write',
  RBAC_USER_READ: 'rbac.user.read',
  RBAC_USER_ASSIGN: 'rbac.user.assign',
  RBAC_AUDIT_READ: 'rbac.audit.read',
} as const

export type PermCode = (typeof PERM)[keyof typeof PERM]

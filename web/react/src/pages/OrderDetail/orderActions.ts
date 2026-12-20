/**
 * 订单详情页操作可见性与退款契约 —— 单一事实来源。
 * 与后端 apps/payment/serializers.py:RefundStatusSerializer 字段集一一对应。
 */
import { Business, orderTone, type OrderStatus } from '../../theme/business'
import { Color } from '../../theme/tokens'

/** 订单状态色只来自 Business.OrderStatus，禁止本地散落 pending/processing/refunding 未知态 */
export const ORDER_STATUS_KEYS = Object.keys(Business.OrderStatus) as OrderStatus[]

const TONE_COLOR: Record<string, string> = {
  neutral: Color.text.muted,
  info: Color.status.info,
  success: Color.status.success,
  warning: Color.status.warning,
  danger: Color.status.error,
  purple: Color.primary,
}

export function orderStatusColor(status: string): string {
  return TONE_COLOR[orderTone(status as OrderStatus)] ?? Color.text.muted
}
export const REFUND_CONTRACT_FIELDS = [
  'refund_no', 'order_no', 'payment_no', 'amount', 'reason', 'status',
  'status_display', 'gateway_refund_id', 'created_at', 'updated_at',
] as const

export type RefundContractField = (typeof REFUND_CONTRACT_FIELDS)[number]

export interface RefundListItem {
  refund_no: string
  order_no: string
  payment_no: string
  amount: string
  reason: string
  status: string
  status_display: string
  gateway_refund_id: string
  created_at: string
  updated_at: string
}

/** 按真实字段 order_no 过滤，不再用不存在的 payment.order_no */
export function refundsForOrder(refunds: RefundListItem[], orderNo: string): RefundListItem[] {
  return refunds.filter(refund => refund.order_no === orderNo)
}

/** 后端 Order.cancel 仅允许 pending_payment（order/models.py:222-234） */
export function canCancelOrder(status: string): boolean {
  return status === 'pending_payment'
}

/**
 * 后端 OrderService.apply_after_sale 仅允许 delivered/completed（order/services.py:295-310）。
 * paid/shipped 直接退必被 403，故不展示退款入口；正确路径是先申请售后单。
 */
export function canApplyAfterSale(status: string): boolean {
  return status === 'delivered' || status === 'completed'
}

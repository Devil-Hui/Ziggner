import { describe, it, expect } from 'vitest'
import {
  ORDER_STATUS_KEYS, REFUND_CONTRACT_FIELDS, canApplyAfterSale, canCancelOrder,
  orderStatusColor, refundsForOrder, type RefundListItem,
} from '../orderActions'

const refund = (order_no: string): RefundListItem => ({
  refund_no: 'RF1', order_no, payment_no: 'P1', amount: '10.00',
  reason: '', status: 'succeeded', status_display: '退款成功',
  gateway_refund_id: '', created_at: '', updated_at: '',
})

describe('退款列表契约', () => {
  it('前端字段集与后端 RefundStatusSerializer 对齐', () => {
    expect([...REFUND_CONTRACT_FIELDS]).toEqual([
      'refund_no', 'order_no', 'payment_no', 'amount', 'reason', 'status',
      'status_display', 'gateway_refund_id', 'created_at', 'updated_at',
    ])
  })

  it('用真实 order_no 过滤，不再恒空', () => {
    const rows = [refund('A'), refund('B')]
    expect(refundsForOrder(rows, 'A')).toEqual([refund('A')])
    expect(refundsForOrder(rows, 'Z')).toEqual([])
  })

  it('旧字段 id / payment 不在契约内', () => {
    expect(REFUND_CONTRACT_FIELDS).not.toContain('id' as never)
    expect(REFUND_CONTRACT_FIELDS).not.toContain('payment' as never)
  })
})

describe('订单操作可见性与后端一致', () => {
  it('仅 pending_payment 可取消', () => {
    expect(canCancelOrder('pending_payment')).toBe(true)
    for (const status of ['paid', 'shipped', 'delivered', 'completed', 'cancelled']) {
      expect(canCancelOrder(status)).toBe(false)
    }
  })

  it('仅 delivered/completed 可申请售后；paid/shipped 不露必 403 的退款按钮', () => {
    expect(canApplyAfterSale('delivered')).toBe(true)
    expect(canApplyAfterSale('completed')).toBe(true)
    for (const status of ['pending_payment', 'paid', 'shipped', 'cancelled']) {
      expect(canApplyAfterSale(status)).toBe(false)
    }
  })

  it('订单状态色表与后端 OrderStatus 一致，无 pending/processing/refunding 残留', () => {
    expect([...ORDER_STATUS_KEYS].sort()).toEqual([
      'cancelled', 'completed', 'delivered', 'paid', 'pending_payment', 'shipped',
    ])
    for (const legacy of ['pending', 'processing', 'refunding', 'refunded']) {
      expect(ORDER_STATUS_KEYS).not.toContain(legacy as never)
    }
  })

  it('未知状态色兜底可观测而非崩溃', () => {
    expect(orderStatusColor('totally_unknown')).toBeTruthy()
  })
})

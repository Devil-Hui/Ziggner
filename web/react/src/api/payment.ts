// 支付 API — 对接后端 /api/payment/

import { post, get } from './request'

export interface CreatePaymentParams {
  order_no: string
  method: 'mock' | 'paypal' | 'stripe' | 'alipay'
  success_url: string
  cancel_url: string
}

export interface CreatePaymentResult {
  payment_no: string
  pay_url: string
  client_secret?: string
}

export interface PaymentStatusResult {
  paid: boolean
  status: string | null
  method: string | null
  payment_no: string | null
  amount: number | null
  currency: string | null
}

/** 与后端 RefundStatusSerializer 字段集一一对应（唯一契约） */
export interface RefundResult {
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

export interface RefundListResult {
  count: number
  results: RefundResult[]
}

export type MockPaymentScenario = 'success' | 'failure' | 'cancel' | 'timeout'

export const paymentAPI = {
  /** 发起支付，返回 pay_url 用于重定向跳转 */
  create: (params: CreatePaymentParams) =>
    post<CreatePaymentResult>('/payment/create/', params),

  completeMock: (paymentNo: string, scenario: MockPaymentScenario) =>
    post<{ status: string; payment_no?: string }>(
      `/payment/mock/${encodeURIComponent(paymentNo)}/complete/`,
      { scenario },
    ),

  /** 查询订单支付状态 */
  getStatus: (orderNo: string) =>
    get<PaymentStatusResult>(`/payment/status/${orderNo}/`),

  /** 查询当前用户的退款列表 */
  getRefunds: (page = 1) =>
    get<RefundListResult>(`/payment/refunds/?page=${page}`),
}

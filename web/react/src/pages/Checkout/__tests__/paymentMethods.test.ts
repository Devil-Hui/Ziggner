import { describe, it, expect } from 'vitest'
import { getCheckoutPaymentMethods } from '../checkoutPaymentMethods'

/** 后端 PaymentMethod.values = paypal/stripe/creem（apps/payment/models.py:15-19） */
const BACKEND_METHODS = ['paypal', 'stripe', 'creem']

describe('支付方式枚举一致性', () => {
  it('启用 creem 时前端方法集与后端一致', () => {
    expect([...getCheckoutPaymentMethods(true)].sort()).toEqual([...BACKEND_METHODS].sort())
  })

  it('关闭 creem 时只暴露 paypal/stripe', () => {
    expect([...getCheckoutPaymentMethods(false)].sort()).toEqual(['paypal', 'stripe'])
  })

  it('mock/alipay 不再出现在结算页', () => {
    for (const method of getCheckoutPaymentMethods(true)) {
      expect(['mock', 'alipay']).not.toContain(method)
    }
  })
})

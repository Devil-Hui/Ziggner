import { describe, it, expect } from 'vitest'
import { readFileSync, existsSync } from 'node:fs'
import { resolve } from 'node:path'

const src = (p: string) => resolve(process.cwd(), 'src', p)

describe('死入口与重复封装门禁', () => {
  it('MockPayment 页面与路由已移除', () => {
    expect(existsSync(src('pages/MockPayment/MockPayment.tsx'))).toBe(false)
    const router = readFileSync(src('router/index.tsx'), 'utf-8')
    expect(router).not.toContain('mock-payment')
    expect(router).not.toContain('MockPayment')
  })

  it('usePayment 第二套封装已移除', () => {
    expect(existsSync(src('hooks/usePayment.ts'))).toBe(false)
    const publicApi = readFileSync(src('api/public.ts'), 'utf-8')
    expect(publicApi).not.toContain('createPayment:')
    expect(publicApi).not.toContain('getPaymentStatus:')
    expect(publicApi).not.toContain('requestRefund:')
  })

  it('支付 API 不再暴露 mock 模拟器', () => {
    const paymentApi = readFileSync(src('api/payment.ts'), 'utf-8')
    expect(paymentApi).not.toContain('completeMock')
    expect(paymentApi).not.toContain('MockPaymentScenario')
  })

  it('订单详情不再本地乐观改状态', () => {
    const view = readFileSync(src('pages/OrderDetail/orderDetailView.ts'), 'utf-8')
    expect(view).not.toContain('markOrderCancelled')
  })
})

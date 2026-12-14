import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import styled, { keyframes } from 'styled-components'
import { Color, Radius, Spacing, FontSize } from '../../../theme/tokens'
import { useCurrency } from '../../../store/CurrencyContext'
import { resolveMediaUrl } from '../../../utils/mediaUrl'

import { useTranslation } from '../../../i18n'
// ── Types ──

export type OrderStatus =
  | 'not_ordered'   // 未下单
  | 'pending_pay'   // 待付款
  | 'paid'          // 已付款
  | 'shipped'       // 已发货
  | 'received'      // 已签收
  | 'refunding'     // 退款中

export interface ProductCardData {
  id: number
  name: string
  main_image: string
  price: string
  order_status?: string
  order_id?: number
  order_no?: string
}

export interface ProductCardProps {
  product: ProductCardData
  loading?: boolean
  imageError?: boolean
}

// ── Status config ──

const STATUS_CONFIG: Record<string, { label: string; bg: string; color: string }> = {
  not_ordered:       { label: '未下单', bg: Color.bg.sunken, color: Color.text.muted },
  pending_pay:       { label: '待付款', bg: `${Color.status.warning}1a`, color: Color.status.warning },
  pending_payment:   { label: '待付款', bg: `${Color.status.warning}1a`, color: Color.status.warning },
  paid:              { label: '已付款', bg: Color.blueSoft, color: Color.blue },
  shipped:           { label: '已发货', bg: Color.posSoft, color: Color.pos },
  delivered:         { label: '已签收', bg: Color.posSoft, color: Color.pos },
  received:          { label: '已签收', bg: Color.posSoft, color: Color.pos },
  completed:         { label: '已完成', bg: Color.posSoft, color: Color.pos },
  cancelled:         { label: '已取消', bg: Color.bg.sunken, color: Color.text.muted },
  refunding:         { label: '退款中', bg: `${Color.status.error}14`, color: Color.status.error },
}

const DEFAULT_STATUS = { label: '订单', bg: Color.bg.sunken, color: Color.text.body }

// ── Animations ──

const shimmer = keyframes`
  0% { background-position: -200% 0; }
  100% { background-position: 200% 0; }
`

// ── Styled Components ──

const Card = styled.div`
  display: flex;
  flex-direction: column;
  background: ${Color.bg.card};
  border: 1px solid ${Color.border.light};
  border-radius: ${Radius.md}px;
  overflow: hidden;
  max-width: 300px;
  min-width: 260px;
  margin-top: 8px;
`

const Body = styled.div`
  display: flex;
  padding: 10px;
  gap: 10px;
`

const Thumb = styled.div`
  width: 80px;
  height: 80px;
  border-radius: ${Radius.sm}px;
  overflow: hidden;
  flex-shrink: 0;
  background: ${Color.primaryLight};
  display: flex;
  align-items: center;
  justify-content: center;
`

const ThumbImg = styled.img`
  width: 100%;
  height: 100%;
  object-fit: cover;
`

const BrokenImgPlaceholder = styled.div`
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  color: ${Color.border.dark};
  font-size: 11px;
  gap: 4px;

  svg { width: 28px; height: 28px; opacity: 0.4; }
`

const Info = styled.div`
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
`

const Name = styled.div`
  font-size: 13px;
  font-weight: 500;
  color: ${Color.text.primary};
  line-height: 1.4;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
`

const PriceRow = styled.div`
  display: flex;
  align-items: center;
  gap: 8px;
`

const PriceSymbol = styled.span`
  font-size: 12px;
  color: ${Color.brand};
  font-weight: 600;
`

const PriceValue = styled.span`
  font-size: 16px;
  color: ${Color.brand};
  font-weight: 700;
  line-height: 1;
`

const StatusTag = styled.span<{ $bg: string; $color: string }>`
  display: inline-block;
  padding: 2px 6px;
  border-radius: 3px;
  font-size: 11px;
  font-weight: 500;
  background: ${p => p.$bg};
  color: ${p => p.$color};
  white-space: nowrap;
`

const Actions = styled.div`
  display: flex;
  border-top: 1px solid ${Color.border.light};
`

const ActionBtn = styled.button<{ $primary?: boolean }>`
  flex: 1;
  padding: 9px 0;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  border: none;
  background: transparent;
  color: ${p => p.$primary ? Color.brand : Color.text.body};
  transition: background 0.15s;
  position: relative;

  &:hover {
    background: ${p => p.$primary ? `${Color.brand}14` : Color.bg.sunken};
  }

  &:first-child::after {
    content: '';
    position: absolute;
    right: 0;
    top: 50%;
    transform: translateY(-50%);
    width: 1px;
    height: 16px;
    background: ${Color.border.light};
  }
`

// ── Skeleton ──

const SkeletonBlock = styled.div`
  background: linear-gradient(90deg, ${Color.primaryLight} 25%, ${Color.border.light} 50%, ${Color.primaryLight} 75%);
  background-size: 200% 100%;
  animation: ${shimmer} 1.5s infinite;
  border-radius: 4px;
`

const SkeletonThumb = styled(SkeletonBlock)`
  width: 80px;
  height: 80px;
`

const SkeletonLine = styled(SkeletonBlock)<{ $w: string }>`
  width: ${p => p.$w};
  height: 14px;
`

const SkeletonCard = () => (
  <Card>
    <Body>
      <SkeletonThumb />
      <Info>
        <SkeletonLine $w="80%" />
        <SkeletonLine $w="40%" />
        <SkeletonLine $w="30%" />
      </Info>
    </Body>
    <Actions>
      <ActionBtn disabled style={{ color: Color.border.dark }}>View product</ActionBtn>
      <ActionBtn disabled style={{ color: Color.border.dark }}>View order</ActionBtn>
    </Actions>
  </Card>
)

// ── Broken Image Icon ──

const BrokenImageIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
    <rect x="3" y="3" width="18" height="18" rx="2" ry="2" />
    <circle cx="8.5" cy="8.5" r="1.5" />
    <polyline points="21 15 16 10 5 21" />
    <line x1="3" y1="3" x2="21" y2="21" stroke={Color.status.error} strokeWidth="1.5" />
  </svg>
)

// ── Component ──

export default function ProductCard({
  product, loading = false, imageError = false }: ProductCardProps) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { format } = useCurrency()
  const statusCfg = product.order_status ? (STATUS_CONFIG[product.order_status] ?? DEFAULT_STATUS) : null
  const [imgErr, setImgErr] = useState(false)

  if (loading) return <SkeletonCard />

  const displayImgErr = imageError || imgErr

  return (
    <Card>
      <Body>
        <Thumb>
          {displayImgErr ? (
            <BrokenImgPlaceholder>
              <BrokenImageIcon />
              {t('i18nMigration.common.imageLoadFailed')}
            </BrokenImgPlaceholder>
          ) : (
            <ThumbImg
              src={resolveMediaUrl(product.main_image) || product.main_image || undefined}
              alt={product.name}
              loading="lazy"
              onError={() => setImgErr(true)}
            />
          )}
        </Thumb>
        <Info>
          <Name>{product.name}</Name>
          <PriceRow>
            <PriceValue>{format(Number(product.price))}</PriceValue>
            {statusCfg && (
              <StatusTag $bg={statusCfg.bg} $color={statusCfg.color}>
                {statusCfg.label}
              </StatusTag>
            )}
          </PriceRow>
        </Info>
      </Body>
      <Actions>
        <ActionBtn $primary onClick={() => navigate(`/product/${product.id}`)}>
          {t('i18nMigration.store.chat.viewProduct')}
        </ActionBtn>
        <ActionBtn onClick={() => {
          if (product.order_no) {
            navigate(`/order/${product.order_no}`)
          }
        }}>
          {t('i18nMigration.store.chat.viewOrder')}
        </ActionBtn>
      </Actions>
    </Card>
  )
}

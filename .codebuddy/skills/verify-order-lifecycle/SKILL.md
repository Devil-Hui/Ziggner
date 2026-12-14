---
name: verify-order-lifecycle
description: "Verify Order status transitions against the TLA+ model in docs/formal/order_lifecycle. Use when changing backend/apps/order/models.py Order.pay/ship/deliver/complete/cancel or OrderStatus values."
---

# Verify Order lifecycle

## When this applies
A change touches any of:
- `backend/apps/order/models.py` — `OrderStatus`, `Order.pay`, `ship`, `deliver`, `complete`, `cancel`
- Task code that calls those methods (`apps/order/tasks.py`, `apps/order/services.py`, `apps/order/admin_views.py`)

## Property (plain words)
An order that has been paid can never become `cancelled` — `cancel()` is guarded to `pending_payment` only; paid orders go through refund instead. `status` must only take a declared `OrderStatus` value.

## How to run
```sh
<statechart skill dir>/scripts/statechart docs/formal/order_lifecycle/OrderLifecycle.tla \
  --config docs/formal/order_lifecycle/OrderLifecycle.cfg --out /tmp/order-chart-<n>
```

Same toolchain caveat as the SPU skill: model syntax was checked with statechart, but **TLC was NOT run** at the sync commit because Java/TLC were unavailable. Treat as reviewed-but-unverified until a green TLC run is recorded here.

## When a change touches covered code
1. Diff the method guards against the `.tla` transitions; update the model first if guards changed.
2. Run the command; read any counterexample with the `statechart` skill.
3. A `breaks` mark on `PaidNeverCancelled` means a real regression — report it; do not weaken the invariant.
4. Advance the sync commit only after the model is confirmed in sync and TLC is green.

## What this does NOT cover
`PaymentStatus` / `RefundStatus` substates, stock restoration correctness, coupon release, Celery retry ordering, and concurrent payments. Those need their own targets.

## Coverage record
- Files: `backend/apps/order/models.py` (Order methods + OrderStatus)
- Last confirmed in sync at commit: `ad2cce3`
- TLC status: NOT RUN (toolchain missing). No verification claim until a green run is recorded here.

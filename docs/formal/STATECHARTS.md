# State charts — hand-authored from code guards

These charts are derived by reading the exact guard sets in the model methods. They are **not** produced by `/statechart`, because that tool needs TLC/Java, unavailable here (Node 22.16 < 22.18, no Java). Re-run `/statechart` on the `.tla` files once the toolchain is installed; the charts below are the expected shape and the models are syntax-checked.

## SPU lifecycle — `backend/apps/goods/models.py`

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> submitted : submit_for_review (DRAFT allowed; physical needs image)
    rejected --> submitted : submit_for_review
    off_sale --> submitted : submit_for_review
    submitted --> approved : approve (leader)
    submitted --> rejected : reject (leader)
    draft --> on_sale : put_on_sale
    approved --> on_sale : put_on_sale
    off_sale --> on_sale : put_on_sale
    suspended --> on_sale : resume / put_on_sale
    on_sale --> suspended : suspend
    on_sale --> off_sale : put_off_sale
    suspended --> off_sale : put_off_sale
    approved --> off_sale : put_off_sale
    note right of submitted
      D1 invariant: submitted_by must be set
    end note
    note right of approved
      reviewed_by must be set
    end note
```

Guards verified against code lines 378–466 of `backend/apps/goods/models.py`:
- `submit_for_review`: from `draft`/`rejected`/`off_sale`; physical goods require an active/pending image unless virtual.
- `approve`/`reject`: only from `submitted`.
- `put_on_sale`: from `draft`/`approved`/`off_sale`/`suspended`.
- `put_off_sale`: from `on_sale`/`suspended`/`approved`.
- `suspend`: only `on_sale`; `resume`: only `suspended`.

## Order lifecycle — `backend/apps/order/models.py`

```mermaid
stateDiagram-v2
    [*] --> pending_payment
    pending_payment --> paid : pay (payment webhook / mock)
    pending_payment --> cancelled : cancel (also restores stock + releases coupon)
    paid --> shipped : ship (creates Shipment)
    shipped --> delivered : deliver
    delivered --> completed : complete (celery auto-complete)
    note right of cancelled
      paid orders can NEVER cancel; refund path instead
    end note
```

Guards verified against code lines 156–230: `pay` from `pending_payment` only; `ship` from `paid`; `deliver` from `shipped`; `complete` from `delivered`; `cancel` from `pending_payment` only.

## Most important user flows (as requested)

### Customer purchase
```mermaid
flowchart LR
    A[Browse shop] --> B[Add to cart]
    B --> C[Checkout]
    C --> D[Payment pending]
    D -->|success| E[Paid]
    D -->|timeout| F[Cancelled + stock restored]
    E --> G[Shipped]
    G --> H[Delivered]
    H --> I[Completed]
```

### Product moderation
```mermaid
flowchart LR
    A[Member creates draft] --> B[Submit for review]
    B --> C{Leader}
    C -->|approve| D[Approved]
    C -->|reject| E[Rejected -> resubmit]
    D --> F[On sale]
    F --> G[Suspend / Off sale]
```

## Next step to make these verified
Install Java 11+ and `tla2tools.jar` (or a Node ≥22.18 + mise), then run `/statechart` on the two `.tla` files. The generated charts replace the hand-authored ones and the `breaks` paths become evidence, not inference.

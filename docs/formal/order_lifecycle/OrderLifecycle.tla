---- MODULE OrderLifecycle ----
(* Model of backend/apps/order/models.py Order state transitions.
   Guard sets copied from pay/ship/deliver/complete/cancel methods.
   Scope: OrderStatus only; payment/refund substate modeled separately in code.
   cancel is allowed ONLY from pending_payment (paid orders need refund). *)
EXTENDS TLC

VARIABLE status

Statuses == {"pending_payment", "paid", "shipped", "delivered", "completed", "cancelled"}
EndStates == {"completed", "cancelled"}

Init == status = "pending_payment"

Pay == status = "pending_payment" /\ status' = "paid"
Ship == status = "paid" /\ status' = "shipped"
Deliver == status = "shipped" /\ status' = "delivered"
Complete == status = "delivered" /\ status' = "completed"
Cancel == status = "pending_payment" /\ status' = "cancelled"

Next == Pay \/ Ship \/ Deliver \/ Complete \/ Cancel

NoOp == status \in EndStates /\ UNCHANGED status
FullNext == Next \/ NoOp
Spec == Init /\ [][FullNext]_status

\* ---- Invariants ----
ValidStatus == status \in Statuses
\* A paid or later order can never become cancelled (guards forbid it).
PaidNeverCancelled == ~(status \in {"paid", "shipped", "delivered", "completed"} /\ status = "cancelled")
====

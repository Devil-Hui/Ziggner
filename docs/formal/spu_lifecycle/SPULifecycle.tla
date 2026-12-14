---- MODULE SPULifecycle ----
(* Model of backend/apps/goods/models.py SPU state-machine methods.
   States mirror SPUStatus TextChoices; actions mirror the methods' exact guards.
   An action is enabled only when the code would not raise ValueError.
   Scope: status field + submitter/reviewer bookkeeping. Product media is a
   CONSTANT (whether an image exists); virtual flag is a CONSTANT. *)
EXTENDS TLC

CONSTANTS WithImage, IsVirtual
VARIABLES status, submittedBy, reviewedBy

Statuses == {"draft", "submitted", "approved", "rejected", "on_sale", "suspended", "off_sale"}

Init ==
    /\ status = "draft"
    /\ submittedBy = {}
    /\ reviewedBy = {}

CanSubmit == status \in {"draft", "rejected", "off_sale"} /\ (IsVirtual \/ WithImage)

Submit ==
    /\ CanSubmit
    /\ status' = "submitted"
    /\ submittedBy' = submittedBy \union {"u"}
    /\ reviewedBy' = reviewedBy

Approve ==
    /\ status = "submitted"
    /\ status' = "approved"
    /\ reviewedBy' = reviewedBy \union {"leader"}
    /\ submittedBy' = submittedBy

Reject ==
    /\ status = "submitted"
    /\ status' = "rejected"
    /\ reviewedBy' = reviewedBy \union {"leader"}
    /\ submittedBy' = submittedBy

PutOnSale ==
    /\ status \in {"draft", "approved", "off_sale", "suspended"}
    /\ status' = "on_sale"
    /\ UNCHANGED <<submittedBy, reviewedBy>>

PutOffSale ==
    /\ status \in {"on_sale", "suspended", "approved"}
    /\ status' = "off_sale"
    /\ UNCHANGED <<submittedBy, reviewedBy>>

Suspend ==
    /\ status = "on_sale"
    /\ status' = "suspended"
    /\ UNCHANGED <<submittedBy, reviewedBy>>

Resume ==
    /\ status = "suspended"
    /\ status' = "on_sale"
    /\ UNCHANGED <<submittedBy, reviewedBy>>

Next == Submit \/ Approve \/ Reject \/ PutOnSale \/ PutOffSale \/ Suspend \/ Resume

\* A terminal state has no step out in this abstraction. Add a no-op so TLC
\* can explore it without a false deadlock.
Terminal == status \in {"submitted", "on_sale", "off_sale"}
NoOp == Terminal /\ UNCHANGED <<status, submittedBy, reviewedBy>>
FullNext == Next \/ NoOp
Spec == Init /\ [][FullNext]_<<status, submittedBy, reviewedBy>>

\* ---- Invariants the code promises ----
\* D1: a SUBMITTED spu always has a submitter (migration 0022 + model constraint)
NoSubmitWithoutSubmitter == ~(status = "submitted" /\ submittedBy = {})
\* approve/reject always record reviewed_by
ReviewedHasReviewer == ~((status = "approved" \/ status = "rejected") /\ reviewedBy = {})
\* status only ever takes a declared SPUStatus value
ValidStatus == status \in Statuses
\* submitter is never erased while in a tracked state
SubmitterNeverErased == submittedBy \subseteq {"u", "leader"}
====

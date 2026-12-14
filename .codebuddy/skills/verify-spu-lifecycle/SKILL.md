---
name: verify-spu-lifecycle
description: "Verify SPU status transitions against the TLA+ model in docs/formal/spu_lifecycle. Use when changing backend/apps/goods/models.py SPU state methods, SPUStatus values, or submit/approve/reject/shelf logic."
---

# Verify SPU lifecycle

## When this applies
A change touches any of:
- `backend/apps/goods/models.py` — `SPUStatus`, `SPU.submit_for_review`, `approve`, `reject`, `put_on_sale`, `put_off_sale`, `suspend`, `resume`
- `backend/apps/goods/migrations/0022_spu_multilingual_fields.py` or any migration adding a status-related field/constraint

## Property (plain words)
A product in `submitted` state must always have a submitter recorded; `approved`/`rejected` must always have a reviewer; `status` must only take a declared `SPUStatus` value. Breaking the first is the D1 bug that migration 0022 and the runtime guard were added to prevent.

## How to run
The model is `docs/formal/spu_lifecycle/SPULifecycle.tla` with config `SPULifecycle.cfg`.

```sh
# statechart checks TLC and draws the state chart into a NEW empty folder
<statechart skill dir>/scripts/statechart docs/formal/spu_lifecycle/SPULifecycle.tla \
  --config docs/formal/spu_lifecycle/SPULifecycle.cfg --out /tmp/spu-chart-<n>
```

Toolchain: statechart needs Node 22.18+/23.6+, Bun, or Deno, plus Java 11+ and `tla2tools.jar` (statechart installs via mise when available, or set `JAVA` and `TLA2TOOLS`). **At the sync commit below, this toolchain was NOT available in the operator's environment (Node 22.16, no Java), so the model was syntax-checked with statechart but TLC was NOT run. Treat the model as reviewed-but-unverified until TLC runs.**

## When a change touches covered code
1. Compare the method guards in `models.py` with the guard expressions in the `.tla` file. Every changed guard must be reflected in the model before you proceed.
2. Run the command. Read the chart with the `statechart` skill; a `breaks` mark means the invariant fails with a shortest path.
3. If an invariant breaks, report the counterexample in code terms (which method call sequence). Do not weaken the invariant to make it pass.
4. Move the sync commit below only after confirming the model still describes the code.

## What this does NOT cover
Product media existence (modeled as CONSTANT `WithImage`), virtual-product flag, timestamps, `submitted_by` identity semantics beyond "recorded", concurrent DB writes, and the on-sale → order interaction.

## Coverage record
- Files: `backend/apps/goods/models.py` (SPU methods + SPUStatus)
- Last confirmed in sync at commit: `ad2cce3` (model file written here; not yet run with TLC)
- TLC status: NOT RUN (toolchain missing). Do not claim model verification until a green TLC run is recorded here with the tool version.

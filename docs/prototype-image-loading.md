# Prototype: hero image loading options (throwaway)

Decision the prototype existed to make: after shrinking the three hero images from 5.15 MB to 112 KB with WebP, do we need blur-up or IntersectionObserver deferral on top?

## Variants (one switcher, labeled A/B/C)
- **A — WebP direct**: `<img src=webp>` — shipped in `d95aac0`.
- **B — blur-up**: tiny inline SVG placeholder, swap to WebP on load.
- **C — IO deferred**: `IntersectionObserver` sets `src` when the card nears the viewport.

## Evidence (measured, not claimed)
- Screenshots: `_prototype/prototype-combined.png` (three variants stacked). All three render the same final image at the same size — visually identical.
- Transfer per variant after warm cache: **115,416 bytes** in all three.
- Production trace before fix: 5,683 KB images, slowest single image 4.9 s, FCP 2.26 s.
- After fix: 365 KB total measured images (including clip/journey/logo), hero images 112 KB.

## Recommendation
**A (direct WebP)**. B and C add runtime complexity with zero byte or visual gain at these sizes. The original problem was oversized assets, not load order. Keep the fix minimal.

## Tradeoffs
- C would help if the images were still ~1.8 MB each; they are 25–44 KB now.
- B smooths perceived load on slow connections, but a 25 KB WebP decodes in a frame; blur-up is noise.

## Prototype is throwaway
Scratch path: `d:/下载/浏览器下载/change/_prototype/`. Not in production source. The shipped change is only the WebP derivatives and the import swap in `d95aac0`.

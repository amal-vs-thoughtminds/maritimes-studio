import type { CSSProperties } from "react";

import { cx } from "@/components/ui";

export const NAME = "Acqua Forge";
export const TAGLINE = "Maritime agent studio";

/** The ThoughtMinds mark, traced from the brand file on a 200 × 200 grid: the ring opening into its channel
 *  (outer circle r 97, inner r 61.66, a channel as wide as the inner radius, shoulders rounded at r 32) and the
 *  star at its centre (its tips rounded by a 6.5 stroke). */
export const MARK_PATH =
  "M69.17 191.97A97 97 0 1 1 130.83 191.97L130.83 172.06A32 32 0 0 1 141.363 148.328A61.66 61.66 0 1 0 58.637 148.328A32 32 0 0 1 69.17 172.06Z";
export const STAR_PATH =
  "M100 71.775C112 95.4 107.5 90.9 131.125 102.9C107.5 114.9 112 110.4 100 134.025C88 110.4 92.5 114.9 68.875 102.9C92.5 90.9 88 95.4 100 71.775Z";

export function BrandMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 200 200" className={className} fill="currentColor" aria-hidden>
      <path d={MARK_PATH} />
      <path d={STAR_PATH} stroke="currentColor" strokeWidth={6.5} strokeLinejoin="round" />
    </svg>
  );
}

/** The logo: the mark on its white tile, the name, and "Maritime agent studio" in small letters below it.
 *  Sized in em, so the opening animation can show the very same logo large and fly it here. */
export function BrandLockup({ className, style, target }: { className?: string; style?: CSSProperties; target?: boolean }) {
  return (
    <span className={cx("brand-lockup", className)} style={style} data-brand={target ? "target" : undefined}>
      <span className="brand-tile"><BrandMark className="brand-mark" /></span>
      <span className="brand-words">
        <span className="brand-name">{NAME}</span>
        <span className="brand-tag">{TAGLINE}</span>
      </span>
    </span>
  );
}

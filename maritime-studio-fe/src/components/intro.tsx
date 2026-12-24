"use client";
import { useEffect, useRef, useState } from "react";

import { MARK_PATH, NAME, STAR_PATH, TAGLINE } from "@/components/brand";
import { cx } from "@/components/ui";

// The opening, every time the studio is opened or reloaded (moving between its pages does not replay it): a
// ship's anchor draws itself, turns into the ThoughtMinds mark (its arms swing over and close into the ring, its
// shank and eye fold into the star, the channel opens), the name comes in, and the logo flies to its place in the
// sidebar. A click skips it. Skipped when the system asks for reduced motion, unless the address has `?intro`.

/** Runs in <head> before the first paint, so the page never flashes before the opening. */
export const INTRO_SCRIPT = `try{var h=document.documentElement,f=/[?&]intro\\b/.test(location.search);if(!f&&matchMedia("(prefers-reduced-motion: reduce)").matches){h.classList.add("intro-seen")}else{h.classList.add("intro-on");window.__introAt=performance.now()}}catch(e){}`;

declare global {
  interface Window {
    __introAt?: number;
  }
}

// The anchor draws itself by CSS alone (before React is ready); each step after it, in ms after the first one.
const DRAWN_BY = 950;
const STEPS = { tile: 0, morph: 380, mark: 1130, words: 1280, fly: 2080, done: 2830 } as const;
type Step = keyof typeof STEPS;

export function Intro() {
  const [reached, setReached] = useState<Step[]>([]);
  const [gone, setGone] = useState(false);
  const [skipping, setSkipping] = useState(false);
  const lockup = useRef<HTMLDivElement>(null);
  const tile = useRef<HTMLSpanElement>(null);
  const words = useRef<HTMLSpanElement>(null);
  const timers = useRef<number[]>([]);

  useEffect(() => {
    const html = document.documentElement;
    if (!html.classList.contains("intro-on")) {
      setGone(true);
      return;
    }
    const reach = (step: Step) => setReached((r) => (r.includes(step) ? r : [...r, step]));
    const begin = Math.max((window.__introAt ?? performance.now()) + DRAWN_BY, performance.now() + 60);
    const at = (step: Step, run: () => void) =>
      timers.current.push(window.setTimeout(run, begin + STEPS[step] - performance.now()));
    at("tile", () => reach("tile"));
    at("morph", () => reach("morph"));
    at("mark", () => reach("mark"));
    at("words", () => {
      const box = lockup.current;
      if (box && words.current) {
        const gap = parseFloat(getComputedStyle(box).fontSize) * 0.7;
        box.style.setProperty("--recenter", `${(words.current.offsetWidth + gap) / 2}px`);
      }
      reach("words");
    });
    at("fly", () => {
      reach("fly");
      flyToTarget(lockup.current, tile.current);
    });
    at("done", () => {
      html.classList.remove("intro-on");
      setGone(true);
    });
    const pending = timers.current;
    return () => pending.forEach((t) => clearTimeout(t));
  }, []);

  const skip = () => {
    if (skipping) return;
    timers.current.forEach((t) => clearTimeout(t));
    setSkipping(true);
    window.setTimeout(() => {
      document.documentElement.classList.remove("intro-on");
      setGone(true);
    }, 280);
  };

  if (gone) return null;
  return (
    <div className={cx("intro", ...reached.map((s) => `p-${s}`), skipping && "p-skip")} aria-hidden onClick={skip}>
      <div className="intro-backdrop" />
      <div className="intro-lockup" ref={lockup}>
        <span className="brand-tile" ref={tile}>
          <svg viewBox="0 0 200 200" className="intro-svg">
            <g className="i-anchor">
              <g className="i-shank"><rect className="i-bar" x="93.75" y="62.5" width="12.5" height="100" rx="6.25" /></g>
              <path className="i-arms" d="M156.25 100A56.25 56.25 0 0 1 43.75 100" pathLength={1} />
              <circle className="i-ring" cx="100" cy="101.3" r="79.33" pathLength={100} />
              <rect className="i-slot" x="69.17" y="150" width="61.66" height="52" />
              <path className="i-stock" d="M81.25 93.75H118.75" pathLength={1} />
              <path className="i-barbs" d="M143.75 106.25 156.25 100M43.75 100 56.25 106.25" pathLength={1} />
              <circle className="i-eye" cx="100" cy="50" r="12.5" pathLength={1} />
            </g>
            <path className="i-final" d={MARK_PATH} />
            <path className="i-star" d={STAR_PATH} />
          </svg>
        </span>
        <span className="brand-words intro-words" ref={words}>
          <span className="brand-name">{NAME}</span>
          <span className="brand-tag">{TAGLINE}</span>
        </span>
      </div>
    </div>
  );
}

/** The logo flies from the middle of the screen to the one in the sidebar (or the header on a phone): the same
 *  logo, sized in em, so scaling the big one down lands it exactly on the small one. */
function flyToTarget(box: HTMLElement | null, tile: HTMLElement | null) {
  const target = [...document.querySelectorAll<HTMLElement>('[data-brand="target"] .brand-tile')]
    .map((el) => el.getBoundingClientRect())
    .find((r) => r.width > 0);
  if (!box || !tile || !target) return;
  const from = tile.getBoundingClientRect();
  const shift = parseFloat(box.style.getPropertyValue("--recenter")) || 0;
  const dx = target.left - from.left - shift;
  const dy = target.top - from.top;
  const scale = target.width / from.width;
  box.animate(
    [{ transform: `translate(${-shift}px, 0px) scale(1)` }, { transform: `translate(${dx}px, ${dy}px) scale(${scale})` }],
    { duration: 720, easing: "cubic-bezier(.65,0,.35,1)", fill: "forwards" },
  );
}

"use client";
// What is needed rarely stands behind one small button, so that the page shows only what is needed now. The children are plain buttons and links (MenuItem);
// one press does it and closes the menu. Keyboard: Enter opens, the arrows move, Escape or Tab closes. While it is open the page's single-key shortcuts are off (lib/keys.ts dialogOpen).
import { useEffect, useRef, useState, type ReactNode } from "react";
import { noRepeat } from "@/lib/keys";

const Dots = () => <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.9" /><circle cx="12" cy="12" r="1.9" /><circle cx="19" cy="12" r="1.9" /></svg>;

/** `text`: the button says it in words; without it the button is three dots and `label` is what a screen reader hears. */
export function Menu({ label, text, left, testId, children }: { label: string; text?: string; /** opens to the right, for a button at the left edge */ left?: boolean; testId?: string; children: ReactNode }) {
  const [open, setOpen] = useState(false), root = useRef<HTMLSpanElement>(null), button = useRef<HTMLButtonElement>(null);
  const items = () => [...root.current!.querySelectorAll<HTMLElement>("[role^=menuitem]:not(:disabled)")];
  useEffect(() => {
    if (!open) return;
    items()[0]?.focus({ preventScroll: true }); root.current?.querySelector("[role=menu]")?.scrollIntoView({ block: "nearest" });
    const shut = (back: boolean) => { setOpen(false); if (back) button.current?.focus(); };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); shut(true); return; }
      if (e.key === "Tab") { shut(true); return; }
      const all = items(), at = all.indexOf(document.activeElement as HTMLElement), to = { ArrowDown: at + 1, ArrowUp: at < 0 ? all.length - 1 : at - 1 + all.length, Home: 0, End: all.length - 1 }[e.key];
      if (to !== undefined) { e.preventDefault(); all[to % all.length]?.focus(); }
    };
    const away = (e: PointerEvent) => { if (!root.current?.contains(e.target as Node)) shut(false); };
    addEventListener("keydown", key, true); addEventListener("pointerdown", away, true);
    return () => { removeEventListener("keydown", key, true); removeEventListener("pointerdown", away, true); };
  }, [open]);
  return <span className={"menu" + (left ? " left" : "")} ref={root} data-menu={open ? "" : undefined} onKeyDown={noRepeat /* Enter held down opens the menu and must not press its first item */}>
    <button type="button" ref={button} className={text ? "mini" : "dotsb"} aria-haspopup="menu" aria-expanded={open} aria-label={text ? undefined : label} title={text ? undefined : label} onClick={(e) => { if (e.detail < 2) setOpen(!open); }} data-testid={testId}>{text ?? <Dots />}</button>
    {/* after the item has done its work: the cursor goes back to the button, unless the item puts it somewhere else */}
    {open && <span role="menu" aria-label={label} className="pop" onClick={(e) => { if ((e.target as Element).closest("[role^=menuitem]")) { setOpen(false); button.current?.focus(); } }}>{children}</span>}
  </span>;
}

/** `on`: something that is switched on and off. `hint`: its key, or one short line. */
export function MenuItem({ on, hint, children, ...rest }: { on?: boolean; hint?: string } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type="button" role={on === undefined ? "menuitem" : "menuitemcheckbox"} aria-checked={on} {...rest}><span className="tick" aria-hidden="true">{on ? "✓" : ""}</span><span>{children}{hint && <small>{hint}</small>}</span></button>;
}
export const MenuLink = ({ href, children }: { href: string; children: ReactNode }) => <a role="menuitem" className="btn" href={href}><span className="tick" aria-hidden="true" /><span>{children}</span></a>;

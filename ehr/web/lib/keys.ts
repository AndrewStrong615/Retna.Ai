// One rule for every single-key and global shortcut (J / K next-previous patient, N see next, / and Ctrl/Cmd K search,
// 1-3 review answers, Ctrl/Cmd Enter sign). A shortcut must never compete with what the user is doing, so it does
// nothing when:
//   - the key event was already handled (defaultPrevented) or is part of an IME composition;
//   - the user is typing: an input, textarea, select or contenteditable element has the key (letters stay letters);
//   - a dialog is open (the sign confirmation, the search box, a panel): the dialog owns the keyboard;
//   - the page said it is busy (signing in flight) or that leaving needs a question first (unsaved edits).
// Found 2026-12-18: on the PR 82 build, K with "Review & sign" open switched to the previous patient behind the dialog.

export function typingIn(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  if (!el || !el.tagName) return false;
  return /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable || !!el.closest?.("[contenteditable=''],[contenteditable=true]");
}

/** A held key gives one answer: for the buttons of a dialog. */
export const noRepeat = (e: { repeat: boolean; key: string; preventDefault: () => void }) => { if (e.repeat && (e.key === "Enter" || e.key === " ")) e.preventDefault(); };

// An open modal dialog anywhere on the page (portals included), or an open menu (components/encounter/Menu.tsx).
export const dialogOpen = () => typeof document !== "undefined" && !!document.querySelector("[aria-modal=true],[data-menu]");

type Opts = { allowTyping?: boolean; allowModifiers?: boolean };
// true = leave the key alone. allowTyping: the shortcut also works from inside a field (Ctrl/Cmd K, Ctrl/Cmd Enter).
export function shortcutBlocked(e: KeyboardEvent, o: Opts = {}): boolean {
  if (e.defaultPrevented || e.isComposing || (e.repeat && !o.allowModifiers)) return true;   // holding J does not race through the list
  if (!o.allowModifiers && (e.ctrlKey || e.metaKey || e.altKey)) return true;
  if (!o.allowTyping && typingIn(e.target)) return true;
  if (dialogOpen()) return true;
  if (busy) return true;
  return false;
}

// Set by a page while something must not be interrupted (a signature being submitted).
let busy = false;
export const setBusy = (b: boolean) => { busy = b; };

// What would be lost by leaving the page right now. A page (or a part of it, such as the reads of today's scans) registers a function that answers with
// the question to ask, "" = nothing to lose. Every way out asks these same questions, once: J / K and the search box (mayLeave), a link on the page
// (the click below, the only one an iPad has: Safari there never asks by itself), and closing, reloading or going back (the browser's own question).
type Question = () => string;
const questions = new Set<Question>();
export const askBeforeLeaving = (q: Question) => { questions.add(q); return () => { questions.delete(q); }; };
const toAsk = () => [...questions].map((q) => q()).filter(Boolean);
export const wouldLose = () => toAsk().length > 0;
// After a yes the browser must not ask a second time. The yes is for this one departure: it is used up at once, so a page that stays after all, or that the
// Back button brings back, asks again.
let agreedAt = -Infinity;
export const leaveAnyway = () => { agreedAt = performance.now(); };   // also: nothing on the page can or need be kept (visit cancelled, all saved, session over)
const agreed = () => performance.now() - agreedAt < 3000;
export function askLeave(): boolean {
  const all = toAsk();
  if (!all.every((q) => confirm(q))) return false;
  if (all.length) leaveAnyway();
  return true;
}
// for shortcuts: while the page is busy (a signature on its way) they do nothing at all
export const mayLeave = () => !busy && askLeave();
if (typeof window !== "undefined") {
  addEventListener("beforeunload", (e: BeforeUnloadEvent) => { if (!agreed() && wouldLose()) { e.preventDefault(); e.returnValue = ""; } });
  addEventListener("click", (e: MouseEvent) => {   // on the window: after every handler of the page, which may have dealt with the click itself
    const a = (e.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
    if (!a || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;   // handled already, or it opens somewhere else
    if ((a.target && a.target !== "_self") || a.hasAttribute("download") || !/^https?:$/.test(a.protocol) || a.getAttribute("href")!.startsWith("#")) return;
    if (!askLeave()) e.preventDefault();
  });
}

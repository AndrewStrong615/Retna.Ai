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

// An open modal dialog anywhere on the page (portals included).
export const dialogOpen = () => typeof document !== "undefined" && !!document.querySelector("[aria-modal=true]");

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

// Set by a page with work that would be lost by leaving: navigation shortcuts ask it first. Returns true = OK to leave.
let leaveGuard: (() => boolean) | null = null;
export const setLeaveGuard = (g: (() => boolean) | null) => { leaveGuard = g; };
// Once the user agreed to leave, the page's own "leave site?" prompt is skipped (one question, not two).
let agreed = false;
// A part of the page that holds unsaved words of its own (the reads of today's scans): asked after the page itself. Returns true = OK to leave.
const alsoAsk = new Set<() => boolean>();
export const askBeforeLeaving = (g: () => boolean) => { alsoAsk.add(g); };
export const leaveAgreed = () => agreed;
export const leaveAnyway = () => { agreed = true; };   // the visit was cancelled: nothing on the page can be kept
export function mayLeave(): boolean {
  if (busy) return false;
  if (!leaveGuard && !alsoAsk.size) return true;
  const ok = (!leaveGuard || leaveGuard()) && [...alsoAsk].every((g) => g());
  agreed = ok;
  return ok;
}

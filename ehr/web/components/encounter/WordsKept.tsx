// One line under the dictation box when its words came back from the server, or when another window has newer ones (lib/encounter/useSpokenWords.ts).
import { clock, type SpokenWords } from "@/lib/encounter/useSpokenWords";

export function WordsKept({ words, off }: { words: SpokenWords; off: boolean }) {
  if (words.other) return <p className="small warn" role="alert" data-testid="words-other">Other words were dictated for this visit at {clock(words.other.saved_at)}, in another window. <button className="mini" onClick={() => void words.bring()} disabled={off}>Bring them in</button></p>;
  return words.back !== undefined ? <p className="muted small" role="status" data-testid="words-back">Your words from {clock(words.back)}</p> : null;
}

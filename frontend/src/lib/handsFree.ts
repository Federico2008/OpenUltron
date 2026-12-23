/**
 * Should the window open the microphone by itself (at start, or after the tour)?
 * `alreadyAttempted`: a manual stop is respected for the rest of the session.
 */
export function shouldAutoStartMic(s: { autoListen: boolean; tourOpen: boolean; alreadyAttempted: boolean; micActive: boolean }): boolean {
  return s.autoListen && !s.tourOpen && !s.alreadyAttempted && !s.micActive;
}

/** Shown in the empty transcript: how to talk. */
export function standbyHint(autoListen: boolean, wakeWord: boolean): string {
  if (!autoListen) return 'Premi Spazio, tocca il nucleo o attiva Mani libere per parlare. Puoi anche scrivere qui sotto.';
  return wakeWord
    ? 'Mani libere attivo: di\' “Ultron”, poi parla. Puoi anche premere Spazio o scrivere qui sotto.'
    : 'Mani libere attivo: parla quando vuoi, senza premere Spazio. Puoi anche scrivere qui sotto.';
}

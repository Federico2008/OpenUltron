/** Pure helpers for the "self chat only" mode. */

/** Strip the ":device" part: "39333…:12@s.whatsapp.net" -> "39333…@s.whatsapp.net". */
export function normalizeJid(jid: string): string {
  const at = jid.indexOf("@");
  if (at < 0) return jid;
  const user = jid.slice(0, at).split(":")[0];
  return user + jid.slice(at);
}

/** True only when remoteJid is one of the account's own ids (phone or lid). */
export function isSelfChat(remoteJid: string, selfIds: string[]): boolean {
  if (!remoteJid) return false;
  const target = normalizeJid(remoteJid);
  return selfIds.some((id) => id && normalizeJid(id) === target);
}

/**
 * Outbound guard. In self-chat mode only the account's own ids (or the
 * configured target) may receive messages; non-string jids are refused.
 */
export function recipientAllowed(
  selfChat: boolean,
  target: string,
  selfIds: string[],
  jid: unknown,
): boolean {
  if (typeof jid !== "string" || !jid) return false;
  if (!selfChat) return true;
  if (target && normalizeJid(jid) === normalizeJid(target)) return true;
  return isSelfChat(jid, selfIds);
}

/**
 * True for a message forwarded from another chat: someone else's words, which
 * must never become commands. Looks inside the wrappers too (ephemeral,
 * view-once...); a quoted message does not count.
 */
export function isForwarded(message: unknown, depth = 0): boolean {
  if (!message || typeof message !== "object" || depth > 5) return false;
  return Object.values(message).some((part: any) => {
    if (!part || typeof part !== "object") return false;
    const info = part.contextInfo;
    if (info && (info.isForwarded === true || Number(info.forwardingScore) > 0)) {
      return true;
    }
    return isForwarded(part.message, depth + 1);
  });
}

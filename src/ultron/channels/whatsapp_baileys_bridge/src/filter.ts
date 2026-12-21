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

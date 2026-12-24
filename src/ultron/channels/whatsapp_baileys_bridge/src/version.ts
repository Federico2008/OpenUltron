/** Which version of WhatsApp Web to say we are. No Baileys here.
 *
 * WhatsApp refuses an old one (error 405, no QR and no connection), and the one inside
 * Baileys gets old in a few weeks: so the current one is asked for at every start.
 */

export type Version = [number, number, number];
type Asked = { version: Version; isLatest: boolean };

export const REFUSED = 405;

/** The first source that knows, or undefined: then Baileys uses its own. */
export async function newestVersion(
  sources: Array<() => Promise<Asked>>,
): Promise<Version | undefined> {
  for (const ask of sources) {
    try {
      const { version, isLatest } = await ask();
      if (isLatest) return version;
    } catch {
      // not reachable: the next one
    }
  }
  return undefined;
}

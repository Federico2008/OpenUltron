/**
 * Ultron WhatsApp Baileys Bridge
 *
 * JSON-line protocol on stdio:
 *
 * Input commands (stdin):
 *   {"type":"send","jid":"<jid>","text":"<message>"}
 *   {"type":"disconnect"}
 *
 * Output events (stdout):
 *   {"type":"message","jid":"<jid>","sender":"<sender>","text":"<text>","message_id":"<id>"}
 *   {"type":"status","status":"connected"|"disconnected"}
 *   {"type":"qr","data":"<qr-string>"}
 *   {"type":"error","message":"<description>"}
 */

import makeWASocket, {
  DisconnectReason,
  downloadMediaMessage,
  fetchLatestBaileysVersion,
  fetchLatestWaWebVersion,
  normalizeMessageContent,
  useMultiFileAuthState,
  WASocket,
} from "@whiskeysockets/baileys";
import * as readline from "readline";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { isForwarded, isSelfChat, normalizeJid, recipientAllowed } from "./filter";
import { Reconnector } from "./reconnect";
import { newestVersion, REFUSED, Version } from "./version";

// Self-chat mode (opt-in): only the user's own chat is read, and Ultron only
// ever writes to the user's own ids (or ULTRON_TARGET_JID).
const SELF_CHAT = process.env.ULTRON_SELF_CHAT === "1";
const TARGET_JID = process.env.ULTRON_TARGET_JID || "";
const MAX_AUDIO_BYTES = 16 * 1024 * 1024;

/** One private folder per voice note: Ultron deletes both after listening. */
function saveAudio(name: string, data: Buffer): string {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ultron-wa-"));
  const file = path.join(dir, name);
  try {
    fs.writeFileSync(file, data, { mode: 0o600 });
  } catch (err) {
    fs.rmSync(dir, { recursive: true, force: true });
    throw err;
  }
  return file;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function emit(event: Record<string, unknown>): void {
  process.stdout.write(JSON.stringify(event) + "\n");
}

// Baileys writes a log line on stdout for all it does: there only our events go.
const quiet = {
  level: "silent",
  child: () => quiet,
  trace() {},
  debug() {},
  info() {},
  warn() {},
  error() {},
};

function currentSelfIds(sock: WASocket | null): string[] {
  const u: any = sock?.user;
  return [u?.id, u?.lid].filter((x): x is string => !!x);
}

function parseArgs(): { authDir: string } {
  const args = process.argv.slice(2);
  let authDir = "./auth";
  for (let i = 0; i < args.length; i++) {
    if (args[i] === "--auth-dir" && i + 1 < args.length) {
      authDir = args[i + 1];
      break;
    }
  }
  return { authDir };
}

// ---------------------------------------------------------------------------
// Main
// ---------------------------------------------------------------------------

async function main(): Promise<void> {
  const { authDir } = parseArgs();

  const { state, saveCreds } = await useMultiFileAuthState(authDir);

  let sock: WASocket | null = null;
  let version: Version | undefined;
  const reconnector = new Reconnector(connect);

  async function connect(): Promise<void> {
    const soon = () => ({ signal: AbortSignal.timeout(5000) });
    version ??= await newestVersion([
      () => fetchLatestWaWebVersion(soon()),
      () => fetchLatestBaileysVersion(soon()),
    ]);
    startSocket();
  }

  function startSocket(): void {
    sock = makeWASocket({
      auth: state,
      ...(version ? { version } : {}),
      printQRInTerminal: false,
      logger: quiet,
      syncFullHistory: false, // years of chats that nobody here reads
      markOnlineOnConnect: false, // "online" here would silence the phone
    });

    sock.ev.on("creds.update", saveCreds);

    sock.ev.on("connection.update", (update) => {
      const { connection, lastDisconnect, qr } = update;

      if (qr) {
        emit({ type: "qr", data: qr });
        if (process.stderr.isTTY) {
          // Started by hand in a terminal: show it there too.
          import("qrcode-terminal").then((terminal) =>
            terminal.generate(qr, { small: true }, (code: string) => {
              process.stderr.write(code + "\n");
            }),
          );
        }
        reconnector.reset(); // WhatsApp answered: an unused QR is no network fault
      }

      if (connection === "close") {
        // Baileys has no DisconnectReason.unknown; a missing code means a
        // transient failure and falls through to the reconnect branch.
        const statusCode: number | undefined = (lastDisconnect?.error as any)
          ?.output?.statusCode;

        if (statusCode === DisconnectReason.loggedOut) {
          reconnector.stop();
          emit({ type: "status", status: "disconnected" });
          emit({ type: "error", message: "Logged out from WhatsApp" });
        } else {
          // Attempt reconnect for transient failures.
          if (statusCode === REFUSED) version = undefined; // too old: ask again
          emit({ type: "status", status: "disconnected" });
          reconnector.schedule();
        }
      } else if (connection === "open") {
        reconnector.reset();
        if (SELF_CHAT) {
          emit({
            type: "status",
            status: "connected",
            self_ids: currentSelfIds(sock),
          });
        } else {
          emit({ type: "status", status: "connected" });
        }
      }
    });

    sock.ev.on("messages.upsert", async (m) => {
      if (SELF_CHAT) {
        const selfIds = currentSelfIds(sock);
        for (const msg of m.messages) {
          try {
            // Anything not from the self chat is dropped silently: no log,
            // no event, nothing ever reaches the model.
            if (!msg.message) continue;
            if (!isSelfChat(msg.key.remoteJid || "", selfIds)) continue;
            const jid = msg.key.remoteJid || "";
            const ts = Number(msg.messageTimestamp) || Math.floor(Date.now() / 1000);
            const base = {
              type: "message",
              jid,
              message_id: msg.key.id || "",
              ts,
              from_me: !!msg.key.fromMe,
            };
            // Unwrap ephemeral / view-once wrappers (after the self-chat check).
            const content = normalizeMessageContent(msg.message);
            if (!content) continue;
            // Forwarded here from another chat: not the user's own words.
            if (isForwarded(msg.message) || isForwarded(content)) continue;
            const text =
              content.conversation || content.extendedTextMessage?.text || "";
            if (text) {
              emit({ ...base, kind: "text", text });
            } else if (content.audioMessage) {
              const declared = Number(content.audioMessage.fileLength) || 0;
              if (declared > MAX_AUDIO_BYTES) {
                emit({ type: "error", message: "Vocale troppo grande, ignorato" });
                continue;
              }
              const buf = (await downloadMediaMessage(msg, "buffer", {})) as Buffer;
              if (buf.length > MAX_AUDIO_BYTES) {
                emit({ type: "error", message: "Vocale troppo grande, ignorato" });
                continue;
              }
              const safeId = (msg.key.id || String(Date.now())).replace(
                /[^A-Za-z0-9_-]/g,
                "_",
              );
              const file = saveAudio(`${safeId}.ogg`, buf);
              emit({ ...base, kind: "audio", path: file });
            }
          } catch (err: any) {
            emit({ type: "error", message: `Message handling failed: ${err.message}` });
          }
        }
        return;
      }
      for (const msg of m.messages) {
        if (!msg.message || msg.key.fromMe) continue;
        const text =
          msg.message.conversation ||
          msg.message.extendedTextMessage?.text ||
          "";
        if (!text) continue;

        emit({
          type: "message",
          jid: msg.key.remoteJid || "",
          sender: msg.key.participant || msg.key.remoteJid || "",
          text,
          message_id: msg.key.id || "",
        });
      }
    });
  }

  void connect(); // the commands below are read meanwhile

  // -----------------------------------------------------------------------
  // Stdin command processing
  // -----------------------------------------------------------------------

  const rl = readline.createInterface({ input: process.stdin });

  rl.on("line", async (line: string) => {
    let cmd: Record<string, unknown>;
    try {
      cmd = JSON.parse(line);
    } catch {
      emit({ type: "error", message: "Invalid JSON on stdin" });
      return;
    }
    if (!cmd || typeof cmd !== "object") {
      emit({ type: "error", message: "Invalid command" });
      return;
    }

    if ((cmd.type === "send" || cmd.type === "send_image") && sock) {
      try {
        const rawJid = cmd.jid;
        if (
          typeof rawJid !== "string" ||
          !recipientAllowed(SELF_CHAT, TARGET_JID, currentSelfIds(sock), rawJid)
        ) {
          emit({ type: "error", message: "Destinatario non consentito" });
          return;
        }
        const jid = SELF_CHAT ? normalizeJid(rawJid) : rawJid;
        let content: any;
        if (cmd.type === "send") {
          content = { text: cmd.text as string };
        } else {
          if (!SELF_CHAT) {
            emit({ type: "error", message: "send_image non disponibile" });
            return;
          }
          content = {
            image: fs.readFileSync(cmd.path as string),
            caption: (cmd.caption as string) || "",
          };
        }
        const sent = await sock.sendMessage(jid, content);
        if (SELF_CHAT) {
          emit({ type: "sent", message_id: sent?.key?.id || "" });
        }
      } catch (err: any) {
        emit({ type: "error", message: `Send failed: ${err?.message}` });
      }
    } else if (cmd.type === "disconnect") {
      reconnector.stop();
      if (sock) {
        sock.end(undefined);
      }
      emit({ type: "status", status: "disconnected" });
      process.exit(0);
    }
  });

  rl.on("close", () => {
    reconnector.stop();
    if (sock) {
      sock.end(undefined);
    }
    process.exit(0);
  });
}

process.on("unhandledRejection", (err: any) => {
  emit({ type: "error", message: `Unhandled: ${err?.message}` });
});

main().catch((err) => {
  emit({ type: "error", message: `Fatal: ${err.message}` });
  process.exit(1);
});

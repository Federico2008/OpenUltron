import { test } from "node:test";
import assert from "node:assert/strict";
import { isForwarded, isSelfChat, normalizeJid, recipientAllowed } from "./filter";

const SELF = ["393331234567:12@s.whatsapp.net", "98765432101:3@lid"];

test("normalizeJid strips device suffix", () => {
  assert.equal(normalizeJid("393331234567:12@s.whatsapp.net"), "393331234567@s.whatsapp.net");
  assert.equal(normalizeJid("393331234567@s.whatsapp.net"), "393331234567@s.whatsapp.net");
});

test("own number is the self chat", () => {
  assert.equal(isSelfChat("393331234567@s.whatsapp.net", SELF), true);
});

test("another number is not the self chat", () => {
  assert.equal(isSelfChat("393339999999@s.whatsapp.net", SELF), false);
});

test("a group is not the self chat", () => {
  assert.equal(isSelfChat("120363000000000000@g.us", SELF), false);
});

test("the lid of the account is the self chat", () => {
  assert.equal(isSelfChat("98765432101@lid", SELF), true);
});

test("empty inputs are not the self chat", () => {
  assert.equal(isSelfChat("", SELF), false);
  assert.equal(isSelfChat("393331234567@s.whatsapp.net", []), false);
});

const ME = "393331234567@s.whatsapp.net";
const TGT = "393338888888@s.whatsapp.net";

test("recipientAllowed: empty selfIds and no target refuses", () => {
  assert.equal(recipientAllowed(true, "", [], ME), false);
});

test("recipientAllowed: foreign jid refused", () => {
  assert.equal(recipientAllowed(true, "", SELF, "393339999999@s.whatsapp.net"), false);
  assert.equal(recipientAllowed(true, TGT, SELF, "393339999999@s.whatsapp.net"), false);
});

test("recipientAllowed: target jid allowed", () => {
  assert.equal(recipientAllowed(true, TGT, SELF, TGT), true);
});

test("recipientAllowed: own jid with device suffix allowed", () => {
  assert.equal(recipientAllowed(true, "", SELF, "393331234567:5@s.whatsapp.net"), true);
});

test("recipientAllowed: non-string jid refused", () => {
  assert.equal(recipientAllowed(true, "", SELF, undefined), false);
  assert.equal(recipientAllowed(true, "", SELF, 42), false);
  assert.equal(recipientAllowed(true, "", SELF, null), false);
});

test("recipientAllowed: not in self-chat mode everything non-empty passes", () => {
  assert.equal(recipientAllowed(false, "", [], "x@s.whatsapp.net"), true);
});

const FWD = { isForwarded: true, forwardingScore: 1 };

test("isForwarded: forwarded text and voice note", () => {
  assert.equal(isForwarded({ extendedTextMessage: { text: "x", contextInfo: FWD } }), true);
  assert.equal(isForwarded({ audioMessage: { contextInfo: { forwardingScore: 3 } } }), true);
});

test("isForwarded: also inside ephemeral and view-once wrappers", () => {
  const inner = { message: { extendedTextMessage: { text: "x", contextInfo: FWD } } };
  assert.equal(isForwarded({ ephemeralMessage: inner }), true);
  assert.equal(isForwarded({ viewOnceMessageV2: { message: { ephemeralMessage: inner } } }), true);
});

test("isForwarded: the user's own words are not forwarded", () => {
  assert.equal(isForwarded({ conversation: "ciao" }), false);
  assert.equal(
    isForwarded({ extendedTextMessage: { text: "x", contextInfo: { expiration: 86400 } } }),
    false,
  );
  assert.equal(isForwarded({ audioMessage: { contextInfo: { forwardingScore: 0 } } }), false);
  // answering a forwarded message is not forwarding
  assert.equal(
    isForwarded({
      extendedTextMessage: {
        text: "x",
        contextInfo: { quotedMessage: { extendedTextMessage: { contextInfo: FWD } } },
      },
    }),
    false,
  );
  assert.equal(isForwarded(null), false);
  assert.equal(isForwarded(undefined), false);
});

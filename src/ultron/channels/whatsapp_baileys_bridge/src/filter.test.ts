import { test } from "node:test";
import assert from "node:assert/strict";
import { isSelfChat, normalizeJid, recipientAllowed } from "./filter";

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

import { test } from "node:test";
import assert from "node:assert/strict";
import { newestVersion, Version } from "./version";

const said = (version: Version, isLatest = true) => async () => ({ version, isLatest });
const broken = async () => {
  throw new Error("no internet");
};

test("the first source that knows is used", async () => {
  assert.deepEqual(await newestVersion([said([2, 3000, 2]), said([2, 3000, 1])]), [2, 3000, 2]);
});

test("a source that fails or gives its old number is skipped", async () => {
  const old = said([2, 3000, 0], false);
  assert.deepEqual(await newestVersion([broken, old, said([2, 3000, 1])]), [2, 3000, 1]);
});

test("without internet Baileys keeps its own", async () => {
  assert.equal(await newestVersion([broken, broken]), undefined);
});

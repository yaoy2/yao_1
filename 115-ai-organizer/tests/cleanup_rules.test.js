"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
require("../extension/cleanup/rules.js");
const { key, parse, matches } = globalThis.CleanupRules;
const hash = "ab".repeat(20);
const canonical = hash.toUpperCase() + ":123";
const index = parse({ version: 1, keys: [canonical] });
const file = { id: "12", parentId: "1", isDir: false, sha1: hash, size: "123" };

test("matches only exact content and byte count regardless of name", () => {
  assert.equal(key(hash, 123), canonical);
  assert.ok(matches(index, { ...file, name: "renamed.png" }));
  assert.ok(matches(index, { ...file, size: 123 }));
  assert.equal(matches(index, { ...file, size: 124 }), false);
  assert.equal(matches(index, { ...file, name: "ad.png", sha1: "ef".repeat(20) }), false);
  assert.equal(matches(new Set(), file), false);
});

test("never matches a directory, an unknown type or a malformed fingerprint", () => {
  for (const isDir of [true, "false", undefined, null, 0]) {
    assert.equal(matches(index, { ...file, isDir }), false);
  }
  for (const size of [0, "0", "0123", "1e2", 1.2, "123 ", NaN, Number.MAX_SAFE_INTEGER + 1, null, [123]]) {
    assert.equal(key(hash, size), "");
  }
  assert.equal(key(hash, "9007199254740993"), hash.toUpperCase() + ":9007199254740993");
  for (const sha1 of [null, "", hash + "a", "x".repeat(40), [hash]]) {
    assert.equal(key(sha1, "123"), "");
  }
  assert.equal(matches(new Set([""]), { isDir: false }), false);
});

test("a malformed rule rejects the whole book", () => {
  for (const book of [null, {}, { version: 2, keys: [canonical] }, { version: 1, keys: "bad" }]) {
    assert.throws(() => parse(book));
  }
  for (const bad of [null, "", canonical.toLowerCase(), canonical + ":1", hash.toUpperCase() + ":0"]) {
    assert.throws(() => parse({ version: 1, keys: [canonical, bad] }));
  }
  assert.equal(parse({ version: 1, keys: [] }).size, 0);
});

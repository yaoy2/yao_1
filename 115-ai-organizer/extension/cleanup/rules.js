"use strict";

// The packaged rule book contains only exact SHA-1 / byte-count pairs.
globalThis.CleanupRules = (() => {
  function key(sha1, size) {
    if (typeof sha1 !== "string" || !/^[a-fA-F0-9]{40}$/.test(sha1)) return "";
    if (typeof size === "number" && Number.isSafeInteger(size)) size = String(size);
    if (typeof size !== "string" || !/^[1-9][0-9]*$/.test(size)) return "";
    return sha1.toUpperCase() + ":" + size;
  }

  function parse(book) {
    if (book?.version !== 1 || !Array.isArray(book.keys)) {
      throw new Error("广告指纹库格式或版本不正确");
    }
    const index = new Set();
    for (const entry of book.keys) {
      if (typeof entry !== "string" || !/^[A-F0-9]{40}:[1-9][0-9]*$/.test(entry)) {
        throw new Error("广告指纹库包含无效记录");
      }
      index.add(entry);
    }
    return index;
  }

  function matches(index, file) {
    if (!(index instanceof Set) || file?.isDir !== false) return false;
    const fingerprint = key(file.sha1, file.size);
    return fingerprint !== "" && index.has(fingerprint);
  }

  return Object.freeze({ key, parse, matches });
})();

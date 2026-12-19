#!/usr/bin/env node
/**
 * The i18n guard. Run by `npm run prebuild`, so a broken dictionary stops the
 * build rather than reaching a reader.
 *
 * It checks five things, each of which is a real way a translation ships wrong:
 *
 *   1. The two dictionaries have the same keys. A key present in `en.json` and
 *      missing from `bn.json` means a Bangla reader sees English in one place
 *      and Bangla everywhere else, which looks like a bug in the product rather
 *      than a gap in the translation.
 *   2. No value is empty. An empty string is worse than a missing key: the key
 *      check passes, and the reader sees a blank button.
 *   3. Every `{placeholder}` in one language exists in the other, spelled the
 *      same. A dropped placeholder silently loses the value it was supposed to
 *      carry — "Hello, {email}" becoming "Hello, " with no error anywhere.
 *   4. Every `t("…")` call in the source names a key that exists in `en.json`.
 *      This is the one that catches a rename: the type system already rejects it,
 *      but a plain `node` script runs in CI where a type error may be less
 *      visible than a failing step.
 *   5. The dictionaries stay two levels deep, because the key type in
 *      `lib/i18n.tsx` is computed from that shape.
 *
 * It deliberately does **not** check translation quality. Nothing here can tell
 * whether a Bangla string is the one a Bangladeshi reader would use. That is what
 * the `_meta._review` marker in `bn.json` is for.
 *
 * Exit code 0 = clean, 1 = problems found.
 */

import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const en = JSON.parse(readFileSync(join(root, "i18n/en.json"), "utf8"));
const bn = JSON.parse(readFileSync(join(root, "i18n/bn.json"), "utf8"));

const problems = [];
const note = (message) => problems.push(message);

/** Keys are `section.key`; a leading `_` on a section marks an annotation. */
function flatten(dictionary, label) {
  const flat = new Map();
  for (const [section, value] of Object.entries(dictionary)) {
    if (section.startsWith("_")) continue;
    if (value === null || typeof value !== "object" || Array.isArray(value)) {
      note(`${label}: section "${section}" must be an object of strings.`);
      continue;
    }
    for (const [name, text] of Object.entries(value)) {
      const key = `${section}.${name}`;
      if (typeof text !== "string") {
        note(`${label}: "${key}" must be a string, found ${typeof text}.`);
        continue;
      }
      if (text.trim() === "") note(`${label}: "${key}" is empty.`);
      flat.set(key, text);
    }
  }
  return flat;
}

const enFlat = flatten(en, "en.json");
const bnFlat = flatten(bn, "bn.json");

// 1. Same keys, both ways. Reporting only one direction would let a stray key in
// `bn.json` — the leftovers of a rename nobody finished — survive.
for (const key of enFlat.keys()) {
  if (!bnFlat.has(key)) note(`bn.json is missing "${key}".`);
}
for (const key of bnFlat.keys()) {
  if (!enFlat.has(key)) note(`en.json is missing "${key}" (it exists in bn.json).`);
}

// 3. Placeholders.
const placeholders = (text) =>
  new Set([...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]));

for (const [key, text] of enFlat) {
  const other = bnFlat.get(key);
  if (other === undefined) continue;
  const here = placeholders(text);
  const there = placeholders(other);
  for (const name of here) {
    if (!there.has(name)) {
      note(`bn.json: "${key}" is missing the {${name}} placeholder.`);
    }
  }
  for (const name of there) {
    if (!here.has(name)) {
      note(`en.json: "${key}" is missing the {${name}} placeholder (bn.json has it).`);
    }
  }
}

// 4. Every `t("…")` in the source names a real key.
const SOURCE_DIRS = ["app", "components", "lib"];
const SKIP = new Set(["node_modules", ".next", "out", "build", "i18n"]);

function walk(directory) {
  const found = [];
  for (const entry of readdirSync(directory)) {
    if (SKIP.has(entry)) continue;
    const path = join(directory, entry);
    if (statSync(path).isDirectory()) {
      found.push(...walk(path));
    } else if (/\.tsx?$/.test(entry)) {
      found.push(path);
    }
  }
  return found;
}

// `t("section.key"`, including `t("a.b", { … })` and `t("a.b")`.
const CALL = /\bt\(\s*"([a-zA-Z_][\w]*\.[a-zA-Z_][\w]*)"/g;
let checked = 0;
for (const directory of SOURCE_DIRS) {
  let files;
  try {
    files = walk(join(root, directory));
  } catch {
    continue; // A directory that does not exist is not an error here.
  }
  for (const file of files) {
    const source = readFileSync(file, "utf8");
    for (const match of source.matchAll(CALL)) {
      checked += 1;
      const key = match[1];
      if (!enFlat.has(key)) {
        note(`${relative(root, file)}: t("${key}") is not a key in en.json.`);
      }
    }
  }
}

// 5. Depth. `flatten` already rejects a non-object section, so the remaining
// case is a string nested one level deeper than the two the key type assumes.
for (const [label, dictionary] of [
  ["en.json", en],
  ["bn.json", bn],
]) {
  for (const [section, value] of Object.entries(dictionary)) {
    if (section.startsWith("_")) continue;
    if (value === null || typeof value !== "object") continue;
    for (const [name, text] of Object.entries(value)) {
      if (text !== null && typeof text === "object") {
        note(`${label}: "${section}.${name}" is nested; keys are exactly two levels.`);
      }
    }
  }
}

if (problems.length > 0) {
  console.error(`i18n check failed with ${problems.length} problem(s):`);
  for (const problem of problems) console.error(`  - ${problem}`);
  process.exit(1);
}

console.log(
  `i18n check passed: ${enFlat.size} keys in both languages, ` +
    `${checked} t() call(s) verified.`,
);

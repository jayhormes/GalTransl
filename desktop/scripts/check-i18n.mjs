#!/usr/bin/env node
/**
 * i18n 覆蓋檢查（gettext 風格查表的「型別安全」替代品）
 *
 * 1. 掃 src/**\/*.{ts,tsx} 的 t('…') 字面量（排除 locales/）
 * 2. 對照 locales/zh-TW.ts：
 *    - 漏譯（原始碼有、查表沒有）→ exit 1，並輸出可直接貼上的條目模板
 *    - 孤兒（查表有、原始碼沒有）→ 警告，不擋（「後端動態字串」區段豁免）
 *    - 動態 t(變數) 呼叫 → 計數提示（無法靜態驗證）
 * 用法：node scripts/check-i18n.mjs   （npm run check:i18n）
 */
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const SRC = join(ROOT, 'src');
const LOCALE = join(SRC, 'locales', 'zh-TW.ts');
const EXEMPT_SECTION = /後端動態字串|后端动态字串/;

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      if (name === 'locales' || name === 'node_modules') continue;
      walk(full, out);
    } else if (/\.(ts|tsx)$/.test(name)) {
      out.push(full);
    }
  }
  return out;
}

const unescape = (s) => s.replace(/\\(.)/g, '$1');

// ---- 1. 原始碼字面量 ----
const literals = new Map(); // key -> [file:line]
let dynamicCalls = 0;
for (const file of walk(SRC)) {
  const text = readFileSync(file, 'utf-8');
  const rel = file.slice(ROOT.length + 1);
  const lines = text.split('\n');
  lines.forEach((line, i) => {
    // t('…') 與別名 tr('…')（import { t as tr }）
    for (const m of line.matchAll(/\bt(?:r)?\(\s*'((?:[^'\\]|\\.)*)'/g)) {
      const key = unescape(m[1]);
      if (!literals.has(key)) literals.set(key, []);
      literals.get(key).push(`${rel}:${i + 1}`);
    }
    for (const m of line.matchAll(/\bt(?:r)?\(\s*([^\s'")\]}]|"|`)/g)) {
      if (m[1] !== "'" && m[1] !== '"') dynamicCalls++;
    }
  });
}

// ---- 2. 查表條目（含區段豁免） ----
const dictKeys = new Map(); // key -> {exempt}
let exempt = false;
for (const line of readFileSync(LOCALE, 'utf-8').split('\n')) {
  const section = line.match(/^\s*\/\/\s*----(.*)/);
  if (section) exempt = EXEMPT_SECTION.test(section[1]);
  const entry =
    line.match(/^\s*"((?:[^"\\]|\\.)*)"\s*:/) || line.match(/^\s*'((?:[^'\\]|\\.)*)'\s*:/);
  if (entry) dictKeys.set(unescape(entry[1]), { exempt });
}

// ---- 3. 比對 ----
const missing = [...literals.keys()].filter((k) => !dictKeys.has(k));
const orphans = [...dictKeys.entries()]
  .filter(([k, v]) => !v.exempt && !literals.has(k))
  .map(([k]) => k);

console.log(
  `t() 字面量 ${literals.size} 個 | 查表條目 ${dictKeys.size} 條 | 動態 t() 呼叫 ${dynamicCalls} 處（無法靜態驗證）`,
);

if (orphans.length) {
  console.log(`\n⚠ 孤兒條目 ${orphans.length} 條（原始碼已無此原文，不擋建置）：`);
  for (const k of orphans) console.log(`  "${k}"`);
}

if (missing.length) {
  console.log(`\n✗ 漏譯 ${missing.length} 條——貼進 zh-TW.ts 後補上譯文：\n`);
  for (const k of missing.sort()) {
    const esc = k.replace(/\\/g, '\\\\').replace(/"/g, '\\"');
    console.log(`  "${esc}": "", // TODO ${literals.get(k)[0]}`);
  }
  process.exit(1);
}
console.log('✓ 無漏譯');

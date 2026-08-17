/**
 * 輕量 i18n：以原始碼中的簡中字串為 key 的全域查表（gettext 風格）。
 *
 * - 原始碼維持簡中字串不動，包上 t() 即完成抽取；語系檔為「簡中 → 譯文」映射
 * - 後端傳來的動態文字（問題類型標籤等）同樣可經 t() 查表，資料本身不變
 * - 切換語言採整頁重載：字典在模組載入時定案，避免把 hook 串進所有元件
 * - 插值：t('已保存 {0} 个文件', n)
 */
import zhTW from '../locales/zh-TW';

export type UILang = 'zh-CN' | 'zh-TW';

export const UI_LANGS: Array<{ value: UILang; label: string }> = [
  { value: 'zh-CN', label: '简体中文' },
  { value: 'zh-TW', label: '繁體中文（台灣）' },
];

const STORAGE_KEY = 'galtransl.uiLang';

const DICTS: Record<UILang, Record<string, string> | null> = {
  'zh-CN': null, // 原文即簡中，不查表
  'zh-TW': zhTW,
};

export function getLanguage(): UILang {
  try {
    const v = window.localStorage.getItem(STORAGE_KEY);
    if (v === 'zh-TW' || v === 'zh-CN') return v;
  } catch {
    /* localStorage 不可用時回退預設 */
  }
  return 'zh-CN';
}

export function setLanguage(lang: UILang): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, lang);
  } catch {
    /* ignore */
  }
  window.location.reload();
}

const dict = DICTS[getLanguage()];

export function t(s: string, ...args: Array<string | number>): string {
  let out = (dict && dict[s]) || s;
  for (let i = 0; i < args.length; i++) {
    out = out.split(`{${i}}`).join(String(args[i]));
  }
  return out;
}

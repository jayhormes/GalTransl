import { useEffect, useMemo, useState } from 'react';
import { Panel } from '../../components/Panel';
import { ConfigFieldRow, ConfigFieldGroup, type ConfigFieldDef } from './ConfigFieldRow';
import { fetchTranslationGuidelines } from '../../lib/api';
import { t } from '../../lib/i18n';

// ── Primary (high-frequency) fields ──
const PRIMARY_FIELDS: ConfigFieldDef[] = [
  { key: 'workersPerProject', label: t('并发文件数'), description: t('项目级并行文件数；单文件并行需配合"文件分割"。'), type: 'number', placeholder: '16' },
  { key: 'gpt.numPerRequestTranslate', label: t('单次翻译句数'), description: t('每次请求打包的句子数，建议不超过 16。'), type: 'number', placeholder: '16' },
  { key: 'gpt.dynamicNumPerRequestTranslate', label: t('动态句数调整'), description: t('开启后根据模型解析错误自动降低句数，稳定后逐步提升。'), type: 'select', options: ['true', 'false'] },
  { key: 'gpt.dynamicNumPerRequestTranslate.min', label: t('动态最小句数'), description: t('动态调整时允许降到的最小单次翻译句数。'), type: 'number', placeholder: '8' },
  { key: 'gpt.dynamicNumPerRequestTranslate.max', label: t('动态最大句数'), description: t('动态调整时允许升到的最大单次翻译句数。'), type: 'number', placeholder: '64' },
  { key: 'language', label: t('目标语言'), description: t('翻译输出语言。'), type: 'select', options: ['zh-cn', 'zh-tw', 'en', 'ja', 'ko', 'ru', 'fr'] },
  { key: 'sortBy', label: t('翻译顺序'), description: t('name 按文件名，size 优先大文件（并行时通常更快）。'), type: 'select', options: ['name', 'size'] },
  { key: 'splitFile', label: t('文件分割'), description: t('单文件分片模式：no 关闭，Num 按句数切片，Equal 按份数均分。'), type: 'select', options: ['no', 'Num', 'Equal'] },
  { key: 'splitFileNum', label: t('分割数量'), description: t('Num 模式下表示每片句数；Equal 模式下表示分片总数。'), type: 'number', placeholder: '2048' },
  { key: 'gpt.contextNum', label: t('上下文句数'), description: t('每次请求附带的前文句数，常用 8。'), type: 'number', placeholder: '8' },
  { key: 'gpt.translation_guideline', label: t('翻译规范'), description: t('使用的翻译规范文件（位于 translation_guidelines 文件夹）。'), type: 'select', options: [] },
];

// ── Advanced (low-frequency) fields ──
const ADVANCED_FIELDS: ConfigFieldDef[] = [
  { key: 'splitFileCrossNum', label: t('分割交叉句数'), description: t('分片间重叠句数，可提升片段衔接质量（常用 0 或 10）。'), type: 'number', placeholder: '0' },
  { key: 'save_steps', label: t('缓存保存频率'), description: t('每处理 N 个批次保存一次缓存。'), type: 'number', placeholder: '1' },
  { key: 'start_time', label: t('定时启动'), description: t('24 小时制时间（如 00:30）；留空则立即启动。'), type: 'text', placeholder: t('留空则立即启动') },
  { key: 'linebreakSymbol', label: t('换行符'), description: t('JSON 内换行符类型，供问题检测/自动修复使用。'), type: 'text', placeholder: 'auto' },
  { key: 'skipH', label: t('跳过敏感句'), description: t('是否跳过可能触发敏感词检测的句子。'), type: 'select', options: ['true', 'false'] },
  { key: 'smartRetry', label: t('智能重试'), description: t('解析失败时自动缩小批次并重置上下文，减少无效重试。'), type: 'select', options: ['true', 'false'] },
  { key: 'retranslFail', label: t('重翻失败句'), description: t('启动时是否自动重翻标记为 (Failed) 的句子。'), type: 'select', options: ['true', 'false'] },
  { key: 'gpt.enhance_jailbreak', label: t('改善拒答'), description: t('启用后可降低模型拒答概率。'), type: 'select', options: ['true', 'false'] },
  { key: 'gpt.change_prompt', label: t('修改Prompt'), description: t('no 不改；AdditionalPrompt 追加；OverwritePrompt 覆盖默认提示词。'), type: 'select', options: ['no', 'AdditionalPrompt', 'OverwritePrompt'] },
  { key: 'gpt.prompt_content', label: t('额外Prompt内容'), description: t('仅在"修改Prompt"非 no 时生效。'), type: 'text' },
  { key: 'gpt.token_limit', label: t('Token限制(Sakura)'), description: t('Sakura 场景下单轮 token 上限；0 表示不限制。'), type: 'number', placeholder: '0' },
  { key: 'loggingLevel', label: t('日志级别'), description: t('debug 详细，info 常规，warning 仅警告。'), type: 'select', options: ['debug', 'info', 'warning'] },
  { key: 'saveLog', label: t('保存日志到文件'), description: t('是否将运行日志写入文件。'), type: 'select', options: ['true', 'false'] },
];

interface CommonSettingsSectionProps {
  commonConfig: Record<string, unknown>;
  onFieldChange: (path: string, value: string) => void;
  onListFieldChange?: (path: string, value: string[]) => void;
}

export function CommonSettingsSection({ commonConfig, onFieldChange, onListFieldChange }: CommonSettingsSectionProps) {
  const [guidelines, setGuidelines] = useState<string[]>([]);

  useEffect(() => {
    let cancelled = false;
    fetchTranslationGuidelines()
      .then((list) => { if (!cancelled) setGuidelines(list); })
      .catch(() => { /* optional; fallback to current value only */ });
    return () => { cancelled = true; };
  }, []);

  const primaryFields = useMemo<ConfigFieldDef[]>(() => {
    const currentGuideline = String(getFieldValue(commonConfig, 'gpt.translation_guideline') ?? '');
    const merged = [...guidelines];
    if (currentGuideline && !merged.includes(currentGuideline)) {
      merged.unshift(currentGuideline);
    }
    return PRIMARY_FIELDS.map((field) =>
      field.key === 'gpt.translation_guideline'
        ? { ...field, options: merged }
        : field,
    );
  }, [commonConfig, guidelines]);

  return (
    <Panel title={t('通用设置')} description={t('翻译核心参数配置（说明已与 sampleProject/config.inc.yaml 同步）。')}>
      <ConfigFieldGroup title={t('常用设置')} tier="primary">
        {primaryFields.map((field) => (
          <ConfigFieldRow
            key={field.key}
            field={field}
            value={getFieldValue(commonConfig, field.key)}
            onChange={onFieldChange}
            pathPrefix="common"
            tier="primary"
          />
        ))}
      </ConfigFieldGroup>

      <details className="config-advanced-details">
        <summary className="config-advanced-details__summary">{t('高级设置')}</summary>
        <ConfigFieldGroup title={t('高级设置')} tier="advanced">
          {ADVANCED_FIELDS.map((field) => (
            <ConfigFieldRow
              key={field.key}
              field={field}
              value={getFieldValue(commonConfig, field.key)}
              onChange={onFieldChange}
              onListChange={onListFieldChange}
              pathPrefix="common"
              tier="advanced"
            />
          ))}
        </ConfigFieldGroup>
      </details>
    </Panel>
  );
}

/**
 * Get a value from an object by dot-separated path. Prefers literal flat keys
 * (YAML under `common:` uses flat dotted keys like `gpt.translation_guideline`).
 */
function getFieldValue(obj: Record<string, unknown>, path: string): unknown {
  const keys = path.split('.');
  let current: unknown = obj;
  for (let i = 0; i < keys.length; i++) {
    if (current == null || typeof current !== 'object') return undefined;
    const remaining = keys.slice(i).join('.');
    const cur = current as Record<string, unknown>;
    if (Object.prototype.hasOwnProperty.call(cur, remaining)) {
      return cur[remaining];
    }
    current = cur[keys[i]];
  }
  return current;
}

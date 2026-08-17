import { Panel } from '../../components/Panel';
import { CustomSelect } from '../../components/CustomSelect';
import { t } from '../../lib/i18n';

interface DictionarySettingsSectionProps {
  dictConfig: Record<string, unknown>;
  onChange: (newConfig: Record<string, unknown>) => void;
}

export function DictionarySettingsSection({ dictConfig, onChange }: DictionarySettingsSectionProps) {
  return (
    <Panel title={t('字典设置')} description={t('译前/GPT/译后字典文件配置。(project_dir)代表在项目目录下')}>
      <DictConfigEditor dictConfig={dictConfig} onChange={onChange} />
    </Panel>
  );
}

// ---- Dictionary Config Sub-editor ----

function DictConfigEditor({
  dictConfig,
  onChange }: {
  dictConfig: Record<string, unknown>;
  onChange: (newConfig: Record<string, unknown>) => void;
}) {
  return (
    <>
      <label className="field">
        <span>{t('通用字典文件夹')}</span>
        <input
          type="text"
          value={String(dictConfig.defaultDictFolder ?? 'Dict')}
          onChange={(e) => onChange({ ...dictConfig, defaultDictFolder: e.target.value })}
        />
      </label>
      <label className="field">
        <span>{t('译前字典')}</span>
        <textarea
          rows={4}
          value={Array.isArray(dictConfig.preDict) ? (dictConfig.preDict as string[]).join('\n') : String(dictConfig.preDict ?? '')}
          onChange={(e) => onChange({ ...dictConfig, preDict: e.target.value.split('\n').filter(Boolean) })}
        />
        <span className="field__hint">{t('每行一个字典文件名')}</span>
      </label>
      <label className="field">
        <span>{t('GPT字典')}</span>
        <textarea
          rows={4}
          value={Array.isArray(dictConfig['gpt.dict']) ? (dictConfig['gpt.dict'] as string[]).join('\n') : String(dictConfig['gpt.dict'] ?? '')}
          onChange={(e) => onChange({ ...dictConfig, 'gpt.dict': e.target.value.split('\n').filter(Boolean) })}
        />
        <span className="field__hint">{t('每行一个字典文件名')}</span>
      </label>
      <label className="field">
        <span>{t('译后字典')}</span>
        <textarea
          rows={4}
          value={Array.isArray(dictConfig.postDict) ? (dictConfig.postDict as string[]).join('\n') : String(dictConfig.postDict ?? '')}
          onChange={(e) => onChange({ ...dictConfig, postDict: e.target.value.split('\n').filter(Boolean) })}
        />
        <span className="field__hint">{t('每行一个字典文件名')}</span>
      </label>
      <label className="field">
        <span>{t('字典用在name字段(译前)')}</span>
        <CustomSelect
          value={String(dictConfig.usePreDictInName ?? 'false')}
          onChange={(e) => onChange({ ...dictConfig, usePreDictInName: e.target.value === 'true' })}
        >
          <option value="true">{t('是')}</option>
          <option value="false">{t('否')}</option>
        </CustomSelect>
      </label>
      <label className="field">
        <span>{t('字典用在name字段(GPT)')}</span>
        <CustomSelect
          value={String(dictConfig.useGPTDictInName ?? 'false')}
          onChange={(e) => onChange({ ...dictConfig, useGPTDictInName: e.target.value === 'true' })}
        >
          <option value="true">{t('是')}</option>
          <option value="false">{t('否')}</option>
        </CustomSelect>
      </label>
      <label className="field">
        <span>{t('字典用在name字段(译后)')}</span>
        <CustomSelect
          value={String(dictConfig.usePostDictInName ?? 'false')}
          onChange={(e) => onChange({ ...dictConfig, usePostDictInName: e.target.value === 'true' })}
        >
          <option value="true">{t('是')}</option>
          <option value="false">{t('否')}</option>
        </CustomSelect>
      </label>
      <label className="field">
        <span>{t('字典排序')}</span>
        <CustomSelect
          value={String(dictConfig.sortDict ?? 'true')}
          onChange={(e) => onChange({ ...dictConfig, sortDict: e.target.value === 'true' })}
        >
          <option value="true">{t('是')}</option>
          <option value="false">{t('否')}</option>
        </CustomSelect>
      </label>
    </>
  );
}

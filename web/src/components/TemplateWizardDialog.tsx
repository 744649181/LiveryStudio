import React, { useEffect, useState } from 'react';
import { Check, ImagePlus, LoaderCircle, Palette, Sparkles, Wand2 } from 'lucide-react';
import { api, engineUrl } from '../api/client';
import { diagnostic, msg, scopeLabel, translations } from '../i18n';
import { flushWorkbenchSync, useWorkbenchStore } from '../store/useWorkbenchStore';
import type { MaterialMode } from '../types';
import { CommandDialog, field, primaryButton, secondaryButton } from './CommandDialog';

interface Props {
  initialCharacterAssetId?: string | null;
  returnTo?: string;
  onClose: () => void;
  onOpenWorkshop?: () => void;
}

export const TemplateWizardDialog: React.FC<Props> = ({
  initialCharacterAssetId = null,
  returnTo = '',
  onClose,
  onOpenWorkshop,
}) => {
  const state = useWorkbenchStore();
  const t = translations[state.language];
  const en = state.language === 'en';
  const templates = state.liveryTemplates;
  const projectAssets = Object.values(state.project?.assets || {});

  const [templateId, setTemplateId] = useState(templates[0]?.id || 'itasha_showcase');
  const activeTpl = templates.find((item) => item.id === templateId) || templates[0];

  const [primaryColor, setPrimaryColor] = useState(activeTpl?.defaults.primary_color || '#26333A');
  const [secondaryColor, setSecondaryColor] = useState(activeTpl?.defaults.secondary_color || '#A4DFCF');
  const [accentColor, setAccentColor] = useState(activeTpl?.defaults.accent_color || '#F2B830');
  const [materialMode, setMaterialMode] = useState<MaterialMode>(activeTpl?.defaults.material_mode || 'semi_gloss');
  const [titleText, setTitleText] = useState(activeTpl?.defaults.title_text || 'ENDFIELD');
  const [numberText, setNumberText] = useState(activeTpl?.defaults.number_text || '07');
  const [mirror, setMirror] = useState(activeTpl?.defaults.mirror ?? true);
  const [preserveShading, setPreserveShading] = useState(true);
  const [replaceExisting, setReplaceExisting] = useState(false);
  const [characterAssetId, setCharacterAssetId] = useState<string>(initialCharacterAssetId || '');
  const [extractedPalette, setExtractedPalette] = useState<string[]>([]);
  const [extracting, setExtracting] = useState(false);
  const [importing, setImporting] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState('');
  const working = applying || importing || extracting;
  const scope = Array.isArray(state.activeScope)
    ? t('组合({0}块)', state.activeScope.length)
    : state.activeScope ? t(scopeLabel(state.activeScope)) : t('整车总装');

  const selectTemplate = (id: string) => {
    setTemplateId(id);
    const tpl = templates.find((item) => item.id === id);
    if (tpl) {
      setPrimaryColor(tpl.defaults.primary_color);
      setSecondaryColor(tpl.defaults.secondary_color);
      setAccentColor(tpl.defaults.accent_color);
      setMaterialMode(tpl.defaults.material_mode);
      setTitleText(tpl.defaults.title_text);
      setNumberText(tpl.defaults.number_text);
      setMirror(tpl.defaults.mirror);
    }
  };

  useEffect(() => {
    if (initialCharacterAssetId) {
      setCharacterAssetId(initialCharacterAssetId);
      setTemplateId('itasha_showcase');
    }
  }, [initialCharacterAssetId]);

  const handleImportCharacter = async () => {
    const dlg = await api.nativeDialog('open', {
      title: t('选择痛车主角立绘或主题徽标'),
      filetypes: [[t('图像素材'), '*.png *.webp *.jpg *.jpeg *.tga *.bmp']],
    });
    if (dlg.path) await handlePickPersonalAsset(dlg.path);
  };

  const handlePickPersonalAsset = async (path: string) => {
    setImporting(true);
    setError('');
    try {
      const res = await api.importAssetPath(path);
      useWorkbenchStore.getState().mergeImportedAssets(res.project);
      setCharacterAssetId(res.asset.id);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setImporting(false);
    }
  };

  const handleExtractThemeFromCharacter = async () => {
    if (!characterAssetId) return;
    setExtracting(true);
    setError('');
    try {
      const res = await api.extractAssetPalette(characterAssetId);
      const pal = res.palette || [];
      setExtractedPalette(pal);
      if (pal[0]) setPrimaryColor(pal[0]);
      if (pal[1]) setSecondaryColor(pal[1]);
      if (pal[2]) setAccentColor(pal[2]);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setExtracting(false);
    }
  };

  const handleApply = async () => {
    if (working) return;
    setApplying(true);
    setError('');
    try {
      await flushWorkbenchSync();
      const res = await api.applyLiveryTemplate({
        template_id: templateId,
        primary_color: primaryColor,
        secondary_color: secondaryColor,
        accent_color: accentColor,
        material_mode: materialMode,
        title_text: titleText,
        number_text: numberText,
        mirror,
        preserve_shading: preserveShading,
        character_asset_id: characterAssetId || undefined,
        scope: state.activeScope || '',
        replace: replaceExisting,
      });
      state.commitMutation(msg('套用涂装模板「{0}」', res.folder_name), (draft) => {
        draft.nodes = res.project.nodes;
        draft.assets = res.project.assets;
        return res.created_id;
      });
      if (state.activeTool !== 'select_transform') {
        useWorkbenchStore.setState({ activeTool: 'select_transform', pendingNode: null, ghostCursorCanvas: null });
      }
      state.setStatus(msg('已创建「{0}」图层，按 Ctrl+Z 可撤销。', res.folder_name));
      onClose();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setApplying(false);
    }
  };

  return (
    <CommandDialog
      title={t('一键主题涂装模板向导')}
      width="w-[740px]"
      returnTo={returnTo}
      onClose={() => { if (!working) onClose(); }}
    >
      <fieldset disabled={working} className="min-w-0 space-y-4">
      {/* Step 1: Template Cards */}
      <div className="space-y-1.5">
        <div className="text-xs font-semibold text-[#dce6e2]">{t('1. 选择通用涂装风格（适配所有坦克 / 战机 / 舰艇）')}</div>
        <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-3">
          {templates.map((tpl) => {
            const active = tpl.id === templateId;
            return (
              <button
                key={tpl.id}
                type="button"
                aria-pressed={active}
                onClick={() => selectTemplate(tpl.id)}
                className={`rounded-lg border p-2.5 text-left transition ${
                  active
                    ? 'border-[#a4dfcf] bg-[#243834] shadow-[0_0_12px_rgba(164,223,207,0.16)]'
                    : 'border-[#353d3d] bg-[#1a1f20] hover:border-[#5e6e6a]'
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="font-semibold text-[#eff5f2] truncate">
                    {en ? tpl.name_en : tpl.name}
                  </span>
                  <span className="shrink-0 rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-[#c5d4cf]">
                    {en ? tpl.tag_en : tpl.tag}
                  </span>
                </div>
                <p className="mt-1 line-clamp-2 text-[10px] leading-relaxed text-[#a8b5b0]">
                  {en ? tpl.description_en : tpl.description}
                </p>
                <div className="mt-2 flex items-center gap-1">
                  {[tpl.defaults.primary_color, tpl.defaults.secondary_color, tpl.defaults.accent_color].map(
                    (c, idx) => (
                      <span
                        key={idx}
                        className="h-3 w-5 rounded-sm border border-white/25"
                        style={{ backgroundColor: c }}
                      />
                    )
                  )}
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Step 2: Custom Character / Emblem Selection */}
      <div className="space-y-2 rounded-lg border border-[#353d3e] bg-[#191d1e] p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs font-semibold text-[#dce6e2]">
            {t('2. 客制化主角人物 / 队徽（可选）')}
          </div>
          <div className="flex flex-wrap gap-1.5">
            <button type="button" onClick={handleImportCharacter} className={secondaryButton}>
              <ImagePlus className="size-3.5 text-[#a4dfcf]" /> {t('从本地选图')}
            </button>
            {onOpenWorkshop && (
              <button
                type="button"
                onClick={() => {
                  onClose();
                  onOpenWorkshop();
                }}
                className="smart-select-pill inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium"
              >
                <Sparkles className="size-3.5" /> {t('去 AI 生成立绘')}
              </button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={t('选择主角素材')}
            value={characterAssetId}
            onChange={(e) => setCharacterAssetId(e.target.value)}
            className={`${field} flex-1 min-w-[200px]`}
          >
            <option value="">{t('暂不放人物图片（仅生成配色、拉花、标牌与编号）')}</option>
            {projectAssets.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name} ({a.width}×{a.height})
              </option>
            ))}
          </select>

          {characterAssetId && (
            <button
              type="button"
              disabled={extracting}
              onClick={handleExtractThemeFromCharacter}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#76c7b2]/60 bg-[#243d37] px-2.5 py-1.5 text-xs font-medium text-[#ccf7ea] hover:bg-[#2d4e46]"
            >
              {extracting ? <LoaderCircle className="size-3.5 animate-spin" /> : <Palette className="size-3.5" />}
              {t('从人物提取主题配色')}
            </button>
          )}
        </div>

        {/* Quick pick from Personal Asset Library */}
        {state.personalAssets.length > 0 && (
          <div className="space-y-1">
            <div className="text-[10px] text-[#98a6a1]">{t('或直接点选个人素材库中的立绘/徽记：')}</div>
            <div className="flex gap-1.5 overflow-x-auto pb-1">
              {state.personalAssets.slice(0, 14).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => handlePickPersonalAsset(item.path)}
                  title={item.name}
                  className="flex w-14 shrink-0 flex-col items-center gap-0.5 rounded border border-[#32393b] bg-[#141718] p-1 hover:border-[#a4dfcf]"
                >
                  <img
                    src={engineUrl(`/api/texture/personal?path=${encodeURIComponent(item.rel_path)}`)}
                    alt={item.name}
                    className="size-9 object-contain"
                  />
                  <span className="w-full truncate text-[9px] text-[#bac4c0]">{item.name}</span>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Step 3: Theme Colors, Text, Material & Scope */}
      <div className="space-y-2.5 rounded-lg border border-[#353d3e] bg-[#191d1e] p-3">
        <div className="text-xs font-semibold text-[#dce6e2]">{t('3. 自定义主题配色、标牌文字与漆面质感')}</div>

        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <label className="grid gap-1 text-[11px] text-[#b8c2be]">
            {t('底漆主色')}
            <div className="flex items-center gap-1.5">
              <input type="color" value={primaryColor.slice(0, 7)} onChange={(e) => setPrimaryColor(e.target.value)} className="h-7 w-9 bg-transparent" />
              <span className="font-mono text-[10px]">{primaryColor}</span>
            </div>
          </label>
          <label className="grid gap-1 text-[11px] text-[#b8c2be]">
            {t('拉花副色')}
            <div className="flex items-center gap-1.5">
              <input type="color" value={secondaryColor.slice(0, 7)} onChange={(e) => setSecondaryColor(e.target.value)} className="h-7 w-9 bg-transparent" />
              <span className="font-mono text-[10px]">{secondaryColor}</span>
            </div>
          </label>
          <label className="grid gap-1 text-[11px] text-[#b8c2be]">
            {t('点缀高亮色')}
            <div className="flex items-center gap-1.5">
              <input type="color" value={accentColor.slice(0, 7)} onChange={(e) => setAccentColor(e.target.value)} className="h-7 w-9 bg-transparent" />
              <span className="font-mono text-[10px]">{accentColor}</span>
            </div>
          </label>
          <label className="grid gap-1 text-[11px] text-[#b8c2be]">
            {t('漆面材质')}
            <select value={materialMode} onChange={(e) => setMaterialMode(e.target.value as MaterialMode)} className={field}>
              <option value="matte">{t('哑光军漆')}</option>
              <option value="semi_gloss">{t('标准半光漆')}</option>
              <option value="gloss">{t('亮光烤漆')}</option>
              <option value="metal">{t('金属质感')}</option>
              <option value="pearl">{t('珠光流彩')}</option>
            </select>
          </label>
        </div>

        {extractedPalette.length > 0 && (
          <div className="flex items-center gap-1.5 text-[10px] text-[#9eb2ac]">
            <span>{t('已提取人物色板：')}</span>
            {extractedPalette.map((hex) => (
              <span
                key={hex}
                className="h-4 w-5 rounded border border-white/25"
                style={{ backgroundColor: hex }}
                title={hex}
              />
            ))}
          </div>
        )}

        <div className="grid grid-cols-2 gap-2.5">
          <label className="grid gap-1 text-[11px] text-[#b8c2be]">
            {t('主题名称 / 标牌文字（留空不生成）')}
            <input value={titleText} onChange={(e) => setTitleText(e.target.value)} className={field} />
          </label>
          <label className="grid gap-1 text-[11px] text-[#b8c2be]">
            {t('载具编号（留空不生成）')}
            <input value={numberText} onChange={(e) => setNumberText(e.target.value)} className={field} />
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-4 pt-1 text-[11px] text-[#c7d1ce]">
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={mirror} onChange={(e) => setMirror(e.target.checked)} />
            {t('左右对称镜像同步')}
          </label>
          <label className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={preserveShading}
              onChange={(e) => setPreserveShading(e.target.checked)}
            />
            {t('底漆叠加原车做旧明暗')}
          </label>
          <label className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={replaceExisting}
              onChange={(e) => setReplaceExisting(e.target.checked)}
            />
            {t('替换当前所有图层')}
          </label>
        </div>
      </div>

      </fieldset>

      <div className="sticky bottom-0 -mx-5 -mb-5 flex flex-wrap items-center justify-end gap-2 border-t border-[#49514d] bg-[#242927] px-5 py-3">
        {error && <p role="alert" className="w-full text-xs text-[#ffb1a4]">{t(diagnostic(error))}</p>}
        <div className="mr-auto flex min-w-0 max-w-full flex-wrap items-center gap-2 text-[11px] text-[#c7d1ce]">
          <span>{t('配色预览')}</span>
          <span className="flex overflow-hidden rounded border border-white/25">
            {[primaryColor, secondaryColor, accentColor].map((color, i) => (
              <span key={i} style={{ backgroundColor: color }} className="h-4 w-5" />
            ))}
          </span>
          <span className={replaceExisting ? 'text-amber-200' : ''}>
            {replaceExisting ? t('替换全部图层，新图层范围为{0}', scope) : t('追加图层至{0}', scope)}
          </span>
        </div>
        <button type="button" disabled={working} onClick={onClose} className={secondaryButton}>
          {t('取消')}
        </button>
        <button type="button" disabled={working} onClick={handleApply} className={primaryButton}>
          {applying ? <LoaderCircle className="size-3.5 animate-spin" /> : <Wand2 className="size-3.5" />}
          {applying ? t('正在智能排布生成…') : t('一键生成主题涂装')}
        </button>
      </div>
    </CommandDialog>
  );
};

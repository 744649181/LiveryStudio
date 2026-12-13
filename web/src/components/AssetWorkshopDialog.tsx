import React, { useEffect, useState } from 'react';
import {
  Check,
  Download,
  ImagePlus,
  LoaderCircle,
  Palette,
  Scissors,
  Settings,
  Sparkles,
  Wand2,
} from 'lucide-react';
import { api, engineUrl, imagePatterns } from '../api/client';
import { diagnostic, msg, translations } from '../i18n';
import { useWorkbenchStore } from '../store/useWorkbenchStore';
import type { ImageGenSettings } from '../types';
import { CommandDialog, field, primaryButton, secondaryButton } from './CommandDialog';

interface Props {
  initialTab?: 'generate' | 'refine';
  initialAssetId?: string | null;
  returnTo?: string;
  onClose: () => void;
  onPlaceAsset?: (assetId: string, name: string, width: number) => void;
  onOpenTemplateWithAsset?: (assetId: string) => void;
}

const IMAGE_PROVIDER_PRESETS = [
  { label: 'OpenAI (gpt-image-1)', protocol: 'openai_images' as const, base_url: 'https://api.openai.com/v1', model: 'gpt-image-1' },
  { label: '硅基流动 (FLUX.1-schnell)', protocol: 'openai_images' as const, base_url: 'https://api.siliconflow.cn/v1', model: 'black-forest-labs/FLUX.1-schnell' },
  { label: '本地 SD WebUI', protocol: 'sd_webui' as const, base_url: 'http://127.0.0.1:7860', model: '' },
];

export const AssetWorkshopDialog: React.FC<Props> = ({
  initialTab = 'generate',
  initialAssetId = null,
  returnTo = '',
  onClose,
  onPlaceAsset,
  onOpenTemplateWithAsset,
}) => {
  const state = useWorkbenchStore();
  const t = translations[state.language];
  const en = state.language === 'en';
  const projectAssets = Object.values(state.project?.assets || {});

  const [tab, setTab] = useState<'generate' | 'refine'>(initialTab);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  // Tab 1: AI Generation state
  const [imgSettings, setImgSettings] = useState<ImageGenSettings | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const [cfgProtocol, setCfgProtocol] = useState<'openai_images' | 'sd_webui'>('openai_images');
  const [cfgUrl, setCfgUrl] = useState('');
  const [cfgModel, setCfgModel] = useState('gpt-image-1');
  const [cfgKey, setCfgKey] = useState('');
  const [savingCfg, setSavingCfg] = useState(false);

  const [styleId, setStyleId] = useState(state.artStylePresets[0]?.id || 'itasha_character');
  const [prompt, setPrompt] = useState('');
  const [genSize, setGenSize] = useState('1024x1024');
  const [genCutout, setGenCutout] = useState(true);
  const [genOutline, setGenOutline] = useState(8);
  const [genOutlineColor, setGenOutlineColor] = useState('#FFFFFF');
  const [genSavePersonal, setGenSavePersonal] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [generatedAsset, setGeneratedAsset] = useState<{
    id: string;
    name: string;
    width: number;
    height: number;
    palette: string[];
  } | null>(null);

  // Tab 2: Local Offline Refinement state
  const [refineAssetId, setRefineAssetId] = useState<string>(
    initialAssetId || state.selectedAssetId || projectAssets[0]?.id || ''
  );
  const refineAsset = state.project?.assets[refineAssetId];
  const isDds = /\.dds$/i.test(refineAsset?.name || '');
  const [channel, setChannel] = useState('RGBA');
  const [alphaMode, setAlphaMode] = useState<'keep' | 'opaque' | 'invert'>('keep');
  const [removeBg, setRemoveBg] = useState(!isDds);
  const [bgMode, setBgMode] = useState<'auto' | 'white' | 'black' | 'custom'>('auto');
  const [bgColor, setBgColor] = useState('#FFFFFF');
  const [bgTolerance, setBgTolerance] = useState(28);
  const [bgFeather, setBgFeather] = useState(1.2);
  const [autoTrim, setAutoTrim] = useState(!isDds);
  const [outlineWidth, setOutlineWidth] = useState(0);
  const [outlineColor, setOutlineColor] = useState('#FFFFFF');
  const [refineSavePersonal, setRefineSavePersonal] = useState(true);
  const [previewB64, setPreviewB64] = useState<string | null>(null);
  const [previewPalette, setPreviewPalette] = useState<string[]>([]);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [applyingRefine, setApplyingRefine] = useState(false);
  const refineOptions = {
    alpha_mode: alphaMode,
    asset_id: refineAssetId, remove_bg: removeBg, bg_tolerance: bgTolerance, bg_feather: bgFeather,
    bg_mode: bgMode, bg_color: bgColor, auto_trim: autoTrim, outline_width: outlineWidth, outline_color: outlineColor,
  };

  const selectForRefine = (id: string, name: string) => {
    const dds = /\.dds$/i.test(name);
    setChannel('RGBA');
    setAlphaMode('keep');
    if (dds || isDds) {
      setRemoveBg(!dds);
      setAutoTrim(!dds);
      setOutlineWidth(0);
    }
    if (id !== refineAssetId) setPreviewB64(null);
    setRefineAssetId(id);
  };

  useEffect(() => {
    api
      .imageGenSettings()
      .then((res) => {
        setImgSettings(res);
        setCfgProtocol(res.protocol);
        setCfgUrl(res.base_url);
        setCfgModel(res.model);
        if (!res.base_url) setShowSettings(true);
      })
      .catch(() => {});
  }, []);

  // Live debounced preview in Local Refinement tab
  useEffect(() => {
    if (tab !== 'refine' || !refineAssetId) {
      setPreviewB64(null);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(async () => {
      setPreviewLoading(true);
      setError('');
      try {
        const res = await api.refineAssetPreview({ ...refineOptions, channel: channel.toLowerCase() });
        if (alive) {
          setPreviewB64(res.preview_b64);
          setPreviewPalette(res.palette || []);
        }
      } catch (err) {
        if (alive) setError((err as Error).message);
      } finally {
        if (alive) setPreviewLoading(false);
      }
    }, 180);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [tab, refineAssetId, refineAsset?.sha256, channel, alphaMode, removeBg, bgMode, bgColor, bgTolerance, bgFeather, autoTrim, outlineWidth, outlineColor]);

  const handleSaveImageSettings = async () => {
    setSavingCfg(true);
    setError('');
    setNotice('');
    try {
      const saved = await api.saveImageGenSettings({
        protocol: cfgProtocol,
        base_url: cfgUrl.trim(),
        model: cfgModel.trim(),
        ...(cfgKey ? { api_key: cfgKey } : {}),
      });
      setImgSettings(saved);
      setCfgKey('');
      setShowSettings(false);
      setNotice(t('图像模型接口配置已保存。'));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSavingCfg(false);
    }
  };

  const handleGenerate = async () => {
    if (!prompt.trim() || generating) return;
    setGenerating(true);
    setError('');
    setNotice('');
    try {
      const res = await api.generateLiveryArt({
        prompt: prompt.trim(),
        style_id: styleId,
        size: genSize,
        auto_cutout: genCutout,
        outline_width: genOutline,
        outline_color: genOutlineColor,
        save_to_personal: genSavePersonal,
      });
      useWorkbenchStore.getState().mergeImportedAssets(res.project);
      useWorkbenchStore.setState({
        revision: res.revision,
        personalAssetsDir: res.personal_assets_dir,
        personalAssets: res.personal_assets,
        selectedAssetId: res.asset.id,
        statusMessage: msg('AI 立绘「{0}」已生成并入库。', res.asset.name),
      });
      setGeneratedAsset({ ...res.asset, palette: res.palette });
      selectForRefine(res.asset.id, res.asset.name);
      setNotice(t('生成完成！可直接放置到车模、继续精修，或一键套用主题涂装模板。'));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setGenerating(false);
    }
  };

  const handleImportForRefine = async () => {
    const dlg = await api.nativeDialog('open', {
      title: t('选择要抠图/精修的图片'),
      filetypes: [[t('图像素材'), imagePatterns]],
    });
    if (!dlg.path) return;
    try {
      const res = await api.importAssetPath(dlg.path);
      useWorkbenchStore.getState().mergeImportedAssets(res.project);
      useWorkbenchStore.setState({ selectedAssetId: res.asset.id });
      selectForRefine(res.asset.id, res.asset.name);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleApplyRefine = async (action: 'new' | 'replace' | 'dds') => {
    if (!refineAsset || applyingRefine) return;
    setApplyingRefine(true);
    setError('');
    setNotice('');
    try {
      if (action === 'dds') {
        const dlg = await api.nativeDialog('save', {
          title: t('导出精修结果为 DDS'),
          initial_file: refineAsset.name.replace(/\.[^.]+$/, '') + '_edited.dds',
          default_ext: '.dds',
          filetypes: [['DDS (RGBA8)', '*.dds']],
        });
        if (!dlg.path) return;
        const saved = await api.exportAssetDds(refineOptions, dlg.path);
        setNotice(t('已导出 DDS（{0}×{1}）至 {2}', saved.width, saved.height, saved.path));
        return;
      }
      const replace = action === 'replace';
      const res = await api.refineAssetApply({
        ...refineOptions,
        replace,
        save_to_personal: refineSavePersonal,
      });
      state.commitMutation(replace ? '替换精修素材' : '保存精修素材', (draft) => {
        draft.assets = res.project.assets;
      });
      useWorkbenchStore.setState({
        personalAssetsDir: res.personal_assets_dir,
        personalAssets: res.personal_assets,
        selectedAssetId: res.asset.id,
        statusMessage: msg('素材「{0}」已完成精修并保存。', res.asset.name),
      });
      selectForRefine(res.asset.id, res.asset.name);
      setNotice(t('精修已保存至工程素材箱！'));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setApplyingRefine(false);
    }
  };

  const applySwatchAsBasePaint = (hex: string) => {
    state.commitMutation(msg('套用提取配色 {0}', hex), (draft) => {
      draft.nodes.unshift({
        id: `recolor_${Math.random().toString(36).slice(2, 10)}`,
        kind: 'fill_recolor',
        name: `${t('主题底漆')} ${hex}`,
        visible: true,
        solo: false,
        locked: false,
        opacity: 1,
        blend_mode: 'normal',
        detail_preserve: 0,
        scope: state.activeScope || '',
        material: { mode: 'semi_gloss', smoothness: 0.42, metalness: 0 },
        color_spec: {
          mode: 'solid',
          target_color: hex,
          strength: 1,
          preserve_shading: false,
          sample_color: '#FFFFFF',
          tolerance: 12,
          hue_shift: 0,
          saturation: 0,
          lightness: 0,
        },
      });
    });
    setNotice(t('已将配色 {0} 应用为底漆层。', hex));
  };

  return (
    <CommandDialog
      title={t('AI 立绘生成与素材精修工坊')}
      width="w-[740px]"
      returnTo={returnTo}
      onClose={() => {
        if (generating || applyingRefine) setNotice(t('请等待素材处理完成再关闭。'));
        else onClose();
      }}
    >
      {/* Top Mode Switcher */}
      <div className="grid grid-cols-2 gap-1.5 rounded-lg border border-[#3a4242] bg-[#181c1d] p-1">
        <button
          type="button"
          aria-pressed={tab === 'generate'}
          onClick={() => { setTab('generate'); setError(''); setNotice(''); }}
          className={`flex items-center justify-center gap-1.5 rounded-md py-2 text-xs font-semibold transition ${
            tab === 'generate'
              ? 'bg-gradient-to-r from-[#4b6cff] to-[#8758ff] text-white shadow'
              : 'text-[#aeb8b5] hover:text-white'
          }`}
        >
          <Sparkles className="size-3.5" /> {t('AI 痛车立绘 / 徽记生成')}
        </button>
        <button
          type="button"
          aria-pressed={tab === 'refine'}
          onClick={() => { setTab('refine'); setError(''); setNotice(''); }}
          className={`flex items-center justify-center gap-1.5 rounded-md py-2 text-xs font-semibold transition ${
            tab === 'refine'
              ? 'bg-[#2a433d] text-[#c7f5e8] border border-[#6cb8a4]/50'
              : 'text-[#aeb8b5] hover:text-white'
          }`}
        >
          <Scissors className="size-3.5" /> {t('本地抠图与痛车精修（离线免费）')}
        </button>
      </div>

      {tab === 'generate' ? (
        <div className="space-y-3">
          {/* Image Model Endpoint Config Header */}
          <div className="rounded-lg border border-[#3d4459] bg-[#1a1d28] p-2.5 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="text-[11px] text-[#aeb6d4]">{t('生图接口')}</div>
                <div className="truncate font-medium text-[#eef0ff]">
                  {imgSettings?.base_url
                    ? `${imgSettings.model || imgSettings.protocol} · ${imgSettings.base_url}`
                    : t('尚未配置图像生成接口（支持 OpenAI / 硅基流动 FLUX / 本地 SD WebUI）')}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowSettings((v) => !v)}
                className={secondaryButton}
              >
                <Settings className="size-3.5" /> {showSettings ? t('收起配置') : t('接口设置')}
              </button>
            </div>

            {showSettings && (
              <div className="space-y-2.5 border-t border-[#32384c] pt-2.5">
                <div className="flex flex-wrap gap-1.5">
                  {IMAGE_PROVIDER_PRESETS.map((p) => (
                    <button
                      key={p.label}
                      type="button"
                      onClick={() => {
                        setCfgProtocol(p.protocol);
                        setCfgUrl(p.base_url);
                        setCfgModel(p.model);
                      }}
                      className="rounded border border-[#4a5275] bg-[#23283d] px-2 py-1 text-[10px] text-[#cfd5ff] hover:border-[#848eff]"
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <label className="grid gap-1 text-[11px] text-[#c2c8de]">
                    {t('接口协议')}
                    <select
                      value={cfgProtocol}
                      onChange={(e) => setCfgProtocol(e.target.value as 'openai_images' | 'sd_webui')}
                      className={field}
                    >
                      <option value="openai_images">{t('OpenAI 兼容 Images API')}</option>
                      <option value="sd_webui">{t('本地 Stable Diffusion WebUI')}</option>
                    </select>
                  </label>
                  <label className="grid gap-1 text-[11px] text-[#c2c8de]">
                    {t('模型 ID')}
                    <input
                      value={cfgModel}
                      onChange={(e) => setCfgModel(e.target.value)}
                      placeholder="gpt-image-1 / FLUX.1-schnell"
                      className={field}
                    />
                  </label>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <label className="grid gap-1 text-[11px] text-[#c2c8de]">
                    {t('接口地址')}
                    <input
                      value={cfgUrl}
                      onChange={(e) => setCfgUrl(e.target.value)}
                      placeholder="https://api.siliconflow.cn/v1"
                      className={field}
                    />
                  </label>
                  <label className="grid gap-1 text-[11px] text-[#c2c8de]">
                    API Key
                    <input
                      type="password"
                      value={cfgKey}
                      onChange={(e) => setCfgKey(e.target.value)}
                      placeholder={imgSettings?.has_api_key ? t('已保存密钥，输入可替换') : t('本地服务可留空')}
                      className={field}
                    />
                  </label>
                </div>
                <div className="flex justify-end">
                  <button
                    type="button"
                    disabled={savingCfg || !cfgUrl.trim()}
                    onClick={handleSaveImageSettings}
                    className={primaryButton}
                  >
                    {savingCfg ? t('保存中…') : t('保存生图配置')}
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Style Presets */}
          <div className="space-y-1.5">
            <div className="text-[11px] font-medium text-[#c8d1ce]">{t('选择画风与贴花类型')}</div>
            <div className="grid grid-cols-3 gap-1.5 sm:grid-cols-5">
              {state.artStylePresets.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  aria-pressed={styleId === preset.id}
                  onClick={() => setStyleId(preset.id)}
                  title={en ? preset.hint_en : preset.hint}
                  className={`rounded-md border px-2 py-1.5 text-center text-[11px] transition ${
                    styleId === preset.id
                      ? 'border-[#968eff] bg-[#2c2a54] text-[#eef0ff] font-semibold'
                      : 'border-[#373d40] bg-[#1c2022] text-[#c2cac7] hover:border-[#667185]'
                  }`}
                >
                  {en ? preset.label_en : preset.label}
                </button>
              ))}
            </div>
          </div>

          {/* Prompt & Options */}
          <label className="grid gap-1.5 text-xs font-medium">
            {t('描述你想生成的痛车人物 / 徽记')}
            <textarea
              rows={3}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder={t('例如：狐耳棕色长发机娘，自信微笑举手致意，黑金夹克，赛璐璐高饱和画风')}
              className={`${field} resize-y`}
            />
          </label>

          <div className="grid grid-cols-2 gap-2.5 rounded-lg border border-[#343b3c] bg-[#1a1e1f] p-2.5 sm:grid-cols-4">
            <label className="grid gap-1 text-[11px] text-[#b8c2be]">
              {t('画面尺寸')}
              <select value={genSize} onChange={(e) => setGenSize(e.target.value)} className={field}>
                <option value="1024x1024">1:1 (1024×1024)</option>
                <option value="1536x1024">3:2 (1536×1024)</option>
                <option value="1024x1536">2:3 (1024×1536)</option>
              </select>
            </label>
            <label className="grid gap-1 text-[11px] text-[#b8c2be]">
              {t('贴纸白边 ({0}px)', genOutline)}
              <input
                type="range"
                min={0}
                max={24}
                value={genOutline}
                onChange={(e) => setGenOutline(Number(e.target.value))}
                className="mt-2"
              />
            </label>
            <label className="grid gap-1 text-[11px] text-[#b8c2be]">
              {t('描边颜色')}
              <input
                type="color"
                value={genOutlineColor}
                onChange={(e) => setGenOutlineColor(e.target.value)}
                className="h-7 w-full rounded bg-transparent"
              />
            </label>
            <div className="flex flex-col justify-center gap-1.5 text-[11px]">
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={genCutout} onChange={(e) => setGenCutout(e.target.checked)} />
                {t('自动抠图去白底')}
              </label>
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={genSavePersonal}
                  onChange={(e) => setGenSavePersonal(e.target.checked)}
                />
                {t('存入个人素材库')}
              </label>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-end gap-2">
            <p className="flex-1 min-w-48 text-[11px] text-[#b6c5c0]">
              {!imgSettings?.base_url ? t('先保存生图接口配置，或切换到本地抠图。')
                : !prompt.trim() ? t('填写画面描述后即可生成。')
                : t('描述将发往配置的生图服务，可能产生费用。')}
            </p>
            <button
              type="button"
              disabled={generating || !prompt.trim() || !imgSettings?.base_url}
              onClick={handleGenerate}
              className="inline-flex items-center gap-1.5 rounded-md bg-gradient-to-r from-[#4b6cff] to-[#8758ff] px-4 py-2 text-xs font-semibold text-white shadow hover:brightness-110 disabled:opacity-40"
            >
              {generating ? <LoaderCircle className="size-3.5 animate-spin" /> : <Sparkles className="size-3.5" />}
              {generating ? t('正在生成素材…') : t('立即生成痛车素材')}
            </button>
          </div>

          {/* Result Preview + Auto Palette */}
          {generatedAsset && (
            <div className="flex flex-wrap items-center gap-3 rounded-lg border border-[#54649c] bg-[#1a1f2c] p-3">
              <div
                className="size-24 shrink-0 rounded border border-[#3a4252] flex items-center justify-center overflow-hidden p-1"
                style={{
                  backgroundImage:
                    'linear-gradient(45deg, #252930 25%, transparent 25%), linear-gradient(-45deg, #252930 25%, transparent 25%), linear-gradient(45deg, transparent 75%, #252930 75%), linear-gradient(-45deg, transparent 75%, #252930 75%)',
                  backgroundSize: '12px 12px',
                  backgroundPosition: '0 0, 0 6px, 6px -6px, -6px 0px',
                }}
              >
                <img
                  src={engineUrl(`/api/texture/asset/${generatedAsset.id}?t=${Date.now()}`)}
                  alt={generatedAsset.name}
                  className="max-h-full max-w-full object-contain"
                />
              </div>
              <div className="min-w-0 flex-1 space-y-2">
                <div className="font-semibold text-[#eef2ff] truncate">{generatedAsset.name}</div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[10px] text-[#aeb6d4]">{t('提取主题色：')}</span>
                  {generatedAsset.palette.map((hex) => (
                    <button
                      key={hex}
                      type="button"
                      onClick={() => applySwatchAsBasePaint(hex)}
                      title={t('点击设为整车底漆颜色 {0}', hex)}
                      className="h-5 w-6 rounded border border-white/30 shadow-sm hover:scale-110 transition"
                      style={{ backgroundColor: hex }}
                    />
                  ))}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {onPlaceAsset && (
                    <button
                      type="button"
                      onClick={() => {
                        onPlaceAsset(generatedAsset.id, generatedAsset.name, generatedAsset.width);
                        onClose();
                      }}
                      className={primaryButton}
                    >
                      <Check className="size-3.5" /> {t('贴到车模上')}
                    </button>
                  )}
                  {onOpenTemplateWithAsset && (
                    <button
                      type="button"
                      onClick={() => {
                        onClose();
                        onOpenTemplateWithAsset(generatedAsset.id);
                      }}
                      className={secondaryButton}
                    >
                      <Wand2 className="size-3.5 text-[#a4dfcf]" /> {t('套用痛车主题模板')}
                    </button>
                  )}
                  <button type="button" onClick={() => setTab('refine')} className={secondaryButton}>
                    <Scissors className="size-3.5" /> {t('微调抠图与白边')}
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      ) : (
        /* Tab 2: Local Offline Cutout, Sticker Outline & Harmony Palette */
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            <select
              aria-label={t('选择要精修的素材')}
              value={refineAssetId}
              onChange={(e) => selectForRefine(e.target.value, state.project?.assets[e.target.value]?.name || '')}
              className={`${field} flex-1`}
            >
              <option value="">{t('请选择工程素材，或点击右侧导入新图…')}</option>
              {projectAssets.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({a.width}×{a.height})
                </option>
              ))}
            </select>
            <button type="button" onClick={handleImportForRefine} className={secondaryButton}>
              <ImagePlus className="size-3.5 text-[#a4dfcf]" /> {t('导入新图')}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-[260px_1fr]">
            {/* Live Checkerboard Preview */}
            <div className="space-y-2">
              <div
                className="relative flex h-60 w-full items-center justify-center overflow-hidden rounded-lg border border-[#3a4242] p-2"
                style={{
                  backgroundColor: '#191c1e',
                  backgroundImage:
                    'linear-gradient(45deg, #272c2f 25%, transparent 25%), linear-gradient(-45deg, #272c2f 25%, transparent 25%), linear-gradient(45deg, transparent 75%, #272c2f 75%), linear-gradient(-45deg, transparent 75%, #272c2f 75%)',
                  backgroundSize: '16px 16px',
                  backgroundPosition: '0 0, 0 8px, 8px -8px, -8px 0px',
                }}
              >
                {previewB64 ? (
                  <img
                    src={`data:image/png;base64,${previewB64}`}
                    alt={t('精修实时预览')}
                    className="max-h-full max-w-full object-contain"
                  />
                ) : (
                  <span className="text-[11px] text-[#8a9490]">
                    {refineAssetId ? t('正在生成透明底预览…') : t('先选择或导入一张图片')}
                  </span>
                )}
                {previewLoading && (
                  <div className="absolute right-2 top-2 rounded bg-[#141718]/85 px-1.5 py-0.5 text-[10px] text-[#a4dfcf] flex items-center gap-1">
                    <LoaderCircle className="size-3 animate-spin" /> {t('处理中')}
                  </div>
                )}
              </div>

              <button
                type="button"
                className={secondaryButton + ' w-full justify-center'}
                disabled={!refineAsset || refineAsset.missing || applyingRefine}
                title={t('按原图分辨率处理并另存无损 RGBA8 贴图，保留 Alpha 通道。')}
                onClick={() => handleApplyRefine('dds')}
              >
                <Download className="size-3.5 text-[#a4dfcf]" /> {t('导出 DDS…')}
              </button>
              {previewPalette.length > 0 && (
                <div className="rounded-md border border-[#343b3c] bg-[#181c1d] p-2 space-y-1.5">
                  <div className="flex items-center gap-1 text-[10px] text-[#b4c2bd]">
                    <Palette className="size-3 text-[#a4dfcf]" /> {t('和谐配色提取（点击设为底漆）')}
                  </div>
                  <div className="flex gap-1.5">
                    {previewPalette.map((hex) => (
                      <button
                        key={hex}
                        type="button"
                        onClick={() => applySwatchAsBasePaint(hex)}
                        title={t('点击设为整车底漆颜色 {0}', hex)}
                        className="flex-1 h-6 rounded border border-white/25 hover:scale-105 transition"
                        style={{ backgroundColor: hex }}
                      />
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Controls */}
            <div className="space-y-3 rounded-lg border border-[#343b3c] bg-[#1a1e1f] p-3">
              {isDds && (
                <div className="space-y-2 border-b border-[#343b3c] pb-3">
                  <div className="flex items-center gap-3" role="group" aria-label={t('预览通道')}>
                    <span>{t('预览通道')}</span>
                    {['RGBA', 'RGB', 'Alpha'].map(label => (
                      <button type="button" key={label} aria-pressed={channel === label}
                        className="flex-1 rounded border border-[#434b48] py-1.5 text-[#c0cac6] hover:bg-[#333c38] aria-pressed:border-[#80b7a9] aria-pressed:bg-[#2d423e] aria-pressed:text-[#a4dfcf]"
                        onClick={() => setChannel(label)}>{label}</button>
                    ))}
                  </div>
                  <label className="flex items-center gap-3">
                    {t('透明通道')}
                    <select className={field + ' flex-1'} value={alphaMode}
                      onChange={e => setAlphaMode(e.target.value as typeof alphaMode)}>
                      <option value="keep">{t('保留原始 Alpha')}</option>
                      <option value="invert">{t('反转 Alpha')}</option>
                      <option value="opaque">{t('全部设为不透明')}</option>
                    </select>
                  </label>
                  <p className="text-[11px] text-[#a6b1ac]">{t('仅编辑最高分辨率图像。精修结果保存为无损 DDS，预览通道不影响输出。')}</p>
                </div>
              )}
              <div className="space-y-2">
                <label className="flex items-center gap-2 font-medium text-[#e4ece8]">
                  <input type="checkbox" checked={removeBg} onChange={(e) => setRemoveBg(e.target.checked)} />
                  {t('智能边缘连通抠图（保留人物眼白与内部浅色）')}
                </label>

                {removeBg && (
                  <div className="space-y-2 pl-5">
                    <div className="grid grid-cols-2 gap-2">
                      <select
                        value={bgMode}
                        onChange={(e) => setBgMode(e.target.value as 'auto' | 'white' | 'black' | 'custom')}
                        className={field}
                      >
                        <option value="auto">{t('自动识别四角底色')}</option>
                        <option value="white">{t('去纯白底')}</option>
                        <option value="black">{t('去纯黑底')}</option>
                        <option value="custom">{t('自定义背景色')}</option>
                      </select>
                      {bgMode === 'custom' && (
                        <input
                          type="color"
                          value={bgColor}
                          onChange={(e) => setBgColor(e.target.value)}
                          className="h-8 w-full rounded bg-transparent"
                        />
                      )}
                    </div>

                    <label className="block text-[11px] text-[#b8c2be]">
                      {t('抠图容差 ({0})', bgTolerance)}
                      <input
                        type="range"
                        min={5}
                        max={85}
                        value={bgTolerance}
                        onChange={(e) => setBgTolerance(Number(e.target.value))}
                        className="w-full mt-1"
                      />
                    </label>
                    <label className="block text-[11px] text-[#b8c2be]">
                      {t('边缘抗锯齿羽化 ({0})', bgFeather.toFixed(1))}
                      <input
                        type="range"
                        min={0}
                        max={30}
                        value={Math.round(bgFeather * 10)}
                        onChange={(e) => setBgFeather(Number(e.target.value) / 10)}
                        className="w-full mt-1"
                      />
                    </label>
                  </div>
                )}
              </div>

              <label className="flex items-center gap-2 text-xs text-[#dce5e1]">
                <input type="checkbox" checked={autoTrim} onChange={(e) => setAutoTrim(e.target.checked)} />
                {t('自动裁切四周多余透明空白')}
              </label>

              <div className="space-y-1.5 border-t border-[#2f3638] pt-2.5">
                <div className="flex items-center justify-between text-[11px] text-[#c7d1ce]">
                  <span>{t('痛车贴纸外描边 ({0} px)', outlineWidth)}</span>
                  <input
                    type="color"
                    value={outlineColor}
                    onChange={(e) => setOutlineColor(e.target.value)}
                    className="h-5 w-7 bg-transparent"
                    title={t('描边颜色')}
                  />
                </div>
                <input
                  type="range"
                  min={0}
                  max={28}
                  value={outlineWidth}
                  onChange={(e) => setOutlineWidth(Number(e.target.value))}
                  className="w-full"
                />
              </div>

              <label className="flex items-center gap-2 text-[11px] text-[#c0cac6]">
                <input
                  type="checkbox"
                  checked={refineSavePersonal}
                  onChange={(e) => setRefineSavePersonal(e.target.checked)}
                />
                {t('同时收藏到个人素材库（跨载具复用）')}
              </label>

              <div className="flex flex-wrap justify-end gap-2 border-t border-[#2f3638] pt-2.5">
                <button
                  type="button"
                  disabled={!refineAssetId || applyingRefine}
                  onClick={() => handleApplyRefine('new')}
                  className={secondaryButton}
                >
                  {t('另存为新素材')}
                </button>
                <button
                  type="button"
                  disabled={!refineAssetId || applyingRefine}
                  onClick={() => handleApplyRefine('replace')}
                  className={primaryButton}
                >
                  {applyingRefine ? t('保存中…') : t('覆盖原素材并刷新图层')}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {error && <p role="alert" className="text-xs text-[#ffb1a4]">{t(diagnostic(error))}</p>}
      {notice && <p role="status" className="text-xs text-[#a4dfcf]">{notice}</p>}
    </CommandDialog>
  );
};

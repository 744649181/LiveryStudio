import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Bookmark,
  BookmarkPlus,
  Camera,
  ChevronDown,
  ChevronUp,
  Circle,
  CircleDot,
  Eye,
  FolderInput,
  FolderOpen,
  FolderPlus,
  ImagePlus,
  Layers,
  Link2,
  PaintBucket,
  Pipette,
  Plus,
  RefreshCw,
  Scissors,
  Shapes,
  SlidersHorizontal,
  Sparkles,
  Square,
  Star,
  Tag,
  Trash2,
  Type,
  Wand2,
  X,
} from 'lucide-react';
import { api, engineUrl, importBatchSize } from '../api/client';
import { diagnostic, msg, scopeLabel, translations } from '../i18n';
import { flushWorkbenchSync, uid, useWorkbenchStore } from '../store/useWorkbenchStore';
import type { PersonalAssetItem, ShapeKind } from '../types';
import { CommandDialog, secondaryButton } from './CommandDialog';
import { AssetWorkshopDialog } from './AssetWorkshopDialog';
import { TemplateWizardDialog } from './TemplateWizardDialog';

const SHAPE_TEMPLATES: { id: ShapeKind; label: string; hint: string }[] = [
  { id: 'stripe', label: '色带 / 渐变', hint: '机身色带、识别条、渐变饰带' },
  { id: 'hazard', label: '警示斜纹', hint: '工业/工程斜向警示条纹' },
  { id: 'double_line', label: '双平行线', hint: '双条包边线与饰条' },
  { id: 'chevron', label: '折角箭纹', hint: 'V 形战术识别箭纹' },
  { id: 'frame', label: '圆角边框', hint: '徽章或文字装饰线框' },
  { id: 'circle', label: '圆形 / 徽环', hint: '圆形衬底或战术圆环' },
  { id: 'roundel', label: '同心圆徽', hint: '经典同心圆机徽与靶环' },
  { id: 'star', label: '五角星徽', hint: '经典五角星识别徽记' },
];

export const LeftDock: React.FC = () => {
  const state = useWorkbenchStore();
  const t = translations[state.language];
  const {
    project,
    vehicleMeta,
    builtinElements,
    personalAssets,
    personalAssetsDir,
    leftTab: tab,
    activeScope,
    comboDraft,
    draftPreviewIsolated,
    hoveredDraftMember,
    activeTool,
    selectedAssetId,
    pendingNode,
    inspectedFaceInfo,
  } = state;
  const setTab = state.setLeftTab;

  const [libraryTab, setLibraryTab] = useState<'personal' | 'builtin'>(
    personalAssets.length > 0 ? 'personal' : 'builtin'
  );
  const [categoryFilter, setCategoryFilter] = useState<string>('全部');
  const [personalCategory, setPersonalCategory] = useState<string>('全部');
  const [assetQuery, setAssetQuery] = useState('');
  const [shapesOpen, setShapesOpen] = useState(false);
  const [workshopState, setWorkshopState] = useState<{ open: boolean; tab: 'generate' | 'refine'; assetId?: string | null }>({
    open: false,
    tab: 'generate',
    assetId: null,
  });
  const [templateWizard, setTemplateWizard] = useState<{ open: boolean; characterAssetId?: string | null }>({
    open: false,
    characterAssetId: null,
  });
  const [newGroupName, setNewGroupName] = useState('');
  const [newBookmarkName, setNewBookmarkName] = useState('');
  const [removed, setRemoved] = useState<PersonalAssetItem[] | null>(null);
  const [recycle, setRecycle] = useState<PersonalAssetItem | null>(null);
  const [recycling, setRecycling] = useState(false);
  const [libraryError, setLibraryError] = useState('');
  const [batch, setBatch] = useState<{ total: number; done: number; running: boolean;
    failures: { path: string; reason: string }[] } | null>(null);
  const stopBatch = React.useRef(false);

  const personalCategories = useMemo(() => {
    const set = new Set<string>(['全部']);
    personalAssets.forEach((el) => set.add(el.category));
    return Array.from(set);
  }, [personalAssets]);

  const filteredPersonal = useMemo(() => {
    const query = assetQuery.trim().toLowerCase();
    return personalAssets.filter((el) => {
      if (personalCategory !== '全部' && el.category !== personalCategory) return false;
      return !query || el.name.toLowerCase().includes(query) || el.category.toLowerCase().includes(query);
    });
  }, [personalAssets, personalCategory, assetQuery]);

  const categories = useMemo(() => {
    const set = new Set<string>(['全部']);
    builtinElements.forEach((el) => set.add(el.category));
    return Array.from(set);
  }, [builtinElements]);

  const filteredBuiltins = useMemo(() => {
    const query = assetQuery.trim().toLowerCase();
    return builtinElements.filter((el) => {
      if (categoryFilter !== '全部' && el.category !== categoryFilter) return false;
      return el.name.toLowerCase().includes(query) || t(el.name).toLowerCase().includes(query);
    });
  }, [builtinElements, categoryFilter, assetQuery, t]);

  const assetUsageCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    if (!project) return counts;
    const walk = (nodes: typeof project.nodes) => {
      for (const n of nodes) {
        if (n.asset_id) counts[n.asset_id] = (counts[n.asset_id] || 0) + 1;
        if (n.children) walk(n.children);
      }
    };
    walk(project.nodes);
    return counts;
  }, [project]);

  const handleImportExternalImage = async () => {
    const dlg = await api.nativeDialog('open', {
      title: t('导入图片素材至工程素材箱'),
      filetypes: [[t('图像素材'), '*.png *.webp *.jpg *.jpeg *.tga *.bmp']],
    });
    if (!dlg.path) return;
    try {
      const res = await api.importAssetPath(dlg.path);
      useWorkbenchStore.getState().mergeImportedAssets(res.project);
      armAssetPlacement(res.asset.id, res.asset.name, false, res.asset.width);
    } catch (err) {
      state.setStatus(msg('导入素材失败：{0}', diagnostic((err as Error).message)));
    }
  };

  const importBatch = async (source: string | string[], saveToPersonal: boolean) => {
    const folder = typeof source === 'string' ? source : undefined;
    const failures: { path: string; reason: string }[] = [];
    let total = 0, done = 0, imported = 0;
    let last: Awaited<ReturnType<typeof api.importAssetMany>> | undefined;
    stopBatch.current = false;
    setBatch({ total, done, failures, running: true });
    state.setBusy(true);
    try {
      await flushWorkbenchSync();
      let result = typeof source === 'string'
        ? await api.importAssetFolder(source, saveToPersonal)
        : await api.importAssetMany(source, saveToPersonal);
      total = result.total;
      const remaining = result.remaining;
      while (true) {
        last = result;
        imported += result.count;
        done = total - remaining.length;
        failures.push(...result.failures);
        if (!remaining.length || stopBatch.current) break;
        setBatch({ total, done, failures: [...failures], running: true });
        result = await api.importAssetMany(remaining.splice(0, importBatchSize), saveToPersonal, '', folder);
      }
    } catch (err) {
      failures.push({ path: folder || '', reason: (err as Error).message });
    } finally {
      if (last) {
        useWorkbenchStore.getState().mergeImportedAssets(last.project);
        useWorkbenchStore.setState({
          revision: last.revision, personalAssetsDir: last.personal_assets_dir, personalAssets: last.personal_assets,
        });
        if (saveToPersonal) setLibraryTab('personal');
      }
      state.setBusy(false);
      const incomplete = failures.length > 0 || done < total;
      setBatch(incomplete ? { total, done, failures, running: false } : null);
      state.setStatus(incomplete
        ? msg('已处理 {0}/{1} 个文件，{2} 项异常。', done, total, failures.length)
        : total === 0 ? msg('没有找到支持的图片，请检查文件类型。')
        : saveToPersonal ? msg('已导入并收藏 {0} 张图片，工程内相同图片合并显示。', imported)
        : msg('已导入 {0} 张图片，工程内相同图片合并显示。', imported));
    }
  };

  const handleBatchImportFiles = async (saveToPersonal = false) => {
    const dlg = await api.nativeDialogMany({
      title: saveToPersonal ? t('批量添加图片到个人素材库') : t('批量导入多张图片到当前工程'),
      filetypes: [[t('图像素材'), '*.png *.webp *.jpg *.jpeg *.tga *.bmp']],
    });
    if (dlg.paths?.length) await importBatch(dlg.paths, saveToPersonal);
  };

  const handleBatchImportFolder = async (saveToPersonal = false) => {
    const dlg = await api.nativeDialog('folder', {
      title: saveToPersonal ? t('选择要批量收入个人素材库的文件夹') : t('选择要批量导入的素材文件夹'),
    });
    if (dlg.path) await importBatch(dlg.path, saveToPersonal);
  };

  const handleChangePersonalDir = async () => {
    const dlg = await api.nativeDialog('folder', {
      title: t('选择个人常驻素材库目录'),
      initial_dir: personalAssetsDir || undefined,
    });
    if (!dlg.path) return;
    try {
      const res = await api.updateSettings({ personal_assets_dir: dlg.path });
      setPersonalCategory('全部');
      setAssetQuery('');
      useWorkbenchStore.setState({
        personalAssetsDir: res.personal_assets_dir,
        personalAssets: res.personal_assets,
        statusMessage: msg('个人素材库已切换至 {0}（共 {1} 个素材）。', res.personal_assets_dir, res.personal_assets.length),
      });
      setLibraryTab('personal');
    } catch (err) {
      state.setStatus(diagnostic((err as Error).message));
    }
  };

  const handleSaveAssetToPersonal = async (assetId: string, name: string) => {
    try {
      const res = await api.saveToPersonalAssets({ asset_id: assetId });
      useWorkbenchStore.setState({
        personalAssetsDir: res.dir,
        personalAssets: res.items,
        statusMessage: msg('已将「{0}」收藏到个人素材库，下次换车可直接复用。', name),
      });
    } catch (err) {
      state.setStatus(diagnostic((err as Error).message));
    }
  };

  const manageAsset = async (item: PersonalAssetItem, action: 'delete' | 'restore' | 'recycle' | 'reveal') => {
    setLibraryError('');
    try {
      if (action === 'reveal') {
        await api.revealPersonalAsset(item);
        state.setStatus(msg('文件位置：{0}', item.path));
        return;
      }
      if (action === 'recycle') {
        setRecycling(true);
        await flushWorkbenchSync();
      }
      const res = await api.updatePersonalAsset(action, item);
      useWorkbenchStore.setState({
        personalAssetsDir: res.dir,
        personalAssets: res.items,
        statusMessage: action === 'delete'
          ? msg('已移除「{0}」，原文件保留。可在「已移除」中恢复。', item.name)
          : action === 'restore' ? msg('已恢复「{0}」。', item.name)
          : msg('「{0}」已移至 Windows 回收站，可在回收站中还原。', item.filename),
      });
      setRecycle(null);
      setRemoved(null);
      setPersonalCategory('全部');
      setAssetQuery('');
    } catch (err) {
      setLibraryError((err as Error).message);
      state.setStatus(diagnostic((err as Error).message));
    } finally {
      setRecycling(false);
    }
  };

  const armAssetPlacement = (assetId: string, name: string, isTile: boolean, naturalWidth: number, toggle = false) => {
    state.armNewLayer({
      id: uid(isTile ? 'tile' : 'decal'),
      kind: isTile ? 'tile' : 'decal',
      name: name.replace(/\.[^.]+$/, ''),
      visible: true,
      solo: false,
      locked: false,
      opacity: isTile ? 0.35 : 1,
      blend_mode: 'normal',
      detail_preserve: isTile ? 0.3 : 0.15,
      scope: activeScope || '',
      material: { mode: 'inherit', smoothness: 0.42, metalness: 0 },
      asset_id: assetId,
      view: state.viewName,
      camera: [...state.camera],
      x: 800,
      y: 480,
      width: isTile ? Math.min(naturalWidth, 1600) : 220,
      height: null,
      angle: 0,
      flip_x: false,
      flip_y: false,
      mirror: false,
      crop: [0, 0, 0, 0],
      feather: [0, 0, 0, 0],
      normal_falloff: [70, 88],
    }, toggle);
  };

  const handleUseBuiltin = async (path: string, isTile: boolean) => {
    try {
      const res = await api.importAssetPath(path);
      useWorkbenchStore.getState().mergeImportedAssets(res.project);
      armAssetPlacement(res.asset.id, res.asset.name, isTile, res.asset.width);
    } catch (err) {
      state.setStatus(msg('载入内置元素失败：{0}', diagnostic((err as Error).message)));
    }
  };

  const handleRelinkOrReplace = async (assetId: string) => {
    const dlg = await api.nativeDialog('open', {
      title: t('重新链接或替换工程素材（所有引用此素材的图层将同步更新）'),
      filetypes: [[t('图像素材'), '*.png *.webp *.jpg *.jpeg *.tga *.bmp']],
    });
    if (!dlg.path) return;
    try {
      const res = await api.relinkAsset(assetId, dlg.path);
      state.commitMutation('替换/重链工程素材', (draft) => {
        draft.assets = res.project.assets;
      });
      state.setStatus('素材已更新，所有关联图层已实时刷新。');
    } catch (err) {
      state.setStatus(msg('重链失败：{0}', diagnostic((err as Error).message)));
    }
  };

  if (!project) return null;

  const projectAssets = Object.values(project.assets);

  return (
    <aside aria-label={t('素材与分区')} className="studio-dock w-72 bg-[#242527] border-r border-[#34363a] flex flex-col shrink-0 text-xs z-20">
      {/* Top Tabs */}
      <div role="group" aria-label={t('素材与分区面板')} className="dock-tabs grid grid-cols-2 bg-[#1c1d1f] border-b border-[#34363a]">
        <button
          aria-pressed={tab === 'assets'}
          onClick={() => setTab('assets')}
          className={`py-2.5 font-medium border-b-2 transition ${
            tab === 'assets'
              ? 'border-[#a4dfcf] text-[#f4f4f2] bg-[#242527]'
              : 'border-transparent text-[#9fa2a6] hover:text-white'
          }`}
        >
          {t('素材箱与生成')}
        </button>
        <button
          aria-pressed={tab === 'regions'}
          onClick={() => setTab('regions')}
          className={`py-2.5 font-medium border-b-2 transition ${
            tab === 'regions'
              ? 'border-[#a4dfcf] text-[#f4f4f2] bg-[#242527]'
              : 'border-transparent text-[#9fa2a6] hover:text-white'
          }`}
        >
          {t('表面分区与书签')}
        </button>
      </div>

      {tab === 'assets' ? (
        <div className="flex-1 overflow-y-auto p-3 space-y-4">
          {/* Quick Parametric & Asset Creators */}
          <div className="space-y-1.5">
            <h2 className="dock-title text-xs font-semibold text-[#d8dadd]">{t('新建图层')}</h2>
            <div className="grid grid-cols-2 gap-1.5">
              <button
                onClick={handleImportExternalImage}
                title={t('导入本地贴花或平铺底纹图片')}
                className="px-2.5 py-2 rounded bg-[#a4dfcf] hover:bg-[#b8eee0] text-[#171819] font-semibold flex items-center justify-center gap-1.5"
              >
                <ImagePlus className="w-3.5 h-3.5 shrink-0" /> {t('导入图片')}
              </button>
              <button
                onClick={() => state.startAddTextLayer(false)}
                title={t('添加通用战术编号、字母或横/竖排文字')}
                className="px-2.5 py-2 rounded bg-[#313337] hover:bg-[#3d4045] text-[#f4f4f2] flex items-center justify-center gap-1.5 border border-[#43464b]"
              >
                <Type className="w-3.5 h-3.5 shrink-0 text-[#a4dfcf]" /> {t('文字 / 编号')}
              </button>
              <button
                type="button"
                aria-expanded={shapesOpen}
                onClick={() => setShapesOpen((v) => !v)}
                title={t('展开通用矢量图形模板（色带、箭纹、星徽、同心圆、警示纹、边框等）')}
                className={`px-2 py-1.5 rounded flex items-center justify-center gap-1 border ${
                  shapesOpen
                    ? 'bg-[#2d423e] border-[#a4dfcf] text-[#d6f5ec] font-medium'
                    : 'bg-[#2c2e31] hover:bg-[#383b40] border-[#3d4045]'
                }`}
              >
                <Shapes className="w-3.5 h-3.5 shrink-0 text-amber-300" />
                <span>{t('几何图形')}</span>
                {shapesOpen ? <ChevronUp className="w-3 h-3 opacity-80" /> : <ChevronDown className="w-3 h-3 opacity-70" />}
              </button>
              <button
                onClick={() => state.startAddTextLayer(true)}
                title={t('添加带边框底板的编号牌、车牌或铭牌')}
                className="px-2 py-1.5 rounded bg-[#2c2e31] hover:bg-[#383b40] flex items-center justify-center gap-1 border border-[#3d4045]"
              >
                <Tag className="w-3.5 h-3.5 shrink-0 text-amber-200" /> {t('带框标牌')}
              </button>
              <button
                onClick={() => state.addFillRecolorLayer('solid')}
                title={t('为整车或当前选区填充纯色底漆，保留原车铆钉明暗')}
                className="px-2 py-1.5 rounded bg-[#2c2e31] hover:bg-[#383b40] flex items-center justify-center gap-1 border border-[#3d4045]"
              >
                <PaintBucket className="w-3.5 h-3.5 shrink-0 text-[#a4dfcf]" /> {t('底漆染色')}
              </button>
              <button
                onClick={() => state.addFillRecolorLayer('eyedropper')}
                title={t('吸取模型或 UV 上的特定底色，按容差精准换色')}
                className="px-2 py-1.5 rounded bg-[#2c2e31] hover:bg-[#383b40] flex items-center justify-center gap-1 border border-[#3d4045]"
              >
                <Pipette className="w-3.5 h-3.5 shrink-0 text-cyan-300" /> {t('吸管换色')}
              </button>
              <button
                onClick={() => state.addFillRecolorLayer('hsl')}
                title={t('新建色相 / 饱和度 / 明度无损调色层')}
                className="px-2 py-1.5 rounded bg-[#2c2e31] hover:bg-[#383b40] flex items-center justify-center gap-1 border border-[#3d4045]"
              >
                <SlidersHorizontal className="w-3.5 h-3.5 shrink-0 text-violet-300" /> {t('HSL 调色')}
              </button>
              <button
                onClick={() => state.addFolder()}
                title={t('新建作用域文件夹（可绑定当前选区统一裁剪组内图层）')}
                className="px-2 py-1.5 rounded bg-[#2c2e31] hover:bg-[#383b40] flex items-center justify-center gap-1 border border-[#3d4045]"
              >
                <FolderPlus className="w-3.5 h-3.5 shrink-0 text-amber-300" /> {t('新建图层组')}
              </button>
            </div>

            {/* Creative Power Tools: AI Art/Cutout Workshop & Universal Livery Templates */}
            <div className="grid grid-cols-2 gap-1.5 pt-1">
              <button
                type="button"
                onClick={() => setWorkshopState({ open: true, tab: 'generate', assetId: selectedAssetId })}
                title={t('AI 生成痛车立绘/贴纸，或离线智能抠图去白底、加贴纸描边与提配色')}
                className="smart-select-pill flex items-center justify-center gap-1 rounded px-2 py-1.5 text-[11px] font-medium"
              >
                <Sparkles className="w-3.5 h-3.5 shrink-0" /> {t('AI立绘/抠图')}
              </button>
              <button
                type="button"
                onClick={() => setTemplateWizard({ open: true, characterAssetId: selectedAssetId })}
                title={t('套用 5 套通用涂装模板，自由客制化主题色、主角人物与编号')}
                className="flex items-center justify-center gap-1 rounded border border-[#56897b]/60 bg-[#233834] px-2 py-1.5 text-[11px] font-medium text-[#c8f3e6] hover:bg-[#2c4742]"
              >
                <Wand2 className="w-3.5 h-3.5 shrink-0 text-[#a4dfcf]" /> {t('主题涂装模板')}
              </button>
            </div>

            {shapesOpen && (
              <div className="rounded-md border border-[#3c4946] bg-[#1a1e1f] p-1.5 space-y-1">
                <div className="px-1 text-[10px] text-[#9eb2ac]">{t('选择矢量图形模板，在模型上单击放置：')}</div>
                <div className="grid grid-cols-2 gap-1">
                  {SHAPE_TEMPLATES.map((tpl) => (
                    <button
                      key={tpl.id}
                      type="button"
                      onClick={() => state.startAddShapeLayer(tpl.id)}
                      title={t(tpl.hint)}
                      className="flex items-center gap-1.5 rounded border border-[#30383a] bg-[#222729] px-2 py-1.5 text-left text-[11px] text-[#e4eae8] hover:border-[#a4dfcf]/65 hover:bg-[#2a3836]"
                    >
                      {tpl.id === 'star' ? (
                        <Star className="w-3 h-3 shrink-0 text-amber-300" />
                      ) : tpl.id === 'roundel' ? (
                        <CircleDot className="w-3 h-3 shrink-0 text-rose-300" />
                      ) : tpl.id === 'circle' ? (
                        <Circle className="w-3 h-3 shrink-0 text-sky-300" />
                      ) : tpl.id === 'frame' ? (
                        <Square className="w-3 h-3 shrink-0 text-[#a4dfcf]" />
                      ) : (
                        <Shapes className="w-3 h-3 shrink-0 text-amber-300" />
                      )}
                      <span className="truncate">{t(tpl.label)}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Current Project Media Bin (PR Project Bin) */}
          <div className="asset-bin space-y-2 border-t border-[#34363a] pt-3">
            <div className="flex items-center justify-between gap-1">
              <h2 className="dock-title text-xs font-semibold text-[#d8dadd] truncate">
                {t('当前工程素材箱 ({0})', projectAssets.length)}
              </h2>
              <div className="flex items-center gap-1 shrink-0">
                <button
                  type="button"
                  id="batch-import"
                  onClick={() => handleBatchImportFiles(false)}
                  title={t('一次选择多张图片批量导入当前工程')}
                  className="rounded border border-[#3a4044] bg-[#262a2d] px-1.5 py-0.5 text-[10px] text-[#cfd7d5] hover:border-[#a4dfcf] hover:text-white"
                >
                  {t('批量导入')}
                </button>
                <button
                  type="button"
                  onClick={() => handleBatchImportFolder(false)}
                  title={t('选择整个文件夹，自动导入其中全部图片')}
                  className="rounded border border-[#3a4044] bg-[#262a2d] p-1 text-[#cfd7d5] hover:border-[#a4dfcf] hover:text-white"
                  aria-label={t('导入文件夹')}
                >
                  <FolderInput className="w-3 h-3" />
                </button>
              </div>
            </div>

            {projectAssets.length === 0 ? (
              <div className="p-3 rounded bg-[#1b1c1e] border border-dashed border-[#383b3f] text-[11px] text-[#8a8d92] text-center">
                {t('拖入图片，或从下方预设库选取素材。')}
              </div>
            ) : (
              <div className="space-y-1.5 max-h-48 overflow-y-auto pr-0.5">
                {projectAssets.map((asset) => (
                  <div
                    key={asset.id}
                    data-selected={asset.id === selectedAssetId}
                    className={`asset-card relative p-1.5 rounded border flex items-center gap-2 ${
                      asset.id === selectedAssetId ? 'border-[#a4dfcf] bg-[#2d423e]'
                        : asset.missing ? 'border-pink-500/70 bg-pink-950/20' : 'border-[#323438] bg-[#1b1c1e]'
                    }`}
                  >
                    <button
                      type="button"
                      aria-label={asset.name}
                      title={asset.source_path || asset.bundle_path || asset.name}
                      aria-pressed={selectedAssetId === asset.id}
                      onClick={() => state.toggleAssetSelection(asset.id)}
                      className="flex min-w-0 flex-1 items-center gap-2 text-left after:absolute after:inset-0 after:rounded focus-visible:outline-[#a4dfcf]"
                    >
                      <img
                        src={engineUrl(`/api/texture/asset/${asset.id}?sha=${asset.sha256 || '0'}`)}
                        alt={asset.name}
                        className="w-9 h-9 object-contain rounded bg-[#121314] shrink-0"
                      />
                      <span className="min-w-0 flex-1">
                        <span className="truncate font-medium text-[#e8e9eb] flex items-center gap-1">
                          {asset.missing && <AlertTriangle className="w-3 h-3 text-pink-400 shrink-0" />}
                          <span className="truncate">{asset.name}</span>
                        </span>
                        <span className="block text-[10px] text-[#8a8d92]">
                          {t('{0}×{1} · 引用 {2} 次', asset.width, asset.height, assetUsageCounts[asset.id] || 0)}
                        </span>
                      </span>
                    </button>
                    <div className="relative flex flex-col gap-1 shrink-0">
                      <div className="flex gap-1">
                        <button
                          onClick={() => armAssetPlacement(asset.id, asset.name, false, asset.width, true)}
                          aria-pressed={activeTool === 'place_pending' && pendingNode?.asset_id === asset.id && pendingNode.kind === 'decal'}
                          className="asset-mode min-h-6 px-1.5 rounded bg-[#303337] text-[#d8dadd] text-[11px] hover:bg-[#3c4144] aria-pressed:bg-amber-300 aria-pressed:text-[#201a10]"
                          title={t('作为贴花放置')}
                        >
                          {t('贴花')}
                        </button>
                        <button
                          onClick={() => armAssetPlacement(asset.id, asset.name, true, asset.width, true)}
                          aria-pressed={activeTool === 'place_pending' && pendingNode?.asset_id === asset.id && pendingNode.kind === 'tile'}
                          className="asset-mode min-h-6 px-1.5 rounded bg-[#303337] text-[#d8dadd] text-[11px] hover:bg-[#3c4144] aria-pressed:bg-amber-300 aria-pressed:text-[#201a10]"
                          title={t('作为重复平铺底纹放置')}
                        >
                          {t('底纹')}
                        </button>
                      </div>
                      <div className="flex gap-1">
                        <button
                          type="button"
                          onClick={() => setWorkshopState({ open: true, tab: 'refine', assetId: asset.id })}
                          className="flex-1 px-1 py-0.5 rounded bg-[#262a2e] text-[#b4c8c2] hover:bg-[#31413d] hover:text-white text-[10px] flex items-center justify-center"
                          title={t('抠图去底、加贴纸白边与提配色')}
                          aria-label={t('抠图精修「{0}」', asset.name)}
                        >
                          <Scissors className="w-2.5 h-2.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleSaveAssetToPersonal(asset.id, asset.name)}
                          className="flex-1 px-1 py-0.5 rounded bg-[#262a2e] text-amber-300/85 hover:bg-[#3a3625] hover:text-amber-200 text-[10px] flex items-center justify-center"
                          title={t('收藏到个人素材库（跨载具复用）')}
                          aria-label={t('收藏「{0}」到个人素材库', asset.name)}
                        >
                          <Star className="w-2.5 h-2.5" />
                        </button>
                        <button
                          onClick={() => handleRelinkOrReplace(asset.id)}
                          className={`flex-1 px-1 py-0.5 rounded text-[10px] flex items-center justify-center ${
                            asset.missing
                              ? 'bg-pink-600 text-white font-medium'
                              : 'bg-[#26282b] text-[#9fa2a6] hover:text-white'
                          }`}
                          title={asset.missing ? t('重新链接丢失的素材') : t('替换所有引用此素材的图层源图')}
                          aria-label={asset.missing ? t('重新链接') : t('替换源图')}
                        >
                          {asset.missing ? <Link2 className="w-2.5 h-2.5" /> : <RefreshCw className="w-2.5 h-2.5" />}
                        </button>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Personal Asset Library & Built-in Decorative Element Library */}
          <div className="space-y-2 border-t border-[#34363a] pt-3">
            <div className="grid grid-cols-2 gap-1 rounded bg-[#181b1c] p-0.5 border border-[#32373a]">
              <button
                type="button"
                id="personal-library"
                aria-pressed={libraryTab === 'personal'}
                onClick={() => setLibraryTab('personal')}
                className={`rounded py-1 text-[11px] font-medium transition ${
                  libraryTab === 'personal'
                    ? 'bg-[#2a403b] text-[#d0f5ea]'
                    : 'text-[#9aa3a0] hover:text-white'
                }`}
              >
                {t('个人素材库 ({0})', personalAssets.length)}
              </button>
              <button
                type="button"
                aria-pressed={libraryTab === 'builtin'}
                onClick={() => setLibraryTab('builtin')}
                className={`rounded py-1 text-[11px] font-medium transition ${
                  libraryTab === 'builtin'
                    ? 'bg-[#2a403b] text-[#d0f5ea]'
                    : 'text-[#9aa3a0] hover:text-white'
                }`}
              >
                {t('内置素材库')}
              </button>
            </div>

            {libraryTab === 'personal' ? (
              <div className="space-y-2">
                <div className="flex items-center gap-1 text-[11px]">
                  <span className="min-w-0 flex-1 truncate text-[#b1bbb7]" title={personalAssetsDir}>{personalAssetsDir}</span>
                  <button className="shrink-0 rounded px-1.5 py-1 text-[#a4dfcf] hover:bg-[#303633]"
                    onClick={async () => {
                      setLibraryError('');
                      try {
                        setRemoved((await api.listPersonalAssets(true)).items);
                      } catch (err) {
                        state.setStatus(diagnostic((err as Error).message));
                      }
                    }}>
                    {t('已移除')}
                  </button>
                </div>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => handleBatchImportFiles(true)}
                    className="flex-1 rounded border border-[#3c4646] bg-[#242a2b] px-1.5 py-1 text-[10px] text-[#dce7e4] hover:border-[#a4dfcf]"
                    title={t('批量选择多张图片存入个人常驻素材库')}
                  >
                    + {t('批量添加')}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleBatchImportFolder(true)}
                    className="flex-1 rounded border border-[#3c4646] bg-[#242a2b] px-1.5 py-1 text-[10px] text-[#dce7e4] hover:border-[#a4dfcf]"
                    title={t('将整个文件夹的图片收入个人素材库并保留子目录分类')}
                  >
                    {t('收入文件夹')}
                  </button>
                  <button
                    type="button"
                    onClick={handleChangePersonalDir}
                    className="rounded border border-[#3c4646] bg-[#242a2b] p-1 text-[#b5c2be] hover:border-[#a4dfcf] hover:text-white"
                    title={t('挂载/切换外部个人素材库目录：{0}', personalAssetsDir)}
                    aria-label={t('切换个人素材库目录')}
                  >
                    <FolderOpen className="w-3.5 h-3.5" />
                  </button>
                </div>

                <div className="flex gap-1.5">
                  <select
                    aria-label={t('个人素材分类')}
                    value={personalCategory}
                    onChange={(e) => setPersonalCategory(e.target.value)}
                    className="bg-[#1b1c1e] border border-[#383b3f] rounded px-2 py-1 text-[11px] w-28"
                  >
                    {personalCategories.map((c) => (
                      <option key={c} value={c}>
                        {t(c)}
                      </option>
                    ))}
                  </select>
                  <input
                    aria-label={t('筛选预设')}
                    value={assetQuery}
                    onChange={(e) => setAssetQuery(e.target.value)}
                    placeholder={t('筛选个人素材…')}
                    className="flex-1 min-w-0 bg-[#1b1c1e] border border-[#383b3f] rounded px-2 py-1 text-[11px]"
                  />
                </div>

                {filteredPersonal.length === 0 && personalAssets.length > 0 ? (
                  <button className="rounded p-2 text-[#a4dfcf]" onClick={() => { setAssetQuery(''); setPersonalCategory('全部'); }}>
                    {t('没有匹配的素材，清除筛选')}
                  </button>
                ) : filteredPersonal.length === 0 ? (
                  <div className="rounded border border-dashed border-[#383e40] bg-[#1a1d1f] p-3 text-center text-[11px] leading-relaxed text-[#8d9693] space-y-1">
                    <div>{t('个人素材库暂无图片（跨车型永久复用）。')}</div>
                    <div className="text-[10px] text-[#737e7b]">
                      {t('点击上方「+ 批量添加」「收入文件夹」，或点文件夹图标挂载你现有的痛车图库目录。')}
                    </div>
                  </div>
                ) : (
                  <div className="grid grid-cols-2 gap-2">
                    {filteredPersonal.map((item) => (
                      <div
                        key={item.id}
                        className="preset-card group relative bg-[#1b1c1e] hover:bg-[#283633] border border-[#323438] hover:border-[#a4dfcf]/60 rounded-lg p-2 flex flex-col items-center gap-1.5 transition text-left"
                      >
                        <button
                          type="button"
                          onClick={() => handleUseBuiltin(item.path, item.is_tile)}
                          className="w-full flex flex-col items-center gap-1.5 text-left"
                          title={t('点击在车模上放置「{0}」', item.name)}
                        >
                          <div className="w-full h-14 bg-[#131517] rounded flex items-center justify-center p-1 overflow-hidden">
                            <img
                              src={engineUrl(`/api/texture/personal?path=${encodeURIComponent(item.rel_path)}`)}
                              alt={item.name}
                              loading="lazy"
                              className="max-w-full max-h-full object-contain group-hover:scale-105 transition"
                            />
                          </div>
                          <div className="w-full truncate text-[11px] text-[#e4e6e8] font-medium">{item.name}</div>
                          <div className="w-full flex items-center justify-between text-[10px] text-[#8a8d92]">
                            <span className="truncate">{item.category}</span>
                            <span className="text-[#a4dfcf] shrink-0">{item.is_tile ? t('平铺底纹') : t('贴花')}</span>
                          </div>
                        </button>
                        <div className="flex w-full items-center justify-between gap-1 border-t border-[#35393a] pt-1 text-[11px]">
                          <button type="button" onClick={() => manageAsset(item, 'delete')}
                            aria-label={t('移除「{0}」', item.name)} title={t('从素材库移除，保留原文件')}
                            className="min-w-0 flex-1 rounded py-1 text-[#cedad6] hover:bg-[#34413d]">
                            {t('移除')}
                          </button>
                          <button type="button" onClick={() => manageAsset(item, 'reveal')}
                            aria-label={t('打开「{0}」所在位置', item.name)} title={t('打开文件位置：{0}', item.path)}
                            className="shrink-0 rounded p-1 text-[#a4dfcf] hover:bg-[#34413d]">
                            <FolderOpen className="size-3.5" />
                          </button>
                          <button type="button" onClick={() => { setLibraryError(''); setRecycle(item); }}
                            aria-label={t('将「{0}」移至回收站', item.name)} title={t('将原文件移至回收站…')}
                            className="shrink-0 rounded p-1 text-[#d9a8a8] hover:bg-[#492c2c]">
                            <Trash2 className="size-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <>
                <div className="flex gap-1.5">
                  <select
                    aria-label={t('素材类别')}
                    value={categoryFilter}
                    onChange={(e) => setCategoryFilter(e.target.value)}
                    className="bg-[#1b1c1e] border border-[#383b3f] rounded px-2 py-1 text-[11px] w-28"
                  >
                    {categories.map((c) => (
                      <option key={c} value={c}>
                        {t(c)}
                      </option>
                    ))}
                  </select>
                  <input
                    aria-label={t('筛选预设')}
                    value={assetQuery}
                    onChange={(e) => setAssetQuery(e.target.value)}
                    placeholder={t('筛选预设…')}
                    className="flex-1 min-w-0 bg-[#1b1c1e] border border-[#383b3f] rounded px-2 py-1 text-[11px]"
                  />
                </div>

                <div className="grid grid-cols-2 gap-2">
                  {filteredBuiltins.map((item) => (
                    <button
                      key={item.id}
                      onClick={() => handleUseBuiltin(item.path, item.is_tile)}
                      className="preset-card group bg-[#1b1c1e] hover:bg-[#283633] border border-[#323438] hover:border-[#a4dfcf]/60 rounded-lg p-2 flex flex-col items-center gap-1.5 transition text-left"
                      title={t('点击在车模上放置「{0}」', t(item.name))}
                    >
                      <div className="w-full h-14 bg-[#131517] rounded flex items-center justify-center p-1 overflow-hidden">
                        <img
                          src={engineUrl(`/api/texture/builtin?path=${encodeURIComponent(item.path)}`)}
                          alt={t(item.name)}
                          loading="lazy"
                          className="max-w-full max-h-full object-contain group-hover:scale-105 transition"
                        />
                      </div>
                      <div className="w-full truncate text-[11px] text-[#e4e6e8] font-medium">{t(item.name)}</div>
                      <div className="w-full flex items-center justify-between text-[10px] text-[#8a8d92]">
                        <span>{t(item.category)}</span>
                        <span className="text-[#a4dfcf]">{item.is_tile ? t('平铺底纹') : t('贴花')}</span>
                      </div>
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        </div>
      ) : (
        /* Tab 2: Surface Partitions, Camera Bookmarks, Guides & Snapshots */
        <div className="flex-1 overflow-y-auto p-3 space-y-4">
          {/* Active Scope Selector */}
          <div className="space-y-1.5">
            <h2 className="dock-title text-xs font-semibold text-[#d8dadd]">{t('编辑范围')}</h2>
            <select
              aria-label={t('编辑范围')}
              value={typeof activeScope === 'string' ? activeScope : '__custom__'}
              onChange={(e) => {
                if (e.target.value !== '__custom__') state.setActiveScope(e.target.value);
              }}
              className="w-full bg-[#1b1c1e] border border-[#3a3d40] rounded px-2 py-1.5 text-xs text-[#a4dfcf]"
            >
              <option value="">{t('整车总装（不隔离）')}</option>
              {Object.keys(project.groups).length > 0 && (
                <optgroup label={t('已保存命名组合分区（自动保护共享纹素）')}>
                  {Object.keys(project.groups).map((g) => (
                    <option key={g} value={`组合/${g}`}>
                      {t('组合/{0} ({1} 块)', g, project.groups[g].length)}
                    </option>
                  ))}
                </optgroup>
              )}
              {vehicleMeta && (
                <optgroup label={t('按材质贴图槽')}>
                  {vehicleMeta.parts.map((p) => (
                    <option key={p.name} value={`材质/${p.name}`}>
                      {t('材质/{0}', p.name)}
                    </option>
                  ))}
                </optgroup>
              )}
              {vehicleMeta && (
                <optgroup label={t('按解包网格部件')}>
                  {vehicleMeta.meshes.map((m) => (
                    <option key={m} value={`网格/${m}`}>
                      {t('网格/{0}', m)}
                    </option>
                  ))}
                </optgroup>
              )}
              {typeof activeScope !== 'string' && <option value="__custom__">{t('临时多块选区')}</option>}
              {typeof activeScope === 'string' &&
                (activeScope.startsWith('面板/') || activeScope.startsWith('UV岛/')) && (
                  <option value={activeScope}>{t(scopeLabel(activeScope))}</option>
                )}
            </select>
          </div>

          {/* 3D Topology Block Pickers */}
          <div className="space-y-2 border-t border-[#34363a] pt-3">
            <div className="flex items-center justify-between gap-1">
              <h2 className="dock-title text-xs font-semibold text-[#d8dadd]">{t('表面分区')}</h2>
              <button
                type="button"
                onClick={() => state.setActiveTool(activeTool === 'agent_pick' ? 'select_transform' : 'agent_pick')}
                aria-pressed={activeTool === 'agent_pick'}
                className="smart-select-pill inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium"
                title={t('点击模型自动推荐对称配对、同向整面、共边延展与 UV 岛等智能选区方案')}
              >
                <Sparkles className="w-3 h-3" /> {t('智能选件')}
              </button>
            </div>
            <div className="grid grid-cols-3 gap-1.5">
              <button
                aria-pressed={activeTool === 'pick_panel'}
                onClick={() => state.setActiveTool(activeTool === 'pick_panel' ? 'select_transform' : 'pick_panel')}
                title={t('按 3D 连续朝向装甲面拾取；开启右侧「多块组合」时可连续加选/取消')}
                className={`py-1.5 rounded border text-[11px] ${
                  activeTool === 'pick_panel'
                    ? 'bg-[#2d423e] border-[#a4dfcf] text-[#a4dfcf] font-medium'
                    : 'bg-[#2c2e31] border-[#3d4045]'
                }`}
              >
                {t('选连续面板')}
              </button>
              <button
                aria-pressed={activeTool === 'pick_island'}
                onClick={() => state.setActiveTool(activeTool === 'pick_island' ? 'select_transform' : 'pick_island')}
                title={t('按 2D UV 贴图连通岛拾取；开启右侧「多块组合」时可与连续面板混选')}
                className={`py-1.5 rounded border text-[11px] ${
                  activeTool === 'pick_island'
                    ? 'bg-[#2d423e] border-[#a4dfcf] text-[#a4dfcf] font-medium'
                    : 'bg-[#2c2e31] border-[#3d4045]'
                }`}
              >
                {t('选 UV 岛')}
              </button>
              <button
                aria-pressed={comboDraft !== null}
                title={t('开启多选草稿箱：可切换连续面板/UV 岛反复加选或再次点击取消')}
                onClick={() => {
                  if (comboDraft !== null) {
                    useWorkbenchStore.setState({
                      comboDraft: null,
                      draftPreviewIsolated: false,
                      hoveredDraftMember: null,
                      activeTool: 'select_transform',
                    });
                  } else {
                    const seed =
                      typeof activeScope === 'string' &&
                      (activeScope.startsWith('面板/') || activeScope.startsWith('UV岛/'))
                        ? [activeScope]
                        : Array.isArray(activeScope)
                        ? [...activeScope]
                        : [];
                    useWorkbenchStore.setState({
                      comboDraft: seed,
                      draftPreviewIsolated: false,
                      hoveredDraftMember: null,
                      activeTool: 'pick_panel',
                    });
                  }
                }}
                className={`py-1.5 rounded border text-[11px] ${
                  comboDraft !== null
                    ? 'bg-amber-400/20 border-amber-400 text-amber-300 font-medium'
                    : 'bg-[#2c2e31] border-[#3d4045]'
                }`}
              >
                {t('多块组合')}
              </button>
            </div>

            {/* Active Multi-Select Draft List & Isolated Preview Toggle */}
            {comboDraft !== null && (
              <div className="rounded-md border border-amber-400/45 bg-[#221f18] p-2 space-y-2">
                <div className="flex items-center justify-between gap-1">
                  <span className="text-[11px] font-semibold text-amber-200">
                    {t('已选草稿 ({0} 块)', comboDraft.length)}
                  </span>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      disabled={comboDraft.length === 0}
                      aria-pressed={draftPreviewIsolated}
                      onClick={() => state.setDraftPreviewIsolated(!draftPreviewIsolated)}
                      className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] border disabled:opacity-40 ${
                        draftPreviewIsolated
                          ? 'bg-[#a4dfcf] text-[#141819] border-[#a4dfcf] font-semibold'
                          : 'bg-[#2b2922] text-amber-200 border-amber-400/40 hover:bg-[#3a3629]'
                      }`}
                      title={t('隔离只显示当前已选中的块（真实贴图核对），再次点击返回选块')}
                    >
                      <Eye className="w-3 h-3" /> {draftPreviewIsolated ? t('返回选块') : t('隔离预览')}
                    </button>
                    {comboDraft.length > 0 && (
                      <button
                        type="button"
                        onClick={() => state.clearComboDraft()}
                        className="rounded px-1.5 py-0.5 text-[10px] text-[#c7b89c] hover:text-white hover:bg-[#363125]"
                        disabled={state.pendingScopePicks > 0}
                        title={t('清空当前多选草稿')}
                      >
                        {t('清空')}
                      </button>
                    )}
                  </div>
                </div>

                {comboDraft.length === 0 ? (
                  <p className="text-[10px] leading-relaxed text-[#b7aa92]">
                    {t('点击 3D 车模或右侧 UV 展开即可加选，再次点击已选高亮块可取消；可随时切换「选连续面板」与「选 UV 岛」混选。')}
                  </p>
                ) : (
                  <div className="max-h-36 overflow-y-auto space-y-1 pr-0.5">
                    {comboDraft.map((member) => {
                      const isIsland = member.startsWith('UV岛/');
                      const isRowHovered = hoveredDraftMember === member;
                      const shortText = t(scopeLabel(member)).replace(/^(面板|UV岛|Panel|UV island)\s*·\s*/i, '');
                      return (
                        <div
                          key={member}
                          onMouseEnter={() => state.setHoveredDraftMember(member)}
                          onMouseLeave={() => state.setHoveredDraftMember(null)}
                          className={`flex items-center gap-1.5 rounded px-1.5 py-1 border text-[10px] transition ${
                            isRowHovered
                              ? 'border-amber-300 bg-amber-400/20 text-[#fff6dc]'
                              : 'border-[#3a3427] bg-[#1a1813] text-[#dfd7c8]'
                          }`}
                        >
                          <span
                            className={`shrink-0 rounded px-1 py-0.5 text-[9px] font-semibold ${
                              isIsland
                                ? 'bg-indigo-500/30 text-indigo-200 border border-indigo-400/40'
                                : 'bg-amber-400/20 text-amber-200 border border-amber-400/35'
                            }`}
                          >
                            {isIsland ? t('UV岛') : t('面板')}
                          </span>
                          <span className="min-w-0 flex-1 truncate" title={t(scopeLabel(member))}>
                            {shortText}
                          </span>
                          <button
                            type="button"
                            onClick={() => state.removeComboMember(member)}
                            aria-label={t('移除「{0}」', shortText)}
                            title={t('从草稿中移除该块')}
                            className="shrink-0 rounded p-0.5 text-[#a99b83] hover:bg-[#3a3122] hover:text-white"
                          >
                            <X className="w-3 h-3" />
                          </button>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {/* Save Named Group Box */}
            <div className="flex gap-1.5 pt-1">
              <input
                aria-label={t('分区名称')}
                value={newGroupName}
                onChange={(e) => setNewGroupName(e.target.value)}
                placeholder={t('输入分区名（如：右炮塔主板）')}
                className="flex-1 min-w-0 bg-[#1b1c1e] border border-[#3a3d40] rounded px-2 py-1 text-[11px]"
              />
              <button
                onClick={() => {
                  state.saveComboGroup(newGroupName);
                  setNewGroupName('');
                }}
                disabled={state.pendingScopePicks > 0}
                className="px-2.5 py-1 rounded bg-[#a4dfcf] text-[#171819] font-semibold text-[11px] shrink-0 disabled:opacity-50"
              >
                {t('保存分区')}
              </button>
            </div>

            {state.pendingScopePicks > 0 && (
              <p role="status" className="text-xs text-amber-200">{t('正在确认选中的分块，完成后可保存。')}</p>
            )}

            {/* Saved Groups List & Bind Folder Quick Action */}
            {Object.entries(project.groups).length > 0 && (
              <div className="space-y-1 pt-1">
                {Object.entries(project.groups).map(([gName, members]) => (
                  <div
                    key={gName}
                    className="px-2 py-1.5 rounded bg-[#1b1c1e] border border-[#313337] flex items-center justify-between gap-1"
                  >
                    <button
                      aria-pressed={activeScope === `组合/${gName}`}
                      onClick={() => state.setActiveScope(`组合/${gName}`)}
                      className="text-left truncate flex-1 hover:text-[#a4dfcf]"
                    >
                      <span className="font-medium">{gName}</span>
                      <span className="text-[10px] text-[#8a8d92] ml-1.5">{t('({0} 块)', members.length)}</span>
                    </button>
                    <button
                      onClick={() => {
                        state.setActiveScope(`组合/${gName}`);
                        state.addFolder(t('{0} 图层组', gName));
                      }}
                      className="p-1 text-[#a4dfcf] hover:bg-[#2d423e] rounded"
                      aria-label={t('为「{0}」创建图层组', gName)}
                      title={t('为此分区创建图层组')}
                    >
                      <FolderPlus className="w-3.5 h-3.5" />
                    </button>
                    <button
                      onClick={() =>
                        state.commitMutation(msg('删除分区「{0}」', gName), (d) => {
                          delete d.groups[gName];
                        })
                      }
                      aria-label={t('删除分区「{0}」', gName)}
                      title={t('删除分区')}
                      className="dock-danger p-1 text-[#be8f90] hover:text-red-300 rounded"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </div>
                ))}
              </div>
            )}

            {/* Inspected Face Diagnostics */}
            {inspectedFaceInfo && Boolean(inspectedFaceInfo.paintable) && (
              <div className="p-2 rounded bg-[#192220] border border-[#35524b] text-[11px] space-y-1">
                <div className="font-medium text-[#a4dfcf] truncate">
                  {String(inspectedFaceInfo.part)} · {String(inspectedFaceInfo.mesh)}
                </div>
                <div className="text-[#c5cecb]">
                  {t('共边邻板：{0} 个 · 对称块：{1}', String(inspectedFaceInfo.adjacent_count), inspectedFaceInfo.mirror_panel ? t('已匹配唯一对侧块') : t('无'))}
                </div>
              </div>
            )}
          </div>

          {/* Custom Camera Bookmarks */}
          <div className="space-y-2 border-t border-[#34363a] pt-3">
            <h2 className="dock-title text-xs font-semibold text-[#d8dadd] flex items-center gap-1.5">
              <Bookmark className="w-3.5 h-3.5 text-[#a4dfcf]" /> {t('相机书签')}
            </h2>
            <div className="flex gap-1.5">
              <input
                aria-label={t('书签名称')}
                value={newBookmarkName}
                onChange={(e) => setNewBookmarkName(e.target.value)}
                placeholder={t('如：右炮塔五官避障特写')}
                className="flex-1 min-w-0 bg-[#1b1c1e] border border-[#3a3d40] rounded px-2 py-1 text-[11px]"
              />
              <button
                onClick={() => {
                  state.addBookmark(newBookmarkName);
                  setNewBookmarkName('');
                }}
                className="px-2 py-1 rounded bg-[#313337] hover:bg-[#3f4247] flex items-center gap-1 shrink-0"
              >
                <BookmarkPlus className="w-3.5 h-3.5 text-[#a4dfcf]" /> {t('存机位')}
              </button>
            </div>
            <div className="space-y-1">
              {project.bookmarks.map((bm) => (
                <div
                  key={bm.id}
                  className="px-2 py-1 rounded bg-[#1b1c1e] border border-[#303236] flex items-center justify-between"
                >
                  <button
                    onClick={() => state.applyBookmark(bm)}
                    className="text-left truncate flex-1 hover:text-[#a4dfcf] flex items-center gap-1.5"
                  >
                    <Camera className="w-3 h-3 text-[#a4dfcf]" /> {bm.name}
                  </button>
                  <button
                    onClick={() => state.deleteBookmark(bm.id)}
                    aria-label={t('删除书签「{0}」', bm.name)}
                    title={t('删除书签')}
                    className="dock-danger p-1 text-[#be8f90] hover:text-red-300"
                  >
                    <Trash2 className="w-3 h-3" />
                  </button>
                </div>
              ))}
            </div>
          </div>

          {/* Alignment Guides & Comparison Snapshots */}
          <div className="space-y-2 border-t border-[#34363a] pt-3">
            <h2 className="dock-title text-xs font-semibold text-[#d8dadd]">{t('参考线与对比快照')}</h2>
            <div className="grid grid-cols-3 gap-1.5">
              <button
                onClick={() => state.addGuide('h')}
                className="py-1 rounded bg-[#2c2e31] hover:bg-[#383b40] border border-[#3d4045] text-[11px]"
              >
                {t('+ 水平线')}
              </button>
              <button
                onClick={() => state.addGuide('v')}
                className="py-1 rounded bg-[#2c2e31] hover:bg-[#383b40] border border-[#3d4045] text-[11px]"
              >
                {t('+ 垂直线')}
              </button>
              <button
                onClick={() => state.clearGuides()}
                className="py-1 rounded bg-[#2c2e31] hover:bg-[#383b40] border border-[#3d4045] text-[11px] text-[#9fa2a6]"
              >
                {t('清参考线')}
              </button>
            </div>

            <button
              onClick={() => {
                state.captureSnapshot();
                state.setStageMode('wipe_compare');
              }}
              className="w-full py-1.5 rounded bg-[#2d423e] hover:bg-[#38524d] border border-[#a4dfcf]/50 text-[#a4dfcf] font-medium flex items-center justify-center gap-1.5"
            >
              <Layers className="w-3.5 h-3.5" /> {t('保存快照并对比')}
            </button>

            {project.snapshots.map((sn) => (
              <div
                key={sn.id}
                className="px-2 py-1 rounded bg-[#1b1c1e] border border-[#303236] flex items-center justify-between text-[11px]"
              >
                <button
                  onClick={() => {
                    state.setCompareSnapshotId(sn.id);
                    state.setStageMode('wipe_compare');
                  }}
                  className="truncate text-left flex-1 hover:text-[#a4dfcf]"
                >
                  {sn.name}
                </button>
                <button
                  onClick={() => state.deleteSnapshot(sn.id)}
                  aria-label={t('删除快照「{0}」', sn.name)}
                  title={t('删除快照')}
                  className="dock-danger p-1 text-[#be8f90] hover:text-red-300"
                >
                  <Trash2 className="w-3 h-3" />
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {batch && (
        <CommandDialog title={batch.running ? t('正在导入图片') : t('导入结果')} width="w-[470px]" returnTo="batch-import"
          onClose={() => { if (batch.running) stopBatch.current = true; else setBatch(null); }}>
          <div role="status">
            {batch.running && batch.total === 0 ? t('正在检查图片…') : t('已处理 {0}/{1} 个文件，{2} 项异常。', batch.done, batch.total, batch.failures.length)}
          </div>
          <progress className="w-full accent-[#a4dfcf]" max={batch.total || 1}
            aria-label={t('导入进度')} value={batch.total ? batch.done : undefined} />
          {batch.failures.length > 0 && (
            <div className="max-h-48 space-y-2 overflow-y-auto break-all">
              {batch.failures.map(({ path, reason }, i) => (
                <div key={i}>{path}<div className="text-amber-200">{t(diagnostic(reason))}</div></div>
              ))}
            </div>
          )}
          <button className={secondaryButton} onClick={() => { if (batch.running) stopBatch.current = true; else setBatch(null); }}>
            {batch.running ? t('处理完本批后停止') : t('关闭')}
          </button>
        </CommandDialog>
      )}

      {removed && (
        <CommandDialog title={t('已移除')} width="w-[480px]" returnTo="personal-library" onClose={() => setRemoved(null)}>
          <p>{t('移除只会隐藏素材，原文件仍在原目录。')}</p>
          {!removed.length && <p>{t('这里没有可以恢复的图片。')}</p>}
          {removed.map(item => (
            <div key={item.id} className="flex items-center justify-between gap-3">
              <span className="break-all">{item.rel_path}</span>
              <button className={secondaryButton + ' shrink-0'} aria-label={t('恢复「{0}」', item.name)}
                onClick={() => manageAsset(item, 'restore')}>{t('恢复')}</button>
            </div>
          ))}
          {libraryError && <p role="alert" className="text-amber-200">{t(diagnostic(libraryError))}</p>}
        </CommandDialog>
      )}

      {recycle && (
        <CommandDialog title={t('将原文件移至回收站？')} width="w-[480px]" returnTo="personal-library"
          onClose={() => { if (!recycling) setRecycle(null); }}>
          <p className="break-all rounded bg-[#171c1a] p-3">{recycle.path}</p>
          <p>{t('原目录将不再包含此文件。其他引用它的工程可能失去图片。只想隐藏时，请取消并选择「移除」。')}</p>
          {libraryError && <p role="alert" className="text-amber-200">{t(diagnostic(libraryError))}</p>}
          <div className="flex justify-end gap-2">
            <button className={secondaryButton} disabled={recycling} onClick={() => setRecycle(null)}>{t('取消')}</button>
            <button className={secondaryButton + ' text-red-200'} disabled={recycling} onClick={() => manageAsset(recycle, 'recycle')}>
              {recycling ? t('正在回收…') : t('确认移至回收站')}
            </button>
          </div>
        </CommandDialog>
      )}

      {workshopState.open && (
        <AssetWorkshopDialog
          initialTab={workshopState.tab}
          initialAssetId={workshopState.assetId}
          onClose={() => setWorkshopState((prev) => ({ ...prev, open: false }))}
          onPlaceAsset={(aid, name, w) => armAssetPlacement(aid, name, false, w)}
          onOpenTemplateWithAsset={(aid) => setTemplateWizard({ open: true, characterAssetId: aid })}
        />
      )}

      {templateWizard.open && (
        <TemplateWizardDialog
          initialCharacterAssetId={templateWizard.characterAssetId}
          onClose={() => setTemplateWizard((prev) => ({ ...prev, open: false }))}
          onOpenWorkshop={() => setWorkshopState({ open: true, tab: 'generate', assetId: null })}
        />
      )}
    </aside>
  );
};

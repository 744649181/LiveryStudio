import React, { useEffect, useState } from 'react';
import {
  Car,
  ChevronRight,
  ChevronDown,
  Download,
  FolderOpen,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Redo2,
  Rocket,
  Save,
  Search,
  Settings,
  Sparkles,
  Undo2,
} from 'lucide-react';
import { CommandDialog, field, secondaryButton, primaryButton } from './CommandDialog';
import { AgentDialog } from './AgentDialog';
import { api } from '../api/client';
import { diagnostic, msg, translations, type UiText } from '../i18n';
import { cloneProject, drainWorkbenchSync, flushWorkbenchSync, useWorkbenchStore } from '../store/useWorkbenchStore';
import { textureFormats, type BakeResolution, type TextureFormat } from '../types';

type Session = Awaited<ReturnType<typeof api.newProject>> & { bundle_dir?: string | null };
type SessionChange = {
  label: UiText;
  load: () => Promise<Session | null>;
  success: (result: Session) => UiText;
};

const iconButton = 'relative inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-[#b8bfbe] hover:bg-[#343b3a] hover:text-white active:bg-[#293632] focus-visible:outline-2 focus-visible:outline-[#a4dfcf] disabled:opacity-35 disabled:pointer-events-none';
const iconHint = "after:pointer-events-none after:absolute after:top-full after:z-50 after:mt-1 after:rounded after:bg-[#303635] after:px-2 after:py-1 after:text-[11px] after:font-normal after:text-[#edf4f1] after:whitespace-nowrap after:shadow-md after:content-[attr(aria-label)] after:hidden hover:after:block focus-visible:after:block";
const menuTrigger = 'inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium text-[#d9dedc] hover:bg-[#323937] active:bg-[#28342f] aria-expanded:bg-[#2d423e] aria-expanded:text-[#b9efdf] focus-visible:outline-2 focus-visible:outline-[#a4dfcf]';
const menuPanel = 'absolute left-0 top-full z-50 mt-1 rounded-lg border border-[#434a47] bg-[#252a28] p-1 text-xs text-[#e2e7e4] shadow-xl shadow-black/40';
const menuItem = 'flex w-full min-h-8 items-center gap-2 rounded px-2.5 py-1.5 text-left hover:bg-[#34433d] focus-visible:bg-[#34433d] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[#a4dfcf] active:bg-[#2c3833]';
export const TopBar: React.FC = () => {
  const state = useWorkbenchStore();
  const t = translations[state.language];
  const {
    project,
    vehicleMeta,
    dirty,
    busy,
    bundleDir,
    gamePath,
    personalAssetsDir,
    historyIndex,
    history,
    leftCollapsed,
    rightCollapsed,
    preparedVehicles,
  } = state;

  const [fileMenuOpen, setFileMenuOpen] = useState(false);
  const [vehMenuOpen, setVehMenuOpen] = useState(false);
  const [exportModalOpen, setExportModalOpen] = useState(false);
  const [confirmInstall, setConfirmInstall] = useState(false);
  const [settingsModalOpen, setSettingsModalOpen] = useState(false);
  const [modelSettingsOpen, setModelSettingsOpen] = useState(false);
  const [gamePickerOpen, setGamePickerOpen] = useState(false);
  const [pendingChange, setPendingChange] = useState<SessionChange | null>(null);
  const [settingsError, setSettingsError] = useState('');
  const [scanError, setScanError] = useState('');

  useEffect(() => {
    if (!fileMenuOpen && !vehMenuOpen) return;
    const trigger = document.getElementById(fileMenuOpen ? 'file-command' : 'vehicle-command');
    const dismiss = () => { setFileMenuOpen(false); setVehMenuOpen(false); };
    const dismissOutside = (event: Event) => {
      if (event.target instanceof Node && !trigger?.parentElement?.contains(event.target)) dismiss();
    };
    const closeOverlay = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.isComposing) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      dismiss();
      trigger?.focus();
    };
    window.addEventListener('keydown', closeOverlay, true);
    document.addEventListener('pointerdown', dismissOutside);
    document.addEventListener('focusin', dismissOutside);
    return () => {
      window.removeEventListener('keydown', closeOverlay, true);
      document.removeEventListener('pointerdown', dismissOutside);
      document.removeEventListener('focusin', dismissOutside);
    };
  }, [fileMenuOpen, vehMenuOpen]);

  // Game Picker state
  const [catalog, setCatalog] = useState<Awaited<ReturnType<typeof api.scanGameCatalog>>['vehicles']>([]);
  const [catalogQuery, setCatalogQuery] = useState('');
  const [scanningCatalog, setScanningCatalog] = useState(false);

  // Settings modal state
  const [tempGamePath, setTempGamePath] = useState(gamePath);
  const [tempPersonalDir, setTempPersonalDir] = useState(personalAssetsDir);
  const [tempInstallName, setTempInstallName] = useState(project?.install_name || '');
  const [includeShowcase, setIncludeShowcase] = useState(true);

  const [includeProofs, setIncludeProofs] = useState(true);

  const saveCurrent = async (saveAs: boolean) => {
    const current = useWorkbenchStore.getState();
    if (!current.project) return false;
    let targetPath = saveAs ? null : current.bundleDir;
    if (!targetPath) {
      const dlg = await api.nativeDialog('save', {
        title: t('保存自包含涂装工程目录 (.livery)'),
        initial_file: `${current.project.name}.livery`,
        default_ext: '.livery',
        filetypes: [[t('自包含涂装工程目录'), '*.livery']],
      });
      if (!dlg.path) {
        state.setStatus('已取消保存，当前工程保持不变。');
        return false;
      }
      targetPath = dlg.path;
    }
    const res = await api.saveProject(current.project, targetPath);
    const history = current.history.slice();
    const index = current.historyIndex;
    history[index] = { ...history[index], project: cloneProject(res.project) };
    useWorkbenchStore.setState({
      project: res.project,
      bundleDir: res.bundle_dir,
      revision: res.revision,
      history,
      savedHistoryId: history[index].id,
      dirty: false,
      statusMessage: msg('工程及全部引用素材已归档保存至 {0}', res.bundle_dir),
    });
    return true;
  };

  // Save, switch and save-then-switch share a single lock and a single exit path.
  const runFileAction = async (change: SessionChange | null, saveFirst: boolean, saveAs = false) => {
    if (useWorkbenchStore.getState().fileBusy) return;
    setFileMenuOpen(false);
    setPendingChange(null);
    const action = msg(change?.label ?? '');
    const loading = msg('正在{0}…', action);
    let saving = saveFirst;
    useWorkbenchStore.setState({ fileBusy: true, busy: true, statusMessage: saving ? '正在保存工程…' : loading });
    try {
      await drainWorkbenchSync();
      if (saving && !await saveCurrent(saveAs)) return;
      if (!change) return;
      saving = false;
      state.setStatus(loading);
      const res = await change.load();
      if (res) {
        state.replaceLoadedSession(res.project, res.vehicle_meta, res.bundle_dir ?? null, change.success(res), res.revision);
      } else {
        state.setStatus('已取消切换，保留当前工程。');
      }
    } catch (err) {
      const error = diagnostic((err as Error).message);
      state.setStatus(saving ? msg('保存失败：{0}', error) : msg('{0}失败：{1}', action, error));
    } finally {
      useWorkbenchStore.setState({ fileBusy: false, busy: false });
      if (useWorkbenchStore.getState().dirty) void flushWorkbenchSync().catch(() => {});
    }
  };

  const requestChange = (change: SessionChange) => {
    setFileMenuOpen(false);
    setVehMenuOpen(false);
    setGamePickerOpen(false);
    if (useWorkbenchStore.getState().dirty) setPendingChange(change);
    else void runFileAction(change, false);
  };

  const vehicleName = ({ vehicle_meta: meta }: Session) =>
    state.language === 'en' && meta.name_en ? meta.name_en : meta.name;

  const handleNewProject = (veh = 'plz05') => requestChange({
    label: '新建空白工程',
    load: () => api.newProject(veh, t('新建涂装方案')),
    success: res => msg('已新建 {0} 空白工程。', vehicleName(res)),
  });

  const handleOpenExample = () => requestChange({
    label: '打开内置示例「明昼试验机」',
    load: () => api.loadProject('builtin:daylight'),
    success: res => msg('已载入内置示例「{0}」（自动无损升级至 v3 图层树）。', res.project.name),
  });

  const handleOpenProjectFile = () => requestChange({
    label: '打开已有工程',
    load: async () => {
      const dlg = await api.nativeDialog('open', {
        title: t('打开涂装工程 (project.json / .livery.zip / 旧版 .json)'),
        filetypes: [
          [t('涂装方案与工程包'), '*.json *.zip'],
          [t('所有文件'), '*.*'],
        ],
      });
      if (!dlg.path) return null;
      state.setStatus(msg('正在打开工程「{0}」…', dlg.path));
      return api.loadProject(dlg.path);
    },
    success: res => res.bundle_dir
      ? msg('已打开「{0}」，工程目录为 {1}', res.project.name, res.bundle_dir)
      : msg('已打开工程「{0}」', res.project.name),
  });

  const handleExportPortableZip = async () => {
    setFileMenuOpen(false);
    if (!project) return;
    const dlg = await api.nativeDialog('save', {
      title: t('打包便携自包含工程 (.livery.zip)'),
      initial_file: `${project.name}.livery.zip`,
      default_ext: '.zip',
      filetypes: [[t('便携涂装工程包'), '*.zip']],
    });
    if (!dlg.path) return;
    state.setBusy(true);
    state.setStatus(msg('正在打包便携工程至 {0}…', dlg.path));
    try {
      const res = await api.exportBundleZip(project, dlg.path);
      state.setStatus(msg('已导出便携工程包：{0}', res.zip_path));
    } catch (err) {
      state.setStatus(msg('打包失败：{0}', diagnostic((err as Error).message)));
    } finally {
      state.setBusy(false);
    }
  };

  const handleImportCommunity = () => requestChange({
    label: '导入社区涂装底图',
    load: async () => {
      const dlg = await api.nativeDialog('open', {
        title: t('选择当前载具对应的社区涂装 ZIP 或 BLK'),
        filetypes: [[t('社区涂装包或清单'), '*.zip *.blk']],
      });
      if (!dlg.path) return null;
      state.setStatus('正在解析社区涂装清单并转换 DDS/TGA 底图…');
      return api.importCommunitySkin(dlg.path);
    },
    success: res => msg('已载入社区涂装底图「{0}」，可直接添加吸管换色层或贴花！', res.vehicle_meta.community_base),
  });

  const handleHotReloadInstall = async () => {
    if (!project) return;
    if (!gamePath) {
      setTempGamePath('');
      setTempPersonalDir(personalAssetsDir);
      setSettingsError(t('请先配置本机《战争雷霆》安装根目录，再执行一键热更新。'));
      setTempInstallName(project.install_name);
      setSettingsModalOpen(true);
      state.setStatus('请先配置本机《战争雷霆》安装根目录，再执行一键热更新。');
      return;
    }
    state.setBusy(true);
    state.setStatus(msg('正在通过 GPU ({0}) 烘焙并原子覆盖游戏 UserSkins…', textureFormats[project.texture_format] + ' · ' + project.bake_resolution.toUpperCase()));
    try {
      const res = await api.installHotReload(project, project.install_name, gamePath);
      state.setStatus(
        msg('{0} → UserSkins/{1}（机库内点一次「刷新」即可查看！）', res.overwritten ? msg('热更新覆盖成功') : msg('首次安装完成'), res.folder_name)
      );
    } catch (err) {
      state.setStatus(msg('热更新安装失败：{0}', diagnostic((err as Error).message)));
    } finally {
      state.setBusy(false);
    }
  };

  const openGameVehiclePicker = async () => {
    setVehMenuOpen(false);
    setScanError('');
    setTempGamePath(gamePath);
    setGamePickerOpen(true);
    if (catalog.length === 0 && gamePath) {
      scanVehicles(gamePath);
    }
  };

  const scanVehicles = async (dir: string) => {
    setScanningCatalog(true);
    setScanError('');
    setCatalog([]);
    try {
      const res = await api.scanGameCatalog(dir);
      setCatalog(res.vehicles);
      setTempGamePath(res.game_dir);
      useWorkbenchStore.setState({ gamePath: res.game_dir });
    } catch (err) {
      const failure = msg('扫描游戏载具失败：{0}', diagnostic((err as Error).message));
      setScanError(t(failure));
      state.setStatus(failure);
    } finally {
      setScanningCatalog(false);
    }
  };

  const prepareVehicle = (row: { id: string; name: string }) => requestChange({
    label: msg('载入 {0} ({1})', row.name, row.id),
    load: () => api.prepareGameVehicle(row.id, tempGamePath),
    success: res => msg('已准备并载入 {0}', vehicleName(res)),
  });

  const filteredCatalog = catalog
    .filter((row) => {
      if (!catalogQuery.trim()) return true;
      const q = catalogQuery.toLowerCase();
      return (
        row.name.toLowerCase().includes(q) ||
        row.name_en?.toLowerCase().includes(q) ||
        row.id.toLowerCase().includes(q) ||
        t(row.type).toLowerCase().includes(q)
      );
    })
    .slice(0, 120)
    .map(row => state.language === 'en' && row.name_en ? { ...row, name: row.name_en } : row);

  const textureOptions = project && (
    <div className="space-y-1.5">
      <label className="flex items-center gap-3">
        <span className="font-medium">{t('贴图格式')}</span>
        <select
          aria-label={t('贴图格式')}
          className={field + ' flex-1'}
          value={project.texture_format}
          onChange={e => {
            const format = e.target.value as TextureFormat;
            state.commitMutation(msg('切换贴图格式至 {0}', textureFormats[format]), draft => {
              draft.texture_format = format;
            });
          }}
        >
          {Object.entries(textureFormats).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
      <p className="text-[#b0b9b3] leading-relaxed">
        {t(project.texture_format === 'dds_dxt5'
          ? '颜色贴图有损压缩，透明度可能略有变化。法线和辅助贴图保持无损。'
          : project.texture_format === 'dds'
          ? '无损保存颜色和 Alpha 通道，文件较大。'
          : '默认使用 TGA。所选格式用于校样、导出与热更新。')}
      </p>
    </div>
  );

  return (
    <>
      <header inert={state.fileBusy} aria-label={t('工作台命令')} className="workbench-topbar h-11 bg-[#1b201e] border-b border-[#373f3b] px-3 flex items-center justify-between gap-2 shrink-0 z-30">
        {/* Left: Brand + Project Name + Menus */}
        <div className="flex items-center gap-2 min-w-0">
          <button
            onClick={state.toggleLeftDock}
            className={`${iconButton} ${iconHint} after:left-0`}
            aria-expanded={!leftCollapsed}
            aria-label={leftCollapsed ? t('展开左侧素材与分区栏') : t('收起左侧素材与分区栏')}
          >
            {leftCollapsed ? <PanelLeftOpen className="w-4 h-4" /> : <PanelLeftClose className="w-4 h-4" />}
          </button>

          {/* Software Chibi Badge Icon */}
          <div className="flex items-center gap-2 pr-2 border-r border-[#323437]">
            <img
              src="/favicon.png"
              alt=""
              aria-hidden="true"
              className="size-6 shrink-0 object-contain drop-shadow"
            />
            <span className="font-bold text-sm tracking-wide text-[#f4f4f2] hidden xl:inline whitespace-nowrap">
              {t('智能涂装工作台')}
            </span>
          </div>

          {/* File Dropdown */}
          <div className="relative shrink-0">
            <button
              id="file-command" aria-expanded={fileMenuOpen} aria-controls={fileMenuOpen ? 'file-commands' : undefined}
              disabled={busy || !state.ready}
              onClick={() => {
                setFileMenuOpen((v) => !v);
                setVehMenuOpen(false);
              }}
              className={menuTrigger}
            >
              {t('文件')} <ChevronDown className="w-3 h-3 text-[#9fa2a6]" />
            </button>
            {fileMenuOpen && (
              <div
                id="file-commands" role="group" aria-label={t('文件命令')}
                className={`${menuPanel} w-60 max-h-[calc(100vh-4rem)] overflow-y-auto`}
              >
                <button onClick={() => handleNewProject('plz05')} className={menuItem}>
                  {t('新建 PLZ-05 空白工程')}
                </button>
                <button onClick={handleOpenExample} className={menuItem}>
                  {t('打开「明昼试验机」21 层示例')}
                </button>
                <button onClick={handleOpenProjectFile} className={menuItem}>
                  <FolderOpen className="w-3.5 h-3.5" /> {t('打开已有工程…')}
                </button>
                <div className="my-1 border-t border-[#36383b]" />
                {dirty && <p className="px-3 py-1.5 text-[11px] text-amber-200">{t('尚未写入磁盘。关闭前请保存，意外退出后无法自动恢复。')}</p>}
                <button onClick={() => runFileAction(null, true)} className={menuItem}>
                  <Save className="w-3.5 h-3.5" /> {t('保存自包含工程')}
                </button>
                <button onClick={() => runFileAction(null, true, true)} className={menuItem}>
                  {t('另存工程为…')}
                </button>
                <button onClick={handleExportPortableZip} className={menuItem}>
                  {t('导出便携工程 (.livery.zip)…')}
                </button>
                <div className="my-1 border-t border-[#36383b]" />
                <button onClick={handleImportCommunity} className={menuItem}>
                  {t('导入社区涂装 (.zip / .blk)…')}
                </button>
                <div className="mt-1 break-all border-t border-[#434a47] px-2.5 py-2 text-[11px] text-[#b7c8bd]">
                  {bundleDir ? t('工程目录：{0}', bundleDir) : t('尚未指定工程保存目录')}
                </div>
              </div>
            )}
          </div>

          {/* Vehicle Dropdown */}
          <div className="relative">
            <button
              id="vehicle-command" aria-expanded={vehMenuOpen} aria-controls={vehMenuOpen ? 'vehicle-commands' : undefined}
              disabled={busy || !state.ready}
              onClick={() => {
                setVehMenuOpen((v) => !v);
                setFileMenuOpen(false);
              }}
              className={menuTrigger}
            >
              <Car className="w-3.5 h-3.5 text-[#a4dfcf]" />
              <span className="truncate max-w-[10vw]">{(state.language === 'en' && vehicleMeta?.name_en ? vehicleMeta.name_en : vehicleMeta?.name) || t('选择载具')}</span>
              <ChevronDown className="w-3 h-3 text-[#9fa2a6]" />
            </button>
            {vehMenuOpen && (
              <div
                id="vehicle-commands" role="group" aria-label={t('载具命令')}
                className={`${menuPanel} w-60 max-h-80 overflow-y-auto`}
              >
                <button
                  onClick={openGameVehiclePicker}
                  className={menuItem}
                >
                  {t('从本机《战争雷霆》扫描选车…')}
                </button>
                <button
                  onClick={handleImportCommunity}
                  className={menuItem}
                >
                  {t('导入当前车型社区涂装底图…')}
                </button>
                {preparedVehicles.length > 0 && (
                  <>
                    <div className="my-1 border-t border-[#36383b]" />
                    <div className="px-3 py-1 text-[10px] text-[#8e9196]">{t('已缓存本地载具')}</div>
                    {preparedVehicles.map((v) => (
                      <button
                        key={v.path}
                        onClick={() => handleNewProject(v.path)}
                        className={`${menuItem} truncate`}
                      >
                        {state.language === 'en' && v.name_en ? v.name_en : v.name}
                      </button>
                    ))}
                  </>
                )}
              </div>
            )}
          </div>

          {/* Editable Project Title */}
          {project && (
            <div className="flex min-w-0 items-center gap-1.5 ml-1">
              <input
                value={project.name}
                onChange={(e) => {
                  const val = e.target.value;
                  state.commitMutation('重命名方案', (d) => {
                    d.name = val;
                  });
                }}
                className="min-w-14 w-36 h-8 truncate rounded border border-transparent bg-transparent px-2 text-xs font-medium text-[#e4ebe6] hover:bg-[#29302d] hover:border-[#414a44] focus:bg-[#1b1f1d] focus-visible:outline-2 focus-visible:outline-[#a4dfcf]"
                aria-label={t('工程名称')} title={t('编辑工程名称')}
              />
              {dirty && <span className="shrink-0 text-[10px] text-amber-300 bg-amber-400/10 px-1.5 py-0.5 rounded">{t('未保存')}</span>}
            </div>
          )}
        </div>

        {/* Right: Undo/Redo + Bake Res + Export + Hot-Reload Install */}
        <div className="flex items-center gap-2 shrink-0">
          <div className="flex items-center bg-[#232528] rounded border border-[#34373b]">
            <button
              disabled={historyIndex <= 0}
              onClick={state.undo}
              className={`${iconButton} ${iconHint}`}
              aria-label={t('撤销 (Ctrl+Z)')}
            >
              <Undo2 className="w-3.5 h-3.5" />
            </button>
            <button
              disabled={historyIndex >= history.length - 1}
              onClick={state.redo}
              className={`${iconButton} ${iconHint}`}
              aria-label={t('重做 (Ctrl+Y)')}
            >
              <Redo2 className="w-3.5 h-3.5" />
            </button>
          </div>

          {/* Bake Resolution Selector (Native vs 4K Upsample) */}
          {project && (
            <select
              value={project.bake_resolution}
              onChange={(e) => {
                const res = e.target.value as BakeResolution;
                state.commitMutation(msg('切换输出规格至 {0}', res.toUpperCase()), (d) => {
                  d.bake_resolution = res;
                });
              }}
              className={`${secondaryButton} px-2`}
              aria-label={t('导出与热更新贴图分辨率')} title={t('导出与热更新贴图分辨率')}
            >
              <option value="native">{t('贴图 · 原尺寸')}</option>
              <option value="4k">{t('贴图 · 4K')}</option>
            </select>
          )}

          <button
            id="settings-command" aria-haspopup="dialog"
            onClick={() => {
              setSettingsError('');
              setTempGamePath(gamePath);
              setTempPersonalDir(personalAssetsDir);
              setTempInstallName(project?.install_name || '');
              if (project) setSettingsModalOpen(true);
              else setModelSettingsOpen(true);
            }}
            className={`${iconButton} ${iconHint}`}
            aria-label={t('工作台设置')}
          >
            <Settings className="w-3.5 h-3.5" />
          </button>

          <button
            id="export-command" aria-haspopup="dialog"
            aria-label={t('导出发布包')} title={t('导出发布包')}
            disabled={busy || !project}
            onClick={() => setExportModalOpen(true)}
            className={secondaryButton}
          >
            <Download className="w-3.5 h-3.5 text-[#a4dfcf]" />
            {t('导出发布包')}
          </button>

          <button
            disabled={busy || !project}
            id="install-command"
            onClick={() => gamePath ? setConfirmInstall(true) : void handleHotReloadInstall()}
            className={primaryButton}
            title={t('烘焙并更新 UserSkins 的同名涂装。在机库刷新可查看结果。')}
          >
            <Rocket className="w-3.5 h-3.5" /> {t('热更新到游戏')}
          </button>

          <button
            onClick={state.toggleRightDock}
            className={`${iconButton} ${iconHint} after:right-0`}
            aria-expanded={!rightCollapsed}
            aria-label={rightCollapsed ? t('展开右侧图层与属性栏') : t('收起右侧图层与属性栏')}
          >
            {rightCollapsed ? <PanelRightOpen className="w-4 h-4" /> : <PanelRightClose className="w-4 h-4" />}
          </button>
        </div>
      </header>

      {confirmInstall && project && (
        <CommandDialog title={t('确认更新游戏涂装')} width="w-[460px]" returnTo="install-command" onClose={() => setConfirmInstall(false)}>
          {textureOptions}
          <p className="break-all rounded bg-[#181d1b] p-3">{gamePath}/UserSkins/{project.install_name}</p>
          <p className="text-amber-200">{t('同名目录中的所有文件都会被替换。工程撤销无法恢复这些文件，请先备份。')}</p>
          <div className="flex justify-end gap-2">
            <button className={secondaryButton} onClick={() => setConfirmInstall(false)}>{t('取消')}</button>
            <button className={primaryButton} onClick={() => { setConfirmInstall(false); void handleHotReloadInstall(); }}>{t('确认更新')}</button>
          </div>
        </CommandDialog>
      )}
      {pendingChange && project && (
        <CommandDialog title={t('当前工程尚未保存')} width="w-[440px]" returnTo="file-command" onClose={() => setPendingChange(null)}>
          <p className="break-words leading-relaxed">
            {t('即将{0}。如果放弃修改，「{1}」中未保存的内容将丢失，无法撤销。', msg(pendingChange.label), project.name)}
          </p>
          <div className="flex flex-wrap justify-end gap-2">
            <button className={secondaryButton} onClick={() => setPendingChange(null)}>{t('取消')}</button>
            <button className={`${secondaryButton} text-[#ffb7a9]`} onClick={() => runFileAction(pendingChange, false)}>{t('放弃修改')}</button>
            <button className={primaryButton} onClick={() => runFileAction(pendingChange, true)}>{t('保存并继续')}</button>
          </div>
        </CommandDialog>
      )}

      {/* Settings & Hot-Reload Target Modal */}
      {modelSettingsOpen && (
        <AgentDialog initialPage="settings" returnTo="settings-command" onClose={() => setModelSettingsOpen(false)} />
      )}
      {settingsModalOpen && !modelSettingsOpen && project && (
        <CommandDialog title={t('工作台设置')} width="w-[460px]" returnTo="settings-command" onClose={() => setSettingsModalOpen(false)}>
            <button type="button" onClick={() => setModelSettingsOpen(true)} aria-haspopup="dialog"
              className={`${secondaryButton} w-full justify-start py-2.5`}>
              <Sparkles className="size-4 text-[#a4dfcf]" /> {t('自定义大模型')} <ChevronRight className="ml-auto size-4" />
            </button>
            <h3 className="border-t border-[#39403c] pt-3 text-xs font-semibold">{t('游戏目录与热更新')}</h3>
            <div className="space-y-1.5">
              <label htmlFor="studio-game-path" className="block font-medium">{t('《战争雷霆》安装根目录')}</label>
              <div className="flex gap-2">
                <input
                  id="studio-game-path" aria-describedby="studio-game-path-hint"
                  value={tempGamePath}
                  onChange={(e) => { setSettingsError(''); setTempGamePath(e.target.value); }}
                  placeholder={t('例如 D:/SteamLibrary/steamapps/common/War Thunder')}
                  className={`${field} flex-1`}
                />
                <button
                  onClick={async () => {
                    const dlg = await api.nativeDialog('folder', { title: t('选择 War Thunder 安装根目录') });
                    if (dlg.path) { setSettingsError(''); setTempGamePath(dlg.path); }
                  }}
                  className={secondaryButton}
                >
                  {t('浏览…')}
                </button>
              </div>
              <p id="studio-game-path-hint" className="text-[11px] text-[#a7b1aa]">{t('请选择含 aces.vromfs.bin 和 content 的游戏根目录，留空则自动查找。')}</p>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="studio-personal-dir" className="block font-medium">{t('个人常驻素材库目录')}</label>
              <div className="flex gap-2">
                <input
                  id="studio-personal-dir"
                  value={tempPersonalDir}
                  onChange={(e) => setTempPersonalDir(e.target.value)}
                  placeholder={t('留空则使用默认本机个人素材目录')}
                  className={`${field} flex-1`}
                />
                <button
                  onClick={async () => {
                    const dlg = await api.nativeDialog('folder', { title: t('选择个人常驻素材库目录') });
                    if (dlg.path) setTempPersonalDir(dlg.path);
                  }}
                  className={secondaryButton}
                >
                  {t('浏览…')}
                </button>
              </div>
              <p className="text-[11px] text-[#a7b1aa]">{t('子文件夹会自动作为分类，换车型开新工程均可直接复用。')}</p>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="studio-install-name" className="block font-medium">{t('UserSkins 涂装文件夹名')}</label>
              <input
                id="studio-install-name" aria-describedby="studio-install-hint"
                value={tempInstallName}
                onChange={(e) => setTempInstallName(e.target.value)}
                className={`${field} w-full font-mono`}
              />
              <p id="studio-install-hint" className="text-[11px] text-[#d9be89]">{t('每次热更新会覆盖这个同名文件夹。')}</p>
            </div>

            {settingsError && <p role="alert" className="break-words text-[#ffb7a9]">{settingsError}</p>}
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setSettingsModalOpen(false)}
                className={secondaryButton}
              >
                {t('取消')}
              </button>
              <button
                onClick={async () => {
                  try {
                    const name = tempInstallName.trim();
                    if (name && (/[<>:"/\\|?*]/.test(name) || name.startsWith('.') || name.endsWith('.') || name.length > 80)) {
                      setSettingsError(t('请输入不含路径分隔符的文件夹名，首尾不能为点，最多 80 个字符。'));
                      return;
                    }
                    const patch: { game_path?: string; personal_assets_dir?: string } = {};
                    if (tempGamePath.trim() !== gamePath) patch.game_path = tempGamePath.trim();
                    if (tempPersonalDir !== personalAssetsDir) patch.personal_assets_dir = tempPersonalDir;
                    if (Object.keys(patch).length > 0) {
                      const res = await api.updateSettings(patch);
                      if (res.game_path !== gamePath) setCatalog([]);
                      useWorkbenchStore.setState({
                        gamePath: res.game_path,
                        personalAssetsDir: res.personal_assets_dir,
                        personalAssets: res.personal_assets,
                      });
                    }
                    const changedName = !!tempInstallName.trim() && tempInstallName.trim() !== project.install_name;
                    if (changedName) {
                      state.commitMutation('修改游戏热更新目录名', (d) => {
                        d.install_name = tempInstallName.trim();
                      });
                    }
                    setSettingsModalOpen(false);
                    state.setStatus(changedName ? '设置已更新。请保存工程以保留新的热更新目录名。' : '游戏目录、个人素材库与热更新配置已保存。');
                  } catch (err) {
                    setSettingsError(t(diagnostic((err as Error).message)));
                    state.setStatus(diagnostic((err as Error).message));
                  }
                }}
                className={primaryButton}
              >
                {t('保存配置')}
              </button>
            </div>
        </CommandDialog>
      )}

      {/* Export Package Modal */}
      {exportModalOpen && project && (
        <CommandDialog title={t('导出发布包')} width="w-[440px]" returnTo="export-command" onClose={() => setExportModalOpen(false)}>
            {textureOptions}
            <div className="space-y-1.5">
              <p className="font-medium">{t('烘焙规格')} <strong className="ml-2 text-[#a4dfcf]">{project.bake_resolution === '4k' ? '4096 × 4096' : t('原尺寸贴图')}</strong></p>
              <p className="text-[#b0b9b3] leading-relaxed">{t('模板含')} <code>_n</code> {t('法线贴图时，导出会写入所设材质的光滑度与金属度，并保留原车铆钉法线。')}</p>
              <p className="text-[#b0b9b3] leading-relaxed">{t('完整目录包含游戏涂装文件和 ZIP。以下附加项不会写入游戏 ZIP。')}</p>
            </div>
            <label className="flex items-start gap-2 text-[#e4e6e8] leading-relaxed">
              <input type="checkbox" className="mt-0.5 size-4 accent-[#a4dfcf]"
                checked={includeProofs} onChange={e => setIncludeProofs(e.target.checked)} />
              {t('附上多视角回贴图（PNG）')}
            </label>
            <label className="flex items-start gap-2 text-[#e4e6e8] leading-relaxed">
              <input
                type="checkbox"
                className="mt-0.5 size-4 accent-[#a4dfcf]"
                checked={includeShowcase}
                onChange={(e) => setIncludeShowcase(e.target.checked)}
              />
              {t('附上离线 3D 展厅（HTML）')}
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={async () => {
                  setExportModalOpen(false);
                  const dlg = await api.nativeDialog('save', {
                    title: t('导出标准 WT Live 游戏涂装压缩包 (.zip)'),
                    initial_file: `${project.install_name}.zip`,
                    default_ext: '.zip',
                    filetypes: [[t('游戏涂装 ZIP'), '*.zip']],
                  });
                  if (!dlg.path) return;
                  state.setBusy(true);
                  state.setStatus(msg('正在导出游戏 ZIP 至 {0}…', dlg.path));
                  try {
                    const res = await api.exportPackage(project, dlg.path, true, false);
                    state.setStatus(msg('已导出标准单层游戏涂装包：{0}', res.zip_path));
                  } catch (err) {
                    state.setStatus(msg('导出失败：{0}', diagnostic((err as Error).message)));
                  } finally {
                    state.setBusy(false);
                  }
                }}
                className={secondaryButton}
              >
                {t('仅导出游戏涂装 .ZIP')}
              </button>
              <button
                onClick={async () => {
                  setExportModalOpen(false);
                  const dlg = await api.nativeDialog('folder', { title: t('选择完整交付包父目录') });
                  if (!dlg.path) return;
                  const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
                  const dest = `${dlg.path}/${project.name}_${stamp}`;
                  state.setBusy(true);
                  state.setStatus(msg('正在导出完整交付目录至 {0}…', dest));
                  try {
                    const res = await api.exportPackage(project, dest, false, includeShowcase, includeProofs);
                    state.setStatus(msg('完整成品已导出至：{0}', res.directory));
                  } catch (err) {
                    state.setStatus(msg('导出失败：{0}', diagnostic((err as Error).message)));
                  } finally {
                    state.setBusy(false);
                  }
                }}
                className={primaryButton}
              >
                {t('导出完整交付目录…')}
              </button>
            </div>
        </CommandDialog>
      )}

      {/* Game Vehicle Catalog Modal */}
      {gamePickerOpen && (
        <CommandDialog title={t('从游戏选择载具')} width="w-[640px]" returnTo="vehicle-command" onClose={() => setGamePickerOpen(false)}>
            <div className="flex gap-2">
              <input
                aria-label={t('扫描载具的游戏安装根目录')}
                value={tempGamePath}
                disabled={scanningCatalog}
                onChange={(e) => { setScanError(''); setCatalog([]); setTempGamePath(e.target.value); }}
                placeholder={t('选择本机 War Thunder 根目录…')}
                className={`${field} flex-1`}
              />
              <button
                disabled={scanningCatalog}
                onClick={async () => {
                  const dlg = await api.nativeDialog('folder', { title: t('选择 War Thunder 根目录') });
                  if (dlg.path) {
                    setTempGamePath(dlg.path);
                    scanVehicles(dlg.path);
                  }
                }}
                className={secondaryButton}
              >
                {t('浏览')}
              </button>
              <button
                disabled={scanningCatalog}
                onClick={() => scanVehicles(tempGamePath)}
                className={primaryButton}
              >
                {scanningCatalog ? t('扫描中…') : t('扫描载具')}
              </button>
            </div>

            {scanError && <p role="alert" className="break-words text-[#ffb7a9]">{scanError} {t('请重新选择含 aces.vromfs.bin 和 content 的游戏根目录。')}</p>}
            <div className="relative">
              <Search aria-hidden="true" className="w-3.5 h-3.5 text-[#a3ada6] absolute left-2.5 top-2.5" />
              <input
                aria-label={t('按载具名称或游戏 ID 搜索')}
                value={catalogQuery}
                onChange={(e) => setCatalogQuery(e.target.value)}
                placeholder={t('搜索载具名称或游戏 ID')}
                className={`${field} w-full pl-8`}
              />
            </div>

            <div className="min-h-36 max-h-[46vh] overflow-y-auto border border-[#3a423e] rounded-md bg-[#1c211e] divide-y divide-[#303632]">
              {filteredCatalog.length === 0 ? (
                <div className="p-8 text-center text-[#8e9196]">
                  {scanningCatalog ? t('正在检索客户端模型库…') : catalog.length ? t('没有匹配的载具') : t('选择游戏目录并点击「扫描载具」查看车型')}
                </div>
              ) : (
                filteredCatalog.map((row) => (
                  <button
                    key={row.id}
                    aria-label={t('载入 {0} ({1})', row.name, row.id)}
                    onDoubleClick={() => prepareVehicle(row)}
                    onClick={(e) => { if (e.detail === 0) prepareVehicle(row); }}
                    className="group flex w-full items-center justify-between px-3 py-2 text-left hover:bg-[#2d423e] active:bg-[#293731] focus-visible:bg-[#2d423e] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[#a4dfcf]"
                  >
                    <span>
                      <span className="block font-medium">{row.name}</span>
                      <span className="block text-[11px] text-[#a2aca6] font-mono">{row.id}</span>
                    </span>
                    <span aria-hidden="true" className="invisible text-[11px] text-[#acdfca] group-hover:visible group-focus-visible:visible">{t('双击或按 Enter 载入')}</span>
                  </button>
                ))
              )}
            </div>
        </CommandDialog>
      )}
    </>
  );
};

import { create } from 'zustand';
import { api } from '../api/client';
import { diagnostic, localizeSmartPlan, msg, translations, type Language, type LanguagePreference, type UiText } from '../i18n';
import type {
  ActiveTool,
  ArtStylePreset,
  BuiltinElement,
  CameraBookmark,
  FontOption,
  GuideLine,
  HistoryEntry,
  LayerNode,
  LiveryTemplateMeta,
  LiveProposal,
  MaterialSpec,
  NodeKind,
  PersonalAssetItem,
  PlacementScoreReport,
  ProjectSnapshot,
  ProjectV3,
  ShapeKind,
  SmartSelectionPlan,
  SmartSelectionResult,
  StageMode,
  VehicleMeta,
} from '../types';

export function uid(prefix = 'node'): string {
  return `${prefix}_${Math.random().toString(36).slice(2, 10)}`;
}

export function cloneProject(p: ProjectV3): ProjectV3 {
  return structuredClone(p);
}

export function findNodeInTree(
  nodes: LayerNode[],
  id: string
): { node: LayerNode; list: LayerNode[]; index: number; parent: LayerNode | null } | null {
  const walk = (
    list: LayerNode[],
    parent: LayerNode | null
  ): { node: LayerNode; list: LayerNode[]; index: number; parent: LayerNode | null } | null => {
    for (let i = 0; i < list.length; i++) {
      if (list[i].id === id) return { node: list[i], list, index: i, parent };
      if (list[i].kind === 'folder' && list[i].children) {
        const sub = walk(list[i].children!, list[i]);
        if (sub) return sub;
      }
    }
    return null;
  };
  return walk(nodes, null);
}

export function flattenRenderStack(nodes: LayerNode[]): LayerNode[] {
  let anySolo = false;
  const checkSolo = (items: LayerNode[]) => {
    for (const n of items) {
      if (n.solo) anySolo = true;
      if (n.kind === 'folder' && n.children) checkSolo(n.children);
    }
  };
  checkSolo(nodes);

  const out: LayerNode[] = [];
  const walk = (
    items: LayerNode[],
    ancVis: boolean,
    ancSolo: boolean,
    opMul: number,
    scopeChain: (string | string[])[],
    folderMat: MaterialSpec | null
  ) => {
    for (const n of items) {
      const vis = ancVis && n.visible !== false;
      const isSolo = ancSolo || Boolean(n.solo);
      const effOp = opMul * (n.opacity ?? 1);
      const hasScope = Array.isArray(n.scope) ? n.scope.length > 0 : Boolean(n.scope);
      const nextChain = hasScope ? [...scopeChain, n.scope] : scopeChain;
      const ownMat = n.material;
      const effMat =
        ownMat && ownMat.mode !== 'inherit'
          ? ownMat
          : folderMat || ownMat || { mode: 'inherit', smoothness: 0.42, metalness: 0 };

      if (n.kind === 'folder') {
        walk(n.children || [], vis, isSolo, effOp, nextChain, effMat);
      } else {
        if (!vis || effOp <= 0) continue;
        if (anySolo && !isSolo) continue;
        out.push({
          ...n,
          effective_opacity: effOp,
          scope_chain: nextChain,
          effective_material: effMat,
        });
      }
    }
  };
  walk(nodes, true, false, 1, [], null);
  return out;
}

export interface HoveredSurface {
  face: number;
  panelId: number;
  islandId: number;
  slot: number;
  uv: [number, number];
  world: [number, number, number];
}

interface WorkbenchState {
  ready: boolean;
  busy: boolean;
  fileBusy: boolean;
  version: string;
  statusMessage: UiText;
  language: Language;
  languagePreference: LanguagePreference;
  sessionId: string;
  revision: string;
  gamePath: string;
  personalAssetsDir: string;
  personalAssets: PersonalAssetItem[];
  bundleDir: string | null;
  dirty: boolean;

  fonts: FontOption[];
  builtinElements: BuiltinElement[];
  liveryTemplates: LiveryTemplateMeta[];
  artStylePresets: ArtStylePreset[];
  preparedVehicles: { name: string; name_en?: string; path: string }[];
  vehicleMeta: VehicleMeta | null;
  geometryVersion: number;

  project: ProjectV3 | null;
  selectedId: string | null;
  selectedAssetId: string | null;

  // History
  history: HistoryEntry[];
  historyIndex: number;
  savedHistoryId: string;

  // Workspace Layout & Stage View
  leftTab: 'assets' | 'regions';
  leftCollapsed: boolean;
  rightCollapsed: boolean;
  stageMode: StageMode;
  showWhiteClay: boolean;
  showProof: boolean;
  proofVersion: number;
  activeUvSlot: number;
  wipePosition: number;
  compareSnapshotId: string | null;
  lightAngles: [number, number]; // [yaw, pitch]
  showGuides: boolean;
  snapEnabled: boolean;

  // Camera & Scope & Tools
  viewName: string;
  camera: [number, number, number, number, number, number];
  activeScope: string | string[];
  comboDraft: string[] | null;
  draftPreviewIsolated: boolean;
  hoveredDraftMember: string | null;
  smartSelection: SmartSelectionResult | null;
  smartHoveredPlanId: string | null;
  smartSelectedPlanId: string | null;
  activeTool: ActiveTool;
  pendingScopePicks: number;
  pendingNode: LayerNode | null;
  ghostCursorCanvas: [number, number] | null;
  hoveredSurface: HoveredSurface | null;
  inspectedFaceInfo: Record<string, unknown> | null;
  eyedropperStats: { writable_texels: number; matched_texels: number; sample_color: string } | null;
  placementScore: PlacementScoreReport | null;

  // Live Agent Proposal
  pendingProposal: LiveProposal | null;
  modelRequestPending: boolean;

  // Actions
  init: () => Promise<void>;
  setStatus: (msg: UiText) => void;
  setBusy: (busy: boolean) => void;
  setLeftTab: (tab: 'assets' | 'regions') => void;
  toggleLeftDock: () => void;
  toggleRightDock: () => void;
  setStageMode: (mode: StageMode) => void;
  setShowWhiteClay: (v: boolean) => void;
  setShowProof: (v: boolean) => Promise<void>;
  setActiveUvSlot: (slot: number) => void;
  setWipePosition: (pos: number) => void;
  setCompareSnapshotId: (id: string | null) => void;
  setLightAngles: (angles: [number, number]) => void;
  setShowGuides: (v: boolean) => void;
  setSnapEnabled: (v: boolean) => void;

  setCamera: (cam: [number, number, number, number, number, number], viewName?: string) => void;
  selectPresetView: (preset: string) => void;
  setActiveScope: (scope: string | string[]) => void;
  setActiveTool: (tool: ActiveTool) => void;
  toggleAssetSelection: (assetId: string) => void;
  cancelInteraction: () => void;
  toggleComboMember: (scopeId: string) => void;
  removeComboMember: (scopeId: string) => void;
  clearComboDraft: () => void;
  setDraftPreviewIsolated: (v: boolean) => void;
  setHoveredDraftMember: (scopeId: string | null) => void;
  setSmartSelection: (res: SmartSelectionResult | null) => void;
  setSmartHoveredPlanId: (id: string | null) => void;
  setSmartSelectedPlanId: (id: string | null) => void;
  applySmartPlan: (plan: SmartSelectionPlan, mode: 'scope' | 'combo' | 'save_group', customName?: string) => void;
  saveComboGroup: (name: string) => void;
  armNewLayer: (node: LayerNode, toggle?: boolean) => void;
  setGhostCursor: (pt: [number, number] | null) => void;
  setHoveredSurface: (surf: HoveredSurface | null) => void;

  // Project mutations with history
  mergeImportedAssets: (project: ProjectV3) => void;
  commitMutation: (label: UiText, mutator: (draft: ProjectV3) => string | null | void) => void;
  updateNodeSilent: (id: string, patch: Partial<LayerNode>) => void;
  checkpointHistory: (label: UiText) => void;
  selectNode: (id: string | null) => void;
  addFolder: (name?: string) => void;
  addFillRecolorLayer: (mode?: 'solid' | 'eyedropper' | 'hsl') => void;
  startAddTextLayer: (withPlate?: boolean) => void;
  startAddShapeLayer: (shape?: ShapeKind) => void;
  moveNodeStep: (id: string, delta: -1 | 1) => void;
  moveNodeToFolder: (id: string, folderId: string | null) => void;
  duplicateNode: (id: string) => void;
  deleteNode: (id: string) => void;
  locateNodeCamera: (id: string) => void;

  // Bookmarks, Guides & Snapshots
  addBookmark: (name: string) => void;
  applyBookmark: (bm: CameraBookmark) => void;
  deleteBookmark: (id: string) => void;
  addGuide: (axis: 'h' | 'v', position?: number) => void;
  updateGuide: (id: string, position: number) => void;
  clearGuides: () => void;
  captureSnapshot: (name?: string) => void;
  deleteSnapshot: (id: string) => void;

  // History navigation
  undo: () => void;
  redo: () => void;
  jumpToHistory: (index: number) => void;

  // File / Vehicle / Export / Agent actions
  replaceLoadedSession: (project: ProjectV3, meta: VehicleMeta, bundleDir: string | null, status: UiText, revision: string) => void;
  acceptProposal: () => Promise<void>;
  rejectProposal: () => Promise<void>;
}

let syncTimer: number | null = null;
let syncing: Promise<unknown> = Promise.resolve();

// Finish any in-flight sync before the server replaces its current project.
export function drainWorkbenchSync() {
  if (syncTimer !== null) window.clearTimeout(syncTimer);
  syncTimer = null;
  return syncing;
}

export function flushWorkbenchSync() {
  const request = drainWorkbenchSync().then(async () => {
    const s = useWorkbenchStore.getState();
    if (s.fileBusy) throw new Error('工程正在保存或切换，请稍后再试。');
    if (!s.project) throw new Error('请先打开涂装工程。');
    const result = await api.syncState({
      session_id: s.sessionId,
      project: s.project, scope: s.activeScope, draft: s.comboDraft,
      selected_node: s.selectedId, view: s.viewName, camera: s.camera,
    });
    useWorkbenchStore.setState({ revision: result.revision });
    return result;
  });
  syncing = request.catch(() => {});
  return request;
}

function scheduleBackendSync(get: () => WorkbenchState) {
  if (syncTimer) window.clearTimeout(syncTimer);
  syncTimer = window.setTimeout(() => {
    if (get().project) void flushWorkbenchSync().catch(() => {});
  }, 220);
}

export const useWorkbenchStore = create<WorkbenchState>((set, get) => ({
  ready: false,
  busy: false,
  fileBusy: false,
  version: '',
  statusMessage: '正在连接本地涂装几何与 GPU 烘焙引擎…',
  language: /^zh(?:-|$)/i.test(navigator.language) ? 'zh' : 'en',
  languagePreference: 'auto',
  sessionId: '',
  revision: '',
  gamePath: '',
  personalAssetsDir: '',
  personalAssets: [],
  bundleDir: null,
  dirty: false,

  fonts: [],
  builtinElements: [],
  liveryTemplates: [],
  artStylePresets: [],
  preparedVehicles: [],
  vehicleMeta: null,
  geometryVersion: 0,

  project: null,
  selectedId: null,
  selectedAssetId: null,

  history: [],
  historyIndex: -1,
  savedHistoryId: '',

  leftTab: 'assets',
  leftCollapsed: false,
  rightCollapsed: false,
  stageMode: 'single_3d',
  showWhiteClay: false,
  showProof: false,
  proofVersion: 0,
  activeUvSlot: 0,
  wipePosition: 0.5,
  compareSnapshotId: null,
  lightAngles: [38, 52],
  showGuides: true,
  snapEnabled: true,

  viewName: '右前斜视',
  camera: [30, 20, 0, 1, 0, 120],
  activeScope: '',
  comboDraft: null,
  draftPreviewIsolated: false,
  hoveredDraftMember: null,
  smartSelection: null,
  smartHoveredPlanId: null,
  smartSelectedPlanId: null,
  activeTool: 'select_transform',
  pendingScopePicks: 0,
  pendingNode: null,
  ghostCursorCanvas: null,
  hoveredSurface: null,
  inspectedFaceInfo: null,
  eyedropperStats: null,
  placementScore: null,
  pendingProposal: null,
  modelRequestPending: false,

  init: async () => {
    try {
      const boot = await api.bootstrap();
      const defaultCam = boot.vehicle_meta.preset_cameras['右前斜视'] || [30, 20, 0, 1, 0, 120];
      const initialEntry: HistoryEntry = {
        id: uid('hist'),
        label: '打开初始工程',
        timestamp: new Date().toLocaleTimeString(),
        project: cloneProject(boot.project),
        selectedId: boot.project.nodes.length ? boot.project.nodes[boot.project.nodes.length - 1].id : null,
      };
      set({
        ready: true,
        version: boot.version,
        language: boot.language,
        languagePreference: boot.language_preference,
        sessionId: boot.session_id,
        revision: boot.revision,
        gamePath: boot.game_path,
        personalAssetsDir: boot.personal_assets_dir || '',
        personalAssets: boot.personal_assets || [],
        fonts: boot.fonts,
        builtinElements: boot.builtin_elements,
        liveryTemplates: boot.livery_templates || [],
        artStylePresets: boot.art_style_presets || [],
        preparedVehicles: boot.prepared_vehicles,
        bundleDir: boot.bundle_dir,
        project: boot.project,
        vehicleMeta: boot.vehicle_meta,
        geometryVersion: 1,
        camera: defaultCam,
        viewName: '右前斜视',
        selectedId: initialEntry.selectedId,
        history: [initialEntry],
        historyIndex: 0,
        savedHistoryId: initialEntry.id,
        pendingProposal: boot.pending_proposal,
        statusMessage: msg('已就绪 · {0}（{1} 三角面）', boot.vehicle_meta.name, boot.vehicle_meta.face_count.toLocaleString()),
      });
    } catch (err) {
      const error = err as Error;
      set({ statusMessage: error.message === 'Failed to fetch' || error.name === 'TimeoutError'
        ? '未能连接本地引擎。请点击“重新连接”。如果仍然失败，请关闭此窗口并重新打开工作台。'
        : msg('引擎初始化失败：{0}', diagnostic(error.message)) });
    }
  },

  setStatus: (msg) => set({ statusMessage: msg }),
  setBusy: (busy) => set({ busy }),
  setLeftTab: (tab) => set({ leftTab: tab }),
  toggleLeftDock: () => set((s) => ({ leftCollapsed: !s.leftCollapsed })),
  toggleRightDock: () => set((s) => ({ rightCollapsed: !s.rightCollapsed })),
  setStageMode: (mode) => set({ stageMode: mode }),
  setShowWhiteClay: (v) => set({ showWhiteClay: v, showProof: false }),

  setShowProof: async (v) => {
    const s = get();
    if (!v) {
      set({ showProof: false, statusMessage: '已返回实时非破坏性编辑视图。' });
      return;
    }
    if (!s.project) return;
    set({ busy: true, statusMessage: '正在通过 GPU 极速烘焙并回读贴图校样…' });
    try {
      await api.bakeProof(s.project);
      set((prev) => ({
        busy: false,
        showProof: true,
        showWhiteClay: false,
        proofVersion: prev.proofVersion + 1,
        statusMessage: '已切换至『导出贴图回读校样』，右键环绕检查 UV 接缝与实际分辨率。',
      }));
    } catch (err) {
      set({ busy: false, statusMessage: msg('回读烘焙失败：{0}', diagnostic((err as Error).message)) });
    }
  },

  setActiveUvSlot: (slot) => set({ activeUvSlot: slot }),
  setWipePosition: (pos) => set({ wipePosition: Math.max(0.04, Math.min(0.96, pos)) }),
  setCompareSnapshotId: (id) => set({ compareSnapshotId: id }),
  setLightAngles: (angles) => set({ lightAngles: angles }),
  setShowGuides: (v) => set({ showGuides: v }),
  setSnapEnabled: (v) => set({ snapEnabled: v }),

  setCamera: (cam, viewName = '自由轨道') => {
    set({ camera: cam, viewName });
    scheduleBackendSync(get);
  },

  selectPresetView: (preset) => {
    const meta = get().vehicleMeta;
    if (!meta) return;
    const cam = meta.preset_cameras[preset];
    if (cam) {
      set({ camera: [...cam], viewName: preset });
      scheduleBackendSync(get);
    }
  },

  setActiveScope: (scope) => {
    set({ activeScope: scope, showProof: false });
    scheduleBackendSync(get);
  },

  setActiveTool: (tool) => {
    set((s) => ({
      activeTool: tool,
      pendingNode: tool === 'place_pending' ? s.pendingNode : null,
      ghostCursorCanvas: null,
      comboDraft:
        tool === 'pick_panel' || tool === 'pick_island'
          ? s.comboDraft
          : null,
      draftPreviewIsolated:
        tool === 'pick_panel' || tool === 'pick_island'
          ? s.draftPreviewIsolated
          : false,
      hoveredDraftMember:
        tool === 'pick_panel' || tool === 'pick_island'
          ? s.hoveredDraftMember
          : null,
      smartSelection: tool === 'agent_pick' ? s.smartSelection : null,
      smartHoveredPlanId: tool === 'agent_pick' ? s.smartHoveredPlanId : null,
      smartSelectedPlanId: tool === 'agent_pick' ? s.smartSelectedPlanId : null,
      showProof: false,
    }));
    scheduleBackendSync(get);
  },

  toggleComboMember: (scopeId) => {
    set((s) => {
      const cur = new Set(s.comboDraft || []);
      const removed = cur.has(scopeId);
      if (removed) cur.delete(scopeId);
      else cur.add(scopeId);
      const next = Array.from(cur);
      return {
        comboDraft: next,
        draftPreviewIsolated: next.length > 0 ? s.draftPreviewIsolated : false,
        statusMessage: removed
          ? msg('已取消该块 · 组合草稿当前 {0} 块', next.length)
          : msg('已加入多选 · 组合草稿当前 {0} 块', next.length),
      };
    });
    scheduleBackendSync(get);
  },

  removeComboMember: (scopeId) => {
    set((s) => {
      const next = (s.comboDraft || []).filter((item) => item !== scopeId);
      return {
        comboDraft: next,
        hoveredDraftMember: s.hoveredDraftMember === scopeId ? null : s.hoveredDraftMember,
        draftPreviewIsolated: next.length > 0 ? s.draftPreviewIsolated : false,
        statusMessage: msg('组合选区草稿：已选 {0} 个分块', next.length),
      };
    });
    scheduleBackendSync(get);
  },

  clearComboDraft: () => {
    set({
      comboDraft: [],
      draftPreviewIsolated: false,
      hoveredDraftMember: null,
      statusMessage: '已清空多块组合草稿，可继续点选面板或 UV 岛。',
    });
    scheduleBackendSync(get);
  },

  setDraftPreviewIsolated: (v) => set({ draftPreviewIsolated: v }),
  setHoveredDraftMember: (scopeId) => set({ hoveredDraftMember: scopeId }),

  setSmartSelection: (res) =>
    set({
      smartSelection: res,
      smartHoveredPlanId: null,
      smartSelectedPlanId: res?.plans?.[0]?.id ?? null,
    }),

  setSmartHoveredPlanId: (id) => set({ smartHoveredPlanId: id }),
  setSmartSelectedPlanId: (id) => set({ smartSelectedPlanId: id }),

  applySmartPlan: (plan, mode, customName) => {
    const s = get();
    const loc = localizeSmartPlan(plan, s.language);
    if (mode === 'combo') {
      if (!plan.members.length) {
        set({ statusMessage: '该方案为整件网格范围，请直接「套用选区」。' });
        return;
      }
      const nextTool = plan.kind === 'uv_island' ? 'pick_island' : 'pick_panel';
      set({
        comboDraft: [...plan.members],
        draftPreviewIsolated: false,
        hoveredDraftMember: null,
        activeTool: nextTool,
        leftCollapsed: false,
        leftTab: 'regions',
        smartSelection: null,
        smartHoveredPlanId: null,
        smartSelectedPlanId: null,
        statusMessage: msg('已将「{0}」（{1} 块）载入多块组合，可继续点击模型增减分块。', loc.title, plan.members.length),
      });
      scheduleBackendSync(get);
      return;
    }

    if (mode === 'save_group') {
      if (!plan.members.length) {
        set({
          activeScope: plan.scope,
          comboDraft: null,
          draftPreviewIsolated: false,
          activeTool: 'select_transform',
          smartSelection: null,
          smartHoveredPlanId: null,
          smartSelectedPlanId: null,
          statusMessage: msg('已套用智能选件方案「{0}」。', loc.title),
        });
        scheduleBackendSync(get);
        return;
      }
      const cleanName =
        (customName || '').trim() ||
        loc.suggestedName ||
        translations[get().language]('分区_{0}', Object.keys(s.project?.groups || {}).length + 1);
      s.commitMutation(msg('保存表面分区「{0}」', cleanName), (draft) => {
        draft.groups[cleanName] = [...plan.members].sort();
        draft.active_group = cleanName;
      });
      set({
        activeScope: `组合/${cleanName}`,
        comboDraft: null,
        draftPreviewIsolated: false,
        hoveredDraftMember: null,
        activeTool: 'select_transform',
        smartSelection: null,
        smartHoveredPlanId: null,
        smartSelectedPlanId: null,
        statusMessage: msg('已保存智能选件分区「{0}」（{1} 块，自动启用区外共享纹素保护）。', cleanName, plan.members.length),
      });
      return;
    }

    // mode === 'scope'
    set({
      activeScope: plan.scope,
      comboDraft: null,
      draftPreviewIsolated: false,
      hoveredDraftMember: null,
      activeTool: 'select_transform',
      smartSelection: null,
      smartHoveredPlanId: null,
      smartSelectedPlanId: null,
      statusMessage: msg('已套用智能选件方案「{0}」（{1} 面）。', loc.title, plan.face_count),
    });
    scheduleBackendSync(get);
  },

  saveComboGroup: (name) => {
    const s = get();
    if (s.pendingScopePicks) return;
    const members = s.comboDraft && s.comboDraft.length ? s.comboDraft : Array.isArray(s.activeScope) ? s.activeScope : s.activeScope && (s.activeScope.startsWith('面板/') || s.activeScope.startsWith('UV岛/')) ? [s.activeScope] : [];
    if (!members.length) {
      set({ statusMessage: '请先在模型上点选至少一个面板或 UV 岛。' });
      return;
    }
    const cleanName = name.trim() || translations[get().language]('分区_{0}', Object.keys(s.project?.groups || {}).length + 1);
    s.commitMutation(msg('保存表面分区「{0}」', cleanName), (draft) => {
      draft.groups[cleanName] = [...members].sort();
      draft.active_group = cleanName;
    });
    set({
      activeScope: `组合/${cleanName}`,
      comboDraft: null,
      draftPreviewIsolated: false,
      hoveredDraftMember: null,
      activeTool: 'select_transform',
      statusMessage: msg('已保存命名分区「{0}」（{1} 块，自动启用区外共享纹素保护）。', cleanName, members.length),
    });
  },

  toggleAssetSelection: (assetId) => {
    const s = get();
    const asset = s.project?.assets[assetId];
    if (!asset) return;
    const selected = s.selectedAssetId !== assetId;
    const placingAsset = s.activeTool === 'place_pending' && !!s.pendingNode?.asset_id;
    set({
      selectedAssetId: selected ? assetId : null,
      ...(placingAsset && { activeTool: 'select_transform', pendingNode: null, ghostCursorCanvas: null }),
      ...(placingAsset || s.activeTool === 'select_transform'
        ? { statusMessage: selected ? msg('已选中素材「{0}」。', asset.name) : '已取消素材选择。' }
        : {}),
    });
  },

  cancelInteraction: () => {
    const s = get();
    const placing = s.activeTool === 'place_pending';
    const otherTool = s.activeTool !== 'select_transform' || s.comboDraft !== null;
    if (!otherTool && !s.selectedAssetId) return;
    set({
      activeTool: 'select_transform',
      pendingNode: null,
      ghostCursorCanvas: null,
      comboDraft: null,
      draftPreviewIsolated: false,
      hoveredDraftMember: null,
      smartSelection: null,
      smartHoveredPlanId: null,
      smartSelectedPlanId: null,
      selectedAssetId: placing || !otherTool ? null : s.selectedAssetId,
      statusMessage: placing ? '已取消放置。' : otherTool ? '已退出当前工具。' : '已取消素材选择。',
    });
  },

  armNewLayer: (node, toggle = false) => {
    const s = get();
    if (toggle && node.asset_id && s.activeTool === 'place_pending' &&
        s.pendingNode?.asset_id === node.asset_id && s.pendingNode.kind === node.kind) {
      set({
        activeTool: 'select_transform', pendingNode: null, ghostCursorCanvas: null,
        statusMessage: msg('已取消放置，素材「{0}」仍已选中。', node.name),
      });
      return;
    }
    set({
      selectedAssetId: node.asset_id || null,
      activeTool: 'place_pending',
      pendingNode: node,
      ghostCursorCanvas: null,
      comboDraft: null,
      showProof: false,
      statusMessage: msg('移动鼠标预览「{0}」落点，左键单击装甲表面确认放置，Esc 取消。', node.name),
    });
  },

  setGhostCursor: (pt) => set({ ghostCursorCanvas: pt }),
  setHoveredSurface: (surf) => set({ hoveredSurface: surf }),

  mergeImportedAssets: (incoming) => {
    const s = get();
    if (!s.project || s.fileBusy) return;
    // An import response may predate the last local edit. Keep the current layers.
    const assets = s.project.assets;
    const added = Object.values(incoming.assets).filter(a => !assets[a.id] || (assets[a.id].missing && !a.missing));
    if (!added.length) return;
    s.commitMutation(msg('导入 {0} 张素材', added.length), draft => {
      for (const asset of added) draft.assets[asset.id] = asset;
    });
  },

  commitMutation: (label, mutator) => {
    const s = get();
    if (!s.project) return;
    const nextProj = cloneProject(s.project);
    const maybeSel = mutator(nextProj);
    const nextSelected = maybeSel !== undefined ? maybeSel : s.selectedId;
    const entry: HistoryEntry = {
      id: uid('hist'),
      label,
      timestamp: new Date().toLocaleTimeString(),
      project: cloneProject(nextProj),
      selectedId: nextSelected,
    };
    const truncated = s.history.slice(0, s.historyIndex + 1).slice(-59);
    set({
      project: nextProj,
      selectedId: nextSelected,
      history: [...truncated, entry],
      historyIndex: truncated.length,
      dirty: true,
      placementScore: null,
      showProof: false,
    });
    scheduleBackendSync(get);
  },

  updateNodeSilent: (id, patch) => {
    const s = get();
    if (!s.project) return;
    const nextProj = cloneProject(s.project);
    const found = findNodeInTree(nextProj.nodes, id);
    if (!found) return;
    Object.assign(found.node, patch);
    set({ project: nextProj, dirty: true, showProof: false, placementScore: null });
  },

  checkpointHistory: (label) => {
    const s = get();
    if (!s.project) return;
    const entry: HistoryEntry = {
      id: uid('hist'),
      label,
      timestamp: new Date().toLocaleTimeString(),
      project: cloneProject(s.project),
      selectedId: s.selectedId,
    };
    const truncated = s.history.slice(0, s.historyIndex + 1).slice(-59);
    set({
      history: [...truncated, entry],
      historyIndex: truncated.length,
    });
    scheduleBackendSync(get);
  },

  selectNode: (id) => {
    set({ selectedId: id, placementScore: null });
    scheduleBackendSync(get);
  },

  addFolder: (name) => {
    const s = get();
    const scope = typeof s.activeScope === 'string' ? s.activeScope : s.activeScope;
    const folderId = uid('folder');
    s.commitMutation('新建作用域文件夹', (draft) => {
      draft.nodes.push({
        id: folderId,
        kind: 'folder',
        name: name || translations[get().language]('图层组 {0}', draft.nodes.filter((n) => n.kind === 'folder').length + 1),
        visible: true,
        solo: false,
        locked: false,
        opacity: 1,
        blend_mode: 'normal',
        detail_preserve: 0,
        scope: scope || '',
        material: { mode: 'inherit', smoothness: 0.42, metalness: 0 },
        expanded: true,
        children: [],
      });
      return folderId;
    });
  },

  addFillRecolorLayer: (mode = 'solid') => {
    const s = get();
    const id = uid('recolor');
    const labels = { solid: '底漆纯色染色', eyedropper: '吸管容差换色', hsl: 'HSL 色彩校正' };
    s.commitMutation(msg('添加{0}层', msg(labels[mode])), (draft) => {
      const node: LayerNode = {
        id,
        kind: 'fill_recolor',
        name: translations[s.language](labels[mode]),
        visible: true,
        solo: false,
        locked: false,
        opacity: 1,
        blend_mode: 'normal',
        detail_preserve: 0,
        scope: s.activeScope || '',
        material: { mode: 'inherit', smoothness: 0.42, metalness: 0 },
        color_spec: {
          mode,
          target_color: '#3B7A6E',
          strength: 1,
          preserve_shading: true,
          sample_color: '#FFFFFF',
          tolerance: 12,
          hue_shift: 0,
          saturation: 0,
          lightness: 0,
        },
      };
      const sel = s.selectedId ? findNodeInTree(draft.nodes, s.selectedId) : null;
      if (sel && sel.node.kind === 'folder') {
        sel.node.children = sel.node.children || [];
        sel.node.children.push(node);
      } else if (sel && sel.parent && sel.parent.children) {
        sel.parent.children.push(node);
      } else {
        draft.nodes.push(node);
      }
      return id;
    });
    if (mode === 'eyedropper') {
      set({ activeTool: 'eyedropper', statusMessage: '吸管已激活：单击 3D 车模或右侧 UV 贴图拾取要替换的源底色。' });
    }
  },

  startAddTextLayer: (withPlate = false) => {
    const s = get();
    const boldFont = s.fonts.find((f) => f.id === 'arialbd' || f.id === 'impact')?.id;
    const defaultFont = boldFont || s.fonts[0]?.id || 'msyh';
    const sampleText = withPlate ? 'A-01' : '07';
    s.armNewLayer({
      id: uid('text'),
      kind: 'text',
      name: withPlate
        ? translations[get().language]('标牌 · {0}', sampleText)
        : translations[get().language]('文字 · {0}', sampleText),
      visible: true,
      solo: false,
      locked: false,
      opacity: 1,
      blend_mode: 'normal',
      detail_preserve: 0.35,
      scope: s.activeScope || '',
      material: { mode: 'inherit', smoothness: 0.42, metalness: 0 },
      view: s.viewName,
      camera: [...s.camera],
      x: 800,
      y: 480,
      width: withPlate ? 240 : 200,
      height: null,
      angle: 0,
      flip_x: false,
      flip_y: false,
      mirror: false,
      crop: [0, 0, 0, 0],
      feather: [0, 0, 0, 0],
      normal_falloff: [70, 88],
      text_spec: {
        text: sampleText,
        vertical: false,
        font: defaultFont,
        size: withPlate ? 116 : 136,
        letter_spacing: 6,
        line_spacing: 12,
        fill: '#F4F4F2',
        stroke: '#14181A',
        stroke_width: withPlate ? 4 : 6,
        plate: withPlate,
        plate_fill: '#14191EE0',
        plate_gradient: null,
        plate_border: '#E4C56B',
        plate_border_width: 5,
        plate_radius: 14,
        padding: [30, 16],
      },
    });
  },

  startAddShapeLayer: (shape = 'stripe') => {
    const s = get();
    const presets: Record<
      ShapeKind,
      {
        name: string;
        width: number;
        angle: number;
        canvas_size: [number, number];
        fill: string;
        fill_end: string | null;
        stroke: string;
        stroke_width: number;
        corner_radius: number;
        secondary_ratio: number;
      }
    > = {
      stripe: {
        name: '通用色带',
        width: 460,
        angle: 0,
        canvas_size: [720, 110],
        fill: '#F2B830',
        fill_end: '#E8832A',
        stroke: '#14181A00',
        stroke_width: 0,
        corner_radius: 0,
        secondary_ratio: 0.25,
      },
      hazard: {
        name: '警示斜纹',
        width: 440,
        angle: 0,
        canvas_size: [720, 110],
        fill: '#F2B830',
        fill_end: '#181C1E',
        stroke: '#14181A00',
        stroke_width: 0,
        corner_radius: 0,
        secondary_ratio: 0.25,
      },
      double_line: {
        name: '双平行边线',
        width: 460,
        angle: 0,
        canvas_size: [720, 96],
        fill: '#F4F4F2',
        fill_end: '#E4B84A',
        stroke: '#14181A00',
        stroke_width: 0,
        corner_radius: 0,
        secondary_ratio: 0.28,
      },
      chevron: {
        name: '战术折角箭纹',
        width: 220,
        angle: 0,
        canvas_size: [360, 260],
        fill: '#F4F4F2',
        fill_end: null,
        stroke: '#14181A',
        stroke_width: 6,
        corner_radius: 0,
        secondary_ratio: 0.34,
      },
      frame: {
        name: '圆角装饰框',
        width: 220,
        angle: 0,
        canvas_size: [360, 360],
        fill: '#14181A00',
        fill_end: null,
        stroke: '#F4F4F2',
        stroke_width: 14,
        corner_radius: 24,
        secondary_ratio: 0.25,
      },
      circle: {
        name: '圆形徽环',
        width: 210,
        angle: 0,
        canvas_size: [360, 360],
        fill: '#F4F4F2',
        fill_end: null,
        stroke: '#14181A',
        stroke_width: 10,
        corner_radius: 0,
        secondary_ratio: 0.25,
      },
      roundel: {
        name: '同心圆机徽',
        width: 220,
        angle: 0,
        canvas_size: [360, 360],
        fill: '#C93A3A',
        fill_end: '#F4F4F2',
        stroke: '#14181A',
        stroke_width: 8,
        corner_radius: 0,
        secondary_ratio: 0.25,
      },
      star: {
        name: '五角星徽',
        width: 210,
        angle: 0,
        canvas_size: [360, 360],
        fill: '#F4F4F2',
        fill_end: null,
        stroke: '#14181A',
        stroke_width: 8,
        corner_radius: 0,
        secondary_ratio: 0.25,
      },
    };
    const p = presets[shape];
    s.armNewLayer({
      id: uid('shape'),
      kind: 'shape',
      name: translations[s.language](p.name),
      visible: true,
      solo: false,
      locked: false,
      opacity: 1,
      blend_mode: 'normal',
      detail_preserve: 0.45,
      scope: s.activeScope || '',
      material: { mode: 'inherit', smoothness: 0.42, metalness: 0 },
      view: s.viewName,
      camera: [...s.camera],
      x: 800,
      y: 480,
      width: p.width,
      height: null,
      angle: p.angle,
      flip_x: false,
      flip_y: false,
      mirror: false,
      crop: [0, 0, 0, 0],
      feather: [0, 0, 0, 0],
      normal_falloff: [70, 88],
      shape_spec: {
        shape,
        canvas_size: p.canvas_size,
        fill: p.fill,
        fill_end: p.fill_end,
        stroke: p.stroke,
        stroke_width: p.stroke_width,
        stripe_pitch: 56,
        stripe_ratio: 0.5,
        stripe_angle: 45,
        corner_radius: p.corner_radius,
        secondary_gap: 14,
        secondary_ratio: p.secondary_ratio,
      },
    });
  },

  moveNodeStep: (id, delta) => {
    get().commitMutation(delta > 0 ? '上移图层' : '下移图层', (draft) => {
      const found = findNodeInTree(draft.nodes, id);
      if (!found) return;
      const targetIdx = found.index + delta;
      if (targetIdx < 0 || targetIdx >= found.list.length) return;
      const [item] = found.list.splice(found.index, 1);
      found.list.splice(targetIdx, 0, item);
    });
  },

  moveNodeToFolder: (id, folderId) => {
    get().commitMutation('移动图层所属分组', (draft) => {
      const found = findNodeInTree(draft.nodes, id);
      if (!found) return;
      if (folderId && found.node.kind === 'folder') {
        if (found.node.id === folderId || findNodeInTree(found.node.children || [], folderId)) return;
      }
      const [item] = found.list.splice(found.index, 1);
      if (!folderId) {
        draft.nodes.push(item);
      } else {
        const dest = findNodeInTree(draft.nodes, folderId);
        if (dest && dest.node.kind === 'folder') {
          dest.node.children = dest.node.children || [];
          dest.node.children.push(item);
          dest.node.expanded = true;
        } else {
          draft.nodes.push(item);
        }
      }
    });
  },

  duplicateNode: (id) => {
    const reassign = (n: LayerNode) => {
      n.id = uid(n.kind);
      if (n.children) n.children.forEach(reassign);
    };
    get().commitMutation('复制图层', (draft) => {
      const found = findNodeInTree(draft.nodes, id);
      if (!found) return;
      const copy = structuredClone(found.node);
      reassign(copy);
      copy.name = translations[get().language]('{0} 副本', copy.name);
      found.list.splice(found.index + 1, 0, copy);
      return copy.id;
    });
  },

  deleteNode: (id) => {
    get().commitMutation('删除图层', (draft) => {
      const found = findNodeInTree(draft.nodes, id);
      if (!found) return null;
      found.list.splice(found.index, 1);
      return found.list.length ? found.list[Math.max(0, found.index - 1)].id : null;
    });
  },

  locateNodeCamera: (id) => {
    const s = get();
    if (!s.project) return;
    const found = findNodeInTree(s.project.nodes, id);
    if (!found) return;
    const n = found.node;
    if (n.camera) {
      set({
        camera: [...n.camera],
        viewName: n.view || '自由轨道',
        activeScope: n.scope || '',
        statusMessage: msg('已匹配至「{0}」的原始投影相机位。', n.name),
      });
    } else if (n.view && s.vehicleMeta?.preset_cameras[n.view]) {
      set({
        camera: [...s.vehicleMeta.preset_cameras[n.view]],
        viewName: n.view,
        activeScope: n.scope || '',
      });
    }
  },

  addBookmark: (name) => {
    const s = get();
    s.commitMutation(msg('保存相机书签「{0}」', name), (draft) => {
      draft.bookmarks.push({
        id: uid('bm'),
        name: name.trim() || translations[get().language]('机位 {0}', draft.bookmarks.length + 1),
        camera: [...s.camera],
      });
    });
  },

  applyBookmark: (bm) => {
    set({
      camera: [...bm.camera],
      viewName: `书签:${bm.name}`,
      statusMessage: msg('已切换至审片书签「{0}」', bm.name),
    });
  },

  deleteBookmark: (id) => {
    get().commitMutation('删除相机书签', (draft) => {
      draft.bookmarks = draft.bookmarks.filter((b) => b.id !== id);
    });
  },

  addGuide: (axis, position) => {
    get().commitMutation(axis === 'h' ? '添加水平参考线' : '添加垂直参考线', (draft) => {
      draft.guides.push({
        id: uid('guide'),
        axis,
        position: position ?? (axis === 'h' ? 480 : 800),
      });
    });
  },

  updateGuide: (id, position) => {
    const s = get();
    if (!s.project) return;
    const nextProj = cloneProject(s.project);
    const g = nextProj.guides.find((item) => item.id === id);
    if (g) {
      g.position = Math.round(position);
      set({ project: nextProj, dirty: true });
    }
  },

  clearGuides: () => {
    get().commitMutation('清空参考线', (draft) => {
      draft.guides = [];
    });
  },

  captureSnapshot: (name) => {
    const s = get();
    const snapId = uid('snap');
    s.commitMutation('保存对比快照', (draft) => {
      draft.snapshots.push({
        id: snapId,
        name: name?.trim() || translations[get().language]('快照 {0} ({1})', draft.snapshots.length + 1, new Date().toLocaleTimeString()),
        created_at: new Date().toISOString(),
        nodes: structuredClone(draft.nodes),
      });
    });
    set({
      compareSnapshotId: snapId,
      statusMessage: '已保存当前图层快照，可切换至『A/B 分屏对比』拖动滑块审片。',
    });
  },

  deleteSnapshot: (id) => {
    get().commitMutation('删除快照', (draft) => {
      draft.snapshots = draft.snapshots.filter((sn) => sn.id !== id);
    });
    if (get().compareSnapshotId === id) {
      set({ compareSnapshotId: null });
    }
  },

  undo: () => {
    const s = get();
    if (s.historyIndex <= 0) return;
    const nextIdx = s.historyIndex - 1;
    const entry = s.history[nextIdx];
    set({
      project: cloneProject(entry.project),
      selectedId: entry.selectedId,
      historyIndex: nextIdx,
      dirty: entry.id !== s.savedHistoryId,
      placementScore: null,
      showProof: false,
      statusMessage: msg('已撤销至：{0}', msg(entry.label)),
    });
    scheduleBackendSync(get);
  },

  redo: () => {
    const s = get();
    if (s.historyIndex >= s.history.length - 1) return;
    const nextIdx = s.historyIndex + 1;
    const entry = s.history[nextIdx];
    set({
      project: cloneProject(entry.project),
      selectedId: entry.selectedId,
      historyIndex: nextIdx,
      dirty: entry.id !== s.savedHistoryId,
      placementScore: null,
      showProof: false,
      statusMessage: msg('已重做：{0}', msg(entry.label)),
    });
    scheduleBackendSync(get);
  },

  jumpToHistory: (index) => {
    const s = get();
    if (index < 0 || index >= s.history.length) return;
    const entry = s.history[index];
    set({
      project: cloneProject(entry.project),
      selectedId: entry.selectedId,
      historyIndex: index,
      dirty: entry.id !== s.savedHistoryId,
      placementScore: null,
      showProof: false,
      statusMessage: msg('已跳转历史节点：{0}', msg(entry.label)),
    });
    scheduleBackendSync(get);
  },

  replaceLoadedSession: (project, meta, bundleDir, status, revision) => {
    const defaultCam = meta.preset_cameras['右前斜视'] || [30, 20, 0, 1, 0, 120];
    const selId = project.nodes.length ? project.nodes[project.nodes.length - 1].id : null;
    const initEntry: HistoryEntry = {
      id: uid('hist'),
      label: msg('载入 {0}', project.name),
      timestamp: new Date().toLocaleTimeString(),
      project: cloneProject(project),
      selectedId: selId,
    };
    set((prev) => ({
      project,
      vehicleMeta: meta,
      bundleDir,
      revision,
      geometryVersion: prev.geometryVersion + 1,
      selectedId: selId,
      selectedAssetId: null,
      history: [initEntry],
      historyIndex: 0,
      savedHistoryId: initEntry.id,
      dirty: false,
      showProof: false,
      showWhiteClay: false,
      activeUvSlot: 0,
      compareSnapshotId: null,
      pendingProposal: null,
      hoveredSurface: null,
      inspectedFaceInfo: null,
      eyedropperStats: null,
      placementScore: null,
      activeScope: '',
      comboDraft: null,
      draftPreviewIsolated: false,
      hoveredDraftMember: null,
      smartSelection: null,
      smartHoveredPlanId: null,
      smartSelectedPlanId: null,
      activeTool: 'select_transform',
      pendingNode: null,
      ghostCursorCanvas: null,
      camera: defaultCam,
      viewName: '右前斜视',
      statusMessage: status,
    }));
  },

  acceptProposal: async () => {
    const s = get();
    if (!s.pendingProposal || s.busy) return;
    set({ busy: true });
    try {
      const pid = s.pendingProposal.id;
      await flushWorkbenchSync();
      const res = await api.respondLiveProposal(pid, 'accept');
      const touched = s.pendingProposal.touched_nodes;
      const nextSel = touched.length ? touched[touched.length - 1] : s.selectedId;
      const entry: HistoryEntry = {
        id: uid('hist'),
        label: msg('接受 Agent 提议（{0} 步）', s.pendingProposal.operations.length),
        timestamp: new Date().toLocaleTimeString(),
        project: cloneProject(res.project),
        selectedId: nextSel,
      };
      const truncated = s.history.slice(0, s.historyIndex + 1).slice(-59);
      set({
        busy: false,
        project: res.project,
        revision: res.revision,
        selectedId: nextSel,
        pendingProposal: null,
        history: [...truncated, entry],
        historyIndex: truncated.length,
        dirty: true,
        placementScore: null,
        statusMessage: '已接受 Agent 批次提议（可通过 Ctrl+Z 单步完整撤回）。',
      });
    } catch (err) {
      set({ busy: false, statusMessage: msg('应用提议失败：{0}', diagnostic((err as Error).message)) });
    }
  },

  rejectProposal: async () => {
    const s = get();
    if (!s.pendingProposal) return;
    try {
      const res = await api.respondLiveProposal(s.pendingProposal.id, 'reject');
      set({
        pendingProposal: null,
        revision: res.revision,
        statusMessage: '已拒绝 Agent 提议，保留当前工程状态。',
      });
    } catch {
      set({ pendingProposal: null });
    }
  },
}));

import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  Camera,
  Check,
  CircleHelp,
  Columns2,
  Compass,
  Crosshair,
  Eye,
  FlipHorizontal2,
  FlipVertical2,
  FolderPlus,
  Grid,
  Layers,
  Magnet,
  Maximize2,
  MessageSquare,
  Pipette,
  RotateCcw,
  Sparkles,
  SplitSquareHorizontal,
  Sun,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import { diagnostic, localizeSmartPlan, msg, scopeLabel, translations } from '../i18n';
import { AgentDialog } from './AgentDialog';
import { findNodeInTree, flattenRenderStack, flushWorkbenchSync, useWorkbenchStore } from '../store/useWorkbenchStore';
import {
  buildClipMatrix,
  buildModelMatrix,
  cameraAxes,
  WebGL2Engine,
} from '../webgl/WebGL2Engine';

const PRESET_VIEWS = ['右前斜视', '右侧', '左侧', '车顶', '车首', '车尾', '左后斜视'];
const viewportButton = 'inline-flex shrink-0 items-center justify-center gap-1.5 rounded-md border border-transparent px-2 py-1 text-xs font-medium text-[#b8bcbd] enabled:hover:bg-[#303638] enabled:hover:text-white focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[#a4dfcf] aria-pressed:border-[#50796f] aria-pressed:bg-[#29403a] aria-pressed:text-[#c0eee3] aria-expanded:bg-[#29403a] aria-expanded:text-[#c0eee3] disabled:opacity-40';
const viewportSelect = 'min-w-0 max-w-full truncate rounded-md border border-[#414749] bg-[#1b1e20] px-2 py-1 text-xs text-[#e0e4e3] hover:border-[#697472] focus-visible:outline-2 focus-visible:outline-[#a4dfcf]';

export const StageViewport: React.FC = () => {
  const [agentOpen, setAgentOpen] = useState(false);
  const agentPrompt = useRef('');
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const engineRef = useRef<WebGL2Engine | null>(null);
  const rafRef = useRef<number | null>(null);
  const frameRef = useRef<() => void>(() => {});
  const loadedGeometry = useRef(0);
  const [reload, setReload] = useState(0);
  const [preview, setPreview] = useState<WebGL2Engine['frameStatus'] | 'model' | 'modelFailed'>('model');

  const state = useWorkbenchStore();
  const t = translations[state.language];
  const {
    project,
    vehicleMeta,
    geometryVersion,
    stageMode,
    showWhiteClay,
    showProof,
    proofVersion,
    activeUvSlot,
    wipePosition,
    compareSnapshotId,
    lightAngles,
    showGuides,
    snapEnabled,
    viewName,
    camera,
    activeScope,
    comboDraft,
    draftPreviewIsolated,
    hoveredDraftMember,
    smartSelection,
    smartHoveredPlanId,
    smartSelectedPlanId,
    activeTool,
    pendingNode,
    ghostCursorCanvas,
    selectedId,
    hoveredSurface,
    pendingProposal,
  } = state;

  useEffect(() => { agentPrompt.current = ''; }, [geometryVersion]);

  // Discard answers from a tool or project the user has already left.
  const pickSession = useRef(0);
  const multiPick = comboDraft !== null;
  useLayoutEffect(() => {
    pickSession.current++;
    if (useWorkbenchStore.getState().pendingScopePicks) useWorkbenchStore.setState({ pendingScopePicks: 0 });
  }, [geometryVersion, activeTool, multiPick, state.fileBusy]);

  const [canvasCssSize, setCanvasCssSize] = useState<[number, number]>([960, 640]);
  const [openPopover, setOpenPopover] = useState<'light' | 'help' | null>(null);
  const popoverRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!openPopover) return;
    const closeOutside = (event: PointerEvent) => {
      if (!popoverRef.current?.contains(event.target as Node)) setOpenPopover(null);
    };
    document.addEventListener('pointerdown', closeOutside, true);
    return () => document.removeEventListener('pointerdown', closeOutside, true);
  }, [openPopover]);

  const dragRef = useRef<{
    kind:
      | 'orbit'
      | 'pan'
      | 'move_layer'
      | 'scale_layer'
      | 'scale_w'
      | 'scale_h'
      | 'rotate_layer'
      | 'wipe'
      | 'guide';
    startX: number;
    startY: number;
    startCam: [number, number, number, number, number, number];
    layerId?: string;
    initX?: number;
    initY?: number;
    initW?: number;
    initH?: number;
    initAngle?: number;
    centerScreen?: [number, number];
    guideId?: string;
    mutated?: boolean;
  } | null>(null);

  // Initialize WebGL2 engine once
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    try {
      const eng = engineRef.current ?? new WebGL2Engine(canvas);
      eng.onResourceLoaded = requestRender;
      engineRef.current = eng;
      return () => {
        eng.onResourceLoaded = null;
        if (rafRef.current !== null) window.cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      };
    } catch (err) {
      setPreview('modelFailed');
      useWorkbenchStore.getState().setStatus(msg('WebGL2 启动失败：{0}', diagnostic((err as Error).message)));
    }
  }, [reload]);

  // Load geometry & templates when vehicle changes
  useEffect(() => {
    const eng = engineRef.current;
    if (!eng || !vehicleMeta || geometryVersion === 0) return;
    let active = true;
    loadedGeometry.current = 0;
    setPreview('model');
    useWorkbenchStore.getState().setBusy(true);
    eng
      .loadVehicleModel(vehicleMeta)
      .then(() => {
        if (!active) return;
        loadedGeometry.current = geometryVersion;
        useWorkbenchStore.getState().setBusy(false);
        requestRender();
      })
      .catch((err) => {
        if (!active) return;
        setPreview('modelFailed');
        useWorkbenchStore.getState().setBusy(false);
        useWorkbenchStore.getState().setStatus(msg('载具资源加载失败：{0}', diagnostic((err as Error).message)));
      });
    return () => { active = false; };
  }, [geometryVersion, vehicleMeta, reload]);

  // Resize observer
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      const cr = entries[0]?.contentRect;
      if (cr && cr.width > 8 && cr.height > 8) {
        setCanvasCssSize([Math.round(cr.width), Math.round(cr.height)]);
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const activeSmartPlan = useMemo(() => {
    if (!smartSelection?.plans?.length) return null;
    return (
      smartSelection.plans.find((p) => p.id === smartSelectedPlanId) ||
      smartSelection.plans[0] ||
      null
    );
  }, [smartSelection, smartSelectedPlanId]);

  const previewSmartPlan = useMemo(() => {
    if (!smartSelection?.plans?.length) return null;
    const targetId = smartHoveredPlanId || smartSelectedPlanId;
    return (
      smartSelection.plans.find((p) => p.id === targetId) ||
      smartSelection.plans[0] ||
      null
    );
  }, [smartSelection, smartHoveredPlanId, smartSelectedPlanId]);

  // Texture callbacks can outlive both the render that scheduled them and its project.
  function requestRender() {
    if (rafRef.current !== null) return;
    rafRef.current = window.requestAnimationFrame(() => {
      rafRef.current = null;
      frameRef.current();
    });
  }

  // Gentle shimmer loop only while purple-blue smart selection highlight is visible
  useEffect(() => {
    if (activeTool !== 'agent_pick') return;
    const hasSmartGlow = Boolean(previewSmartPlan || (Array.isArray(activeScope) ? activeScope.length : activeScope));
    if (!hasSmartGlow) return;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    let alive = true;
    let id = 0;
    const tick = () => {
      if (!alive) return;
      requestRender();
      id = window.requestAnimationFrame(tick);
    };
    id = window.requestAnimationFrame(tick);
    return () => {
      alive = false;
      window.cancelAnimationFrame(id);
    };
  }, [activeTool, previewSmartPlan, activeScope]);

  const computeRenderHighlight = (): {
    effectiveActiveScope: string | string[];
    effectiveBlockPickMode: -1 | 0 | 1;
    highlightScope: string | string[] | null;
    highlightStyle: 0 | 1 | 2 | 3;
    hoverStyle: 0 | 1;
  } => {
    const isolatingDraft = Boolean(draftPreviewIsolated && comboDraft && comboDraft.length > 0);
    const effectiveActiveScope = isolatingDraft ? comboDraft! : activeScope;
    const effectiveBlockPickMode: -1 | 0 | 1 = isolatingDraft
      ? -1
      : activeTool === 'pick_panel' || activeTool === 'agent_pick'
      ? 0
      : activeTool === 'pick_island'
      ? 1
      : -1;
    const hoverStyle: 0 | 1 = activeTool === 'agent_pick' ? 1 : 0;

    if (activeTool === 'agent_pick') {
      if (previewSmartPlan) {
        return {
          effectiveActiveScope,
          effectiveBlockPickMode,
          highlightScope: previewSmartPlan.scope,
          highlightStyle: 2,
          hoverStyle,
        };
      }
      const hasScope = Array.isArray(activeScope) ? activeScope.length > 0 : Boolean(activeScope);
      if (hasScope) {
        return {
          effectiveActiveScope,
          effectiveBlockPickMode,
          highlightScope: activeScope,
          highlightStyle: 2,
          hoverStyle,
        };
      }
    }

    if (hoveredDraftMember) {
      return {
        effectiveActiveScope,
        effectiveBlockPickMode,
        highlightScope: hoveredDraftMember,
        highlightStyle: 2,
        hoverStyle,
      };
    }

    if (comboDraft && comboDraft.length > 0 && !isolatingDraft) {
      return {
        effectiveActiveScope,
        effectiveBlockPickMode,
        highlightScope: comboDraft,
        highlightStyle: 1,
        hoverStyle,
      };
    }

    const hasScope = Array.isArray(activeScope) ? activeScope.length > 0 : Boolean(activeScope);
    if ((activeTool === 'pick_panel' || activeTool === 'pick_island') && comboDraft === null && hasScope) {
      return {
        effectiveActiveScope,
        effectiveBlockPickMode,
        highlightScope: activeScope,
        highlightStyle: 1,
        hoverStyle,
      };
    }

    return {
      effectiveActiveScope,
      effectiveBlockPickMode,
      highlightScope: null,
      highlightStyle: 0,
      hoverStyle,
    };
  };

  const drawFrame = () => {
    const eng = engineRef.current;
    const canvas = canvasRef.current;
    if (!eng || !canvas || !project || !vehicleMeta || loadedGeometry.current !== geometryVersion) return;
    eng.beginFrame(proofVersion);

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const fbW = Math.max(4, Math.round(canvasCssSize[0] * dpr));
    const fbH = Math.max(4, Math.round(canvasCssSize[1] * dpr));
    if (canvas.width !== fbW || canvas.height !== fbH) {
      canvas.width = fbW;
      canvas.height = fbH;
    }

    const activeProject = pendingProposal?.preview_project || project;
    const {
      effectiveActiveScope,
      effectiveBlockPickMode: blockPickMode,
      highlightScope,
      highlightStyle,
      hoverStyle,
    } = computeRenderHighlight();
    const timeSec = performance.now() * 0.001;
    const hov: [number, number] = hoveredSurface
      ? [hoveredSurface.panelId, hoveredSurface.islandId]
      : [-1, -1];

    if (stageMode === 'split_3d_uv') {
      const halfW = Math.floor(fbW / 2);
      // Left half: 3D view
      eng.renderScene({
        viewportRect: [0, 0, halfW, fbH],
        meta: vehicleMeta,
        project: activeProject,
        camera,
        activeScope: effectiveActiveScope,
        comboDraft,
        proposalMembers: pendingProposal?.highlight_members,
        highlightScope,
        highlightStyle,
        hoverStyle,
        timeSec,
        showWhiteClay,
        showProof,
        blockPickMode,
        pendingNode,
        ghostCursor: ghostCursorCanvas,
        selectedNodeId: selectedId,
        hoveredBlock: hov,
        lightAngles,
      });
      // Right half: 2D UV view
      eng.renderScene({
        viewportRect: [halfW, 0, fbW - halfW, fbH],
        meta: vehicleMeta,
        project: activeProject,
        camera,
        activeScope: effectiveActiveScope,
        comboDraft,
        proposalMembers: pendingProposal?.highlight_members,
        highlightScope,
        highlightStyle,
        hoverStyle,
        timeSec,
        showWhiteClay: false,
        showProof,
        blockPickMode,
        pendingNode,
        ghostCursor: ghostCursorCanvas,
        selectedNodeId: selectedId,
        hoveredBlock: hov,
        lightAngles,
        uvMode: { slot: activeUvSlot },
      });
    } else if (stageMode === 'wipe_compare') {
      const splitPx = Math.round(fbW * wipePosition);
      const snap = project.snapshots.find((sn) => sn.id === compareSnapshotId);
      const leftNodes = snap ? snap.nodes : [];
      eng.renderScene({
        viewportRect: [0, 0, splitPx, fbH],
        meta: vehicleMeta,
        project: activeProject,
        overrideNodes: leftNodes,
        camera,
        activeScope: effectiveActiveScope,
        comboDraft: null,
        showWhiteClay,
        showProof: false,
        blockPickMode: -1,
        pendingNode: null,
        ghostCursor: null,
        selectedNodeId: null,
        hoveredBlock: hov,
        lightAngles,
      });
      eng.renderScene({
        viewportRect: [splitPx, 0, fbW - splitPx, fbH],
        meta: vehicleMeta,
        project: activeProject,
        camera,
        activeScope: effectiveActiveScope,
        comboDraft,
        proposalMembers: pendingProposal?.highlight_members,
        highlightScope,
        highlightStyle,
        hoverStyle,
        timeSec,
        showWhiteClay,
        showProof,
        blockPickMode,
        pendingNode,
        ghostCursor: ghostCursorCanvas,
        selectedNodeId: selectedId,
        hoveredBlock: hov,
        lightAngles,
      });
    } else {
      eng.renderScene({
        viewportRect: [0, 0, fbW, fbH],
        meta: vehicleMeta,
        project: activeProject,
        camera,
        activeScope: effectiveActiveScope,
        comboDraft,
        proposalMembers: pendingProposal?.highlight_members,
        highlightScope,
        highlightStyle,
        hoverStyle,
        timeSec,
        showWhiteClay,
        showProof,
        blockPickMode,
        pendingNode,
        ghostCursor: ghostCursorCanvas,
        selectedNodeId: selectedId,
        hoveredBlock: hov,
        lightAngles,
      });
    }
    if (preview !== eng.frameStatus) setPreview(eng.frameStatus);
  };

  useLayoutEffect(() => {
    frameRef.current = drawFrame;
    requestRender();
  });

  // Compute screen-space Transform Gizmo box for the selected projected layer when viewing in 3D
  const selectedProjected = useMemo(() => {
    if (!project || !selectedId || !vehicleMeta || stageMode === 'wipe_compare') return null;
    const found = findNodeInTree(project.nodes, selectedId);
    if (!found) return null;
    const n = found.node;
    if (n.kind === 'folder' || n.kind === 'fill_recolor' || n.locked || !n.visible) return null;

    // Only show interactive 2D gizmo box when current camera yaw/pitch is close to the layer's projection camera
    const lCam = n.camera || vehicleMeta.preset_cameras[n.view || '右侧'] || camera;
    const yawDiff = Math.abs((((camera[0] - lCam[0]) % 360) + 540) % 360 - 180);
    const pitchDiff = Math.abs(camera[1] - lCam[1]);
    const paneW = stageMode === 'split_3d_uv' ? canvasCssSize[0] * 0.5 : canvasCssSize[0];
    const paneH = canvasCssSize[1];
    const fit = Math.min(paneW / 1600, paneH / 960);

    // Map layer (x, y) from layer's camera to world approximation or direct canvas when aligned
    const isAligned =
      yawDiff < 1.5 &&
      pitchDiff < 1.5 &&
      Math.hypot(camera[2] - lCam[2], camera[3] - lCam[3], camera[4] - lCam[4]) < 0.05 &&
      Math.abs(camera[5] - lCam[5]) / Math.max(1, lCam[5]) < 0.05;

    if (!isAligned) return { node: n, aligned: false, cx: 0, cy: 0, w: 0, h: 0, angle: 0 };

    const sx = (paneW - 1600 * fit) * 0.5 + (n.x ?? 800) * fit;
    const sy = (paneH - 960 * fit) * 0.5 + (n.y ?? 480) * fit;
    let aspect = 1;
    if (n.asset_id && project.assets[n.asset_id]) {
      const a = project.assets[n.asset_id];
      aspect = a.height / Math.max(1, a.width);
    } else if (n.shape_spec) {
      aspect = n.shape_spec.canvas_size[1] / Math.max(1, n.shape_spec.canvas_size[0]);
    } else if (n.text_spec) {
      aspect = n.text_spec.vertical ? 2.4 : 0.36;
    }
    const rawW = n.width ?? 200;
    const rawH = n.height ?? Math.max(16, Math.round(rawW * aspect));
    return {
      node: n,
      aligned: true,
      cx: sx,
      cy: sy,
      w: rawW * fit,
      h: rawH * fit,
      fit,
      rawW,
      rawH,
      angle: -(n.angle ?? 0),
    };
  }, [project, selectedId, vehicleMeta, camera, canvasCssSize, stageMode]);

  const snapCanvasCoord = (x: number, y: number): [number, number] => {
    if (!snapEnabled || !project) return [Math.round(x), Math.round(y)];
    let sx = x;
    let sy = y;
    const threshold = 10;
    if (Math.abs(sx - 800) < threshold) sx = 800;
    if (Math.abs(sy - 480) < threshold) sy = 480;
    for (const g of project.guides) {
      if (g.axis === 'v' && g.position !== undefined && Math.abs(sx - g.position) < threshold) {
        sx = g.position;
      }
      if (g.axis === 'h' && g.position !== undefined && Math.abs(sy - g.position) < threshold) {
        sy = g.position;
      }
    }
    return [Math.round(sx), Math.round(sy)];
  };

  const pickInActivePane = (clientX: number, clientY: number) => {
    const eng = engineRef.current;
    const canvas = canvasRef.current;
    if (!eng || !canvas || !vehicleMeta || loadedGeometry.current !== geometryVersion) return null;
    const rect = canvas.getBoundingClientRect();
    const cssX = clientX - rect.left;
    const cssY = clientY - rect.top;
    const dpr = canvas.width / Math.max(1, rect.width);

    if (stageMode === 'split_3d_uv') {
      const halfCss = rect.width * 0.5;
      const isRightUv = cssX >= halfCss;
      // Re-render target pane into G-buffer for accurate readPixels pick
      const paneW = Math.floor(canvas.width / 2);
      const { effectiveActiveScope, effectiveBlockPickMode } = computeRenderHighlight();
      eng.renderScene({
        viewportRect: isRightUv ? [paneW, 0, canvas.width - paneW, canvas.height] : [0, 0, paneW, canvas.height],
        meta: vehicleMeta,
        project: pendingProposal?.preview_project || project!,
        camera,
        activeScope: effectiveActiveScope,
        comboDraft,
        showWhiteClay,
        showProof,
        blockPickMode: effectiveBlockPickMode,
        pendingNode,
        ghostCursor: ghostCursorCanvas,
        selectedNodeId: selectedId,
        hoveredBlock: [-1, -1],
        lightAngles,
        uvMode: isRightUv ? { slot: activeUvSlot } : undefined,
      });
      const localX = (isRightUv ? cssX - halfCss : cssX) * dpr;
      const hit = eng.pickAtFboPixel(localX, cssY * dpr);
      requestRender();
      return hit;
    }

    return eng.pickAtFboPixel(cssX * dpr, cssY * dpr);
  };

  const handlePointerDown = async (e: React.PointerEvent<HTMLDivElement>) => {
    if (!project || !vehicleMeta) return;
    const rect = e.currentTarget.getBoundingClientRect();

    // Right button -> Orbit, Middle button (or Alt+Left) -> Pan
    if (e.button === 2 || (e.button === 0 && e.altKey)) {
      e.currentTarget.setPointerCapture(e.pointerId);
      dragRef.current = {
        kind: 'orbit',
        startX: e.clientX,
        startY: e.clientY,
        startCam: [...camera],
      };
      return;
    }
    if (e.button === 1) {
      e.currentTarget.setPointerCapture(e.pointerId);
      dragRef.current = {
        kind: 'pan',
        startX: e.clientX,
        startY: e.clientY,
        startCam: [...camera],
      };
      return;
    }
    if (e.button !== 0) return;

    const hit = pickInActivePane(e.clientX, e.clientY);

    // 1. Place Pending Layer
    if (activeTool === 'place_pending' && pendingNode) {
      if (!hit) {
        state.setStatus('请单击模型上的可涂装甲表面进行放置。');
        return;
      }
      const modelMat = buildModelMatrix(camera, false, vehicleMeta.midline);
      const wx = hit.world[0],
        wy = hit.world[1],
        wz = hit.world[2];
      const cx = modelMat[0] * wx + modelMat[4] * wy + modelMat[8] * wz + modelMat[12];
      const cy = modelMat[1] * wx + modelMat[5] * wy + modelMat[9] * wz + modelMat[13];
      const [snappedX, snappedY] = snapCanvasCoord(cx, cy);
      const placed: typeof pendingNode = {
        ...pendingNode,
        view: viewName,
        camera: [...camera],
        scope: activeScope || '',
        x: snappedX,
        y: snappedY,
      };
      state.commitMutation(msg('放置「{0}」', placed.name), (draft) => {
        const sel = selectedId ? findNodeInTree(draft.nodes, selectedId) : null;
        if (sel && sel.node.kind === 'folder') {
          sel.node.children = sel.node.children || [];
          sel.node.children.push(placed);
        } else if (sel && sel.parent && sel.parent.children) {
          sel.parent.children.push(placed);
        } else {
          draft.nodes.push(placed);
        }
        return placed.id;
      });
      useWorkbenchStore.setState({
        activeTool: 'select_transform',
        pendingNode: null,
        ghostCursorCanvas: null,
        statusMessage: msg('已放置「{0}」。可直接拖拽调整位置或使用控制框缩放旋转。', placed.name),
      });
      return;
    }

    // 2. Smart Select ("智能选件") -> compute multi-scheme topology recommendations
    const session = pickSession.current;
    const stillPicking = () => session === pickSession.current;
    if (activeTool === 'agent_pick') {
      if (!hit) return;
      try {
        const smart = await api.smartSelectFace(hit.face);
        if (!stillPicking()) return;
        if (!smart.paintable) {
          state.setStatus(msg('网格「{0}」为不可涂装附件（如履带/外挂玻璃）。', smart.mesh));
          return;
        }
        if (smart.slot !== undefined) {
          state.setActiveUvSlot(smart.slot);
        }
        const topPlan = smart.plans[0];
        useWorkbenchStore.setState({
          inspectedFaceInfo: smart as unknown as Record<string, unknown>,
          smartSelection: smart,
          smartHoveredPlanId: null,
          smartSelectedPlanId: topPlan?.id ?? null,
          activeScope: topPlan ? topPlan.scope : smart.panel_scope || '',
          statusMessage: msg(
            '智能选件已为「{0} · {1}」生成 {2} 套方案，悬停卡片可实时紫蓝预览。',
            smart.part || '',
            smart.mesh,
            smart.plans.length
          ),
        });
        await flushWorkbenchSync();
      } catch (err) {
        if (stillPicking()) state.setStatus(diagnostic((err as Error).message));
      }
      return;
    }

    // 2b. Pick Panel / UV Island
    if (activeTool === 'pick_panel' || activeTool === 'pick_island') {
      if (!hit) return;
      useWorkbenchStore.setState(s => ({ pendingScopePicks: s.pendingScopePicks + 1 }));
      try {
        const info = await api.inspectFace(hit.face);
        if (!stillPicking()) return;
        useWorkbenchStore.setState({ inspectedFaceInfo: info });
        if (!info.paintable) {
          state.setStatus(msg('网格「{0}」为不可涂装附件（如履带/外挂玻璃）。', info.mesh));
          return;
        }
        if (info.slot !== undefined) {
          state.setActiveUvSlot(info.slot);
        }
        const scopeStr = activeTool === 'pick_island' ? info.island_scope! : info.panel_scope!;
        if (comboDraft !== null) {
          state.toggleComboMember(scopeStr);
        } else {
          useWorkbenchStore.setState({
            activeScope: scopeStr,
            activeTool: 'select_transform',
            statusMessage: msg(
              '已选中 {0}（相邻面板 {1} 个{2}）',
              scopeLabel(scopeStr),
              info.adjacent_count,
              info.mirror_panel ? msg(' · 具备对称配对块') : ''
            ),
          });
          await flushWorkbenchSync();
        }
      } catch (err) {
        if (stillPicking()) state.setStatus(diagnostic((err as Error).message));
      } finally {
        if (stillPicking()) useWorkbenchStore.setState(s => ({ pendingScopePicks: s.pendingScopePicks - 1 }));
      }
      return;
    }

    // 3. Eyedropper Color Pick (works in both 3D & 2D UV panes!)
    if (activeTool === 'eyedropper') {
      if (!hit) return;
      try {
        const info = await api.inspectFace(hit.face);
        if (!stillPicking() || !info.paintable || !info.part) return;
        const found = selectedId ? findNodeInTree(project.nodes, selectedId) : null;
        const tol = found?.node.color_spec?.tolerance ?? 12;
        const scopeChain = found?.node.scope ? [found.node.scope] : activeScope ? [activeScope] : [];
        const res = await api.eyedropperSample({
          part: info.part,
          u: hit.uv[0],
          v: hit.uv[1],
          scope_chain: scopeChain,
          tolerance: tol,
        });
        if (!stillPicking() || useWorkbenchStore.getState().selectedId !== selectedId) return;
        if (res.sampled && found && found.node.kind === 'fill_recolor' && found.node.color_spec) {
          state.commitMutation(msg('吸管取样 {0}', res.sampled.hex), (draft) => {
            const target = findNodeInTree(draft.nodes, found.node.id);
            if (target && target.node.color_spec) {
              target.node.color_spec.sample_color = res.sampled!.hex;
              target.node.color_spec.mode = 'eyedropper';
            }
          });
        }
        useWorkbenchStore.setState({
          eyedropperStats: res.stats,
          activeTool: 'select_transform',
          statusMessage: msg('吸管已取样 {0}：当前容差命中 {1} / {2} 可写纹素。', res.stats.sample_color, res.stats.matched_texels.toLocaleString(), res.stats.writable_texels.toLocaleString()),
        });
      } catch (err) {
        if (stillPicking()) state.setStatus(msg('取样失败：{0}', diagnostic((err as Error).message)));
      }
      return;
    }

    // 4. Direct 3D surface drag of selected unlocked projected layer (even from oblique camera!)
    if (hit && selectedId) {
      const found = findNodeInTree(project.nodes, selectedId);
      if (found && !found.node.locked && found.node.kind !== 'folder' && found.node.kind !== 'fill_recolor') {
        const lCam = found.node.camera || vehicleMeta.preset_cameras[found.node.view || '右侧'] || camera;
        const lMat = buildModelMatrix(lCam, false, vehicleMeta.midline);
        const wx = hit.world[0],
          wy = hit.world[1],
          wz = hit.world[2];
        const projX = lMat[0] * wx + lMat[4] * wy + lMat[8] * wz + lMat[12];
        const projY = lMat[1] * wx + lMat[5] * wy + lMat[9] * wz + lMat[13];
        e.currentTarget.setPointerCapture(e.pointerId);
        dragRef.current = {
          kind: 'move_layer',
          startX: projX,
          startY: projY,
          startCam: lCam,
          layerId: found.node.id,
          initX: found.node.x ?? 800,
          initY: found.node.y ?? 480,
          mutated: false,
        };
      }
    }
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (drag) {
      const dx = e.clientX - drag.startX;
      const dy = e.clientY - drag.startY;

      if (drag.kind === 'orbit') {
        const [yaw, pitch, cx, cy, cz, scale] = drag.startCam;
        const nextYaw = (((yaw - dx * 0.36 + 180) % 360) + 360) % 360 - 180;
        const nextPitch = Math.max(-89, Math.min(89, pitch + dy * 0.36));
        state.setCamera([nextYaw, nextPitch, cx, cy, cz, scale], '自由轨道');
        return;
      }

      if (drag.kind === 'pan') {
        const [yaw, pitch, cx, cy, cz, scale] = drag.startCam;
        const fit = Math.min(canvasCssSize[0] / 1600, canvasCssSize[1] / 960);
        const [right, up] = cameraAxes(yaw, pitch);
        const factor = 1 / Math.max(1e-4, scale * fit);
        state.setCamera(
          [
            yaw,
            pitch,
            cx - (dx * right[0] + dy * up[0]) * factor,
            cy - (dx * right[1] + dy * up[1]) * factor,
            cz - (dx * right[2] + dy * up[2]) * factor,
            scale,
          ],
          '自由轨道'
        );
        return;
      }

      if (drag.kind === 'wipe') {
        const rect = containerRef.current?.getBoundingClientRect();
        if (rect) {
          state.setWipePosition((e.clientX - rect.left) / Math.max(1, rect.width));
        }
        return;
      }

      if (drag.kind === 'guide' && drag.guideId) {
        const rect = containerRef.current?.getBoundingClientRect();
        if (rect && project) {
          const g = project.guides.find((item) => item.id === drag.guideId);
          const paneW = stageMode === 'split_3d_uv' ? rect.width * 0.5 : rect.width;
          const fit = Math.min(paneW / 1600, rect.height / 960);
          if (g?.axis === 'v') {
            const cPos = (e.clientX - rect.left - (paneW - 1600 * fit) * 0.5) / fit;
            state.updateGuide(drag.guideId, Math.max(0, Math.min(1600, cPos)));
          } else if (g?.axis === 'h') {
            const cPos = (e.clientY - rect.top - (rect.height - 960 * fit) * 0.5) / fit;
            state.updateGuide(drag.guideId, Math.max(0, Math.min(960, cPos)));
          }
        }
        return;
      }

      if (drag.kind === 'move_layer' && drag.layerId && vehicleMeta) {
        const hit = pickInActivePane(e.clientX, e.clientY);
        if (hit) {
          const lMat = buildModelMatrix(drag.startCam, false, vehicleMeta.midline);
          const projX = lMat[0] * hit.world[0] + lMat[4] * hit.world[1] + lMat[8] * hit.world[2] + lMat[12];
          const projY = lMat[1] * hit.world[0] + lMat[5] * hit.world[1] + lMat[9] * hit.world[2] + lMat[13];
          const [nx, ny] = snapCanvasCoord(
            (drag.initX ?? 800) + (projX - drag.startX),
            (drag.initY ?? 480) + (projY - drag.startY)
          );
          state.updateNodeSilent(drag.layerId, { x: nx, y: ny });
          drag.mutated = true;
        }
        return;
      }

      if (
        (drag.kind === 'scale_layer' || drag.kind === 'scale_w' || drag.kind === 'scale_h') &&
        drag.layerId &&
        selectedProjected?.fit
      ) {
        const scaleDeltaX = (dx / selectedProjected.fit) * 2;
        const scaleDeltaY = (dy / selectedProjected.fit) * 2;
        if (drag.kind === 'scale_layer') {
          const nextW = Math.max(12, Math.min(4800, Math.round((drag.initW ?? 200) + scaleDeltaX)));
          state.updateNodeSilent(drag.layerId, { width: nextW });
        } else if (drag.kind === 'scale_w') {
          const nextW = Math.max(12, Math.min(4800, Math.round((drag.initW ?? 200) + scaleDeltaX)));
          state.updateNodeSilent(drag.layerId, { width: nextW, height: drag.initH ?? 200 });
        } else {
          const nextH = Math.max(12, Math.min(4800, Math.round((drag.initH ?? 200) + scaleDeltaY)));
          state.updateNodeSilent(drag.layerId, { width: drag.initW ?? 200, height: nextH });
        }
        drag.mutated = true;
        return;
      }

      if (drag.kind === 'rotate_layer' && drag.layerId && drag.centerScreen) {
        const [cx, cy] = drag.centerScreen;
        const a0 = Math.atan2(drag.startY - cy, drag.startX - cx);
        const a1 = Math.atan2(e.clientY - cy, e.clientX - cx);
        const degDelta = -((a1 - a0) * 180) / Math.PI;
        let nextAngle = (((drag.initAngle ?? 0) + degDelta) % 360 + 360) % 360;
        if (e.shiftKey) nextAngle = Math.round(nextAngle / 15) * 15;
        state.updateNodeSilent(drag.layerId, { angle: Math.round(nextAngle * 10) / 10 });
        drag.mutated = true;
        return;
      }
      return;
    }

    // Hover tracking: Ghost Preview or 3D <-> UV bidirectional highlight
    if (activeTool === 'place_pending' && pendingNode && vehicleMeta) {
      const hit = pickInActivePane(e.clientX, e.clientY);
      if (hit) {
        const modelMat = buildModelMatrix(camera, false, vehicleMeta.midline);
        const cx = modelMat[0] * hit.world[0] + modelMat[4] * hit.world[1] + modelMat[8] * hit.world[2] + modelMat[12];
        const cy = modelMat[1] * hit.world[0] + modelMat[5] * hit.world[1] + modelMat[9] * hit.world[2] + modelMat[13];
        state.setGhostCursor(snapCanvasCoord(cx, cy));
      } else {
        state.setGhostCursor(null);
      }
      return;
    }

    if (
      stageMode === 'split_3d_uv' ||
      activeTool === 'pick_panel' ||
      activeTool === 'pick_island' ||
      activeTool === 'agent_pick' ||
      activeTool === 'eyedropper'
    ) {
      const hit = pickInActivePane(e.clientX, e.clientY);
      state.setHoveredSurface(hit);
    }
  };

  const handlePointerUp = () => {
    const drag = dragRef.current;
    if (drag?.mutated) {
      state.checkpointHistory(
        drag.kind === 'move_layer'
          ? '移动图层位置'
          : drag.kind === 'rotate_layer'
          ? '旋转图层'
          : '缩放图层尺寸'
      );
    }
    dragRef.current = null;
  };

  const handleWheel = (e: React.WheelEvent<HTMLDivElement>) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.1 : 1 / 1.1;

    if ((e.shiftKey || e.ctrlKey) && selectedId && project) {
      const found = findNodeInTree(project.nodes, selectedId);
      if (found && !found.node.locked && found.node.kind !== 'folder' && found.node.kind !== 'fill_recolor') {
        if (e.ctrlKey) {
          const nextAng = (((found.node.angle ?? 0) + (e.deltaY < 0 ? 5 : -5)) % 360 + 360) % 360;
          state.commitMutation('滚轮旋转图层', (draft) => {
            const t = findNodeInTree(draft.nodes, selectedId);
            if (t) t.node.angle = nextAng;
          });
        } else {
          const nextW = Math.max(12, Math.min(4800, Math.round((found.node.width ?? 200) * factor)));
          state.commitMutation('滚轮缩放图层', (draft) => {
            const t = findNodeInTree(draft.nodes, selectedId);
            if (t) t.node.width = nextW;
          });
        }
        return;
      }
    }

    const baseScale = vehicleMeta?.preset_cameras['右前斜视']?.[5] || 100;
    const nextScale = Math.max(baseScale / 10, Math.min(baseScale * 40, camera[5] * factor));
    state.setCamera([camera[0], camera[1], camera[2], camera[3], camera[4], nextScale], '自由轨道');
  };

  // Screen-space guide positions
  const paneW = stageMode === 'split_3d_uv' ? canvasCssSize[0] * 0.5 : canvasCssSize[0];
  const paneH = canvasCssSize[1];
  const stageFit = Math.min(paneW / 1600, paneH / 960);
  const canExit = activeTool !== 'select_transform' || comboDraft !== null || Boolean(state.selectedAssetId);
  const exitLabel = activeTool === 'select_transform' && comboDraft === null ? t('取消素材选择') : t('退出当前工具');
  const showTransform = Boolean(selectedProjected) && activeTool === 'select_transform' && !showProof;
  const showScope = Boolean(Array.isArray(activeScope) ? activeScope.length : activeScope);
  const activeHover =
    stageMode === 'split_3d_uv' ||
    ['pick_panel', 'pick_island', 'agent_pick', 'eyedropper'].includes(activeTool);
  const draftCount = comboDraft ? t('（组合草稿 {0} 块）', comboDraft.length) : '';
  const toolLabel = {
    place_pending: t('待放置预览 · {0}', pendingNode?.name ?? t('贴花')),
    eyedropper: t('吸管取样 · 点击装甲或 UV'),
    pick_panel: draftPreviewIsolated
      ? t('多选隔离预览 · 已选 {0} 块', comboDraft?.length ?? 0)
      : t('选取表面面板{0}', draftCount),
    pick_island: draftPreviewIsolated
      ? t('多选隔离预览 · 已选 {0} 块', comboDraft?.length ?? 0)
      : t('选取 UV 岛{0}', draftCount),
    agent_pick: smartSelection?.plans?.length
      ? t('智能选件 · 已生成 {0} 套方案（悬停预览 · 点击模型可重选）', smartSelection.plans.length)
      : t('智能选件 · 点击模型自动推荐对称/同向/延展方案'),
    select_transform: comboDraft ? t('组合草稿 · {0} 块', comboDraft.length)
      : showProof ? t('回读导出 TGA 校样中')
      : state.selectedAssetId ? t('已选素材 · {0}', project?.assets[state.selectedAssetId]?.name || t('工程素材'))
      : showScope ? t('局部范围 · {0}', Array.isArray(activeScope) ? t('组合({0}块)', activeScope.length) : scopeLabel(activeScope))
      : '',
  }[activeTool];

  return (
    <div className="@container/viewport flex-1 flex flex-col min-w-0 bg-[#1c2328] relative overflow-hidden">
      <div
        className="viewport-toolbar relative z-20 flex min-h-10 shrink-0 flex-wrap items-center justify-between gap-x-2 gap-y-1 border-b border-[#363b3c] bg-[#202425] px-2 py-1.5 text-xs"
        role="group"
        aria-label={t('视口工具栏')}
        onKeyDown={(e) => {
          if (e.key === 'Escape' && openPopover) {
            e.preventDefault();
            e.stopPropagation();
            popoverRef.current?.querySelector('button')?.focus();
            setOpenPopover(null);
          }
        }}
      >
        <div className="flex max-w-full flex-wrap items-center gap-1">
          <Compass aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-[#96aaa4]" />
          <select
            aria-label={t('视角')}
            title={t('水平 {0}° · 俯仰 {1}°', camera[0].toFixed(0), camera[1].toFixed(0))}
            value={PRESET_VIEWS.includes(viewName) ? viewName : '自由轨道'}
            onChange={(e) => {
              if (e.target.value !== '自由轨道') state.selectPresetView(e.target.value);
            }}
            className={viewportSelect}
          >
            {PRESET_VIEWS.map((v) => (
              <option key={v} value={v}>
                {t('视角 · {0}', t(v))}
              </option>
            ))}
            <option value="自由轨道">{t('视角 · 自由轨道')}</option>
          </select>

          <button
            onClick={() => state.setActiveScope('')}
            className={viewportButton}
            aria-pressed={!showScope}
            title={t('显示整车所有部件')}
          >
            {t('整车总装')}
          </button>

          <button
            type="button"
            className={viewportButton}
            aria-label={t('返回所选图层的投影机位')}
            title={selectedProjected ? t('返回「{0}」的投影机位', selectedProjected.node.name) : t('选择可变换的贴花图层以返回其投影机位')}
            disabled={!showTransform || selectedProjected?.aligned}
            onClick={() => selectedProjected && state.locateNodeCamera(selectedProjected.node.id)}
          >
            <RotateCcw className="h-3.5 w-3.5" />
          </button>

          <div role="group" aria-label={t('视口布局')} className="flex max-w-full flex-wrap rounded-md border border-[#343a3a] bg-[#191c1d] p-0.5">
            <button
              onClick={() => state.setStageMode('single_3d')}
              className={viewportButton}
              aria-label={t('单 3D')}
              aria-pressed={stageMode === 'single_3d'}
              title={t('单 3D 视图')}
            >
              <Maximize2 className="w-3 h-3" /> 3D
            </button>
            <button
              onClick={() => state.setStageMode('split_3d_uv')}
              className={viewportButton}
              aria-label={t('3D↔UV 双联')}
              aria-pressed={stageMode === 'split_3d_uv'}
              title={t('左 3D 车模 + 右 2D 贴图展开双向点选核对')}
            >
              <Columns2 className="w-3 h-3" /> <span>3D↔UV<span className="@max-[38rem]/viewport:hidden"> {t('双联')}</span></span>
            </button>
            <button
              onClick={() => state.setStageMode('wipe_compare')}
              className={viewportButton}
              aria-label={t('A/B 对比')}
              aria-pressed={stageMode === 'wipe_compare'}
              title={t('快照版本 A/B 同步对比审片')}
            >
              <SplitSquareHorizontal className="w-3 h-3" /> <span>A/B<span className="@max-[38rem]/viewport:hidden"> {t('对比')}</span></span>
            </button>
          </div>

          {stageMode === 'split_3d_uv' && vehicleMeta && (
            <select
              aria-label={t('UV 贴图')}
              value={activeUvSlot}
              onChange={(e) => state.setActiveUvSlot(Number(e.target.value))}
              className={viewportSelect}
            >
              {vehicleMeta.parts.map((p) => (
                <option key={p.slot} value={p.slot}>
                  UV: {p.name} ({p.width}×{p.height})
                </option>
              ))}
            </select>
          )}

          {stageMode === 'wipe_compare' && project && (
            <select
              aria-label={t('对比快照')}
              value={compareSnapshotId || ''}
              onChange={(e) => state.setCompareSnapshotId(e.target.value || null)}
              className={viewportSelect}
            >
              <option value="">{t('左屏：原车无图层底漆')}</option>
              {project.snapshots.map((sn) => (
                <option key={sn.id} value={sn.id}>
                  {t('左屏：{0}', sn.name)}
                </option>
              ))}
            </select>
          )}
        </div>

        {/* Right Canvas Controls */}
        <div className="flex max-w-full flex-wrap items-center gap-1">
          <button
            onClick={() => state.setShowWhiteClay(!showWhiteClay)}
            className={viewportButton}
            aria-pressed={showWhiteClay}
            title={t('在『真实底图所见即所得』与『纯白素模辅助观察』之间一键切换')}
          >
            <Eye className="w-3.5 h-3.5" /> {showWhiteClay ? t('纯白素模') : t('真实底图')}
          </button>

          <button
            onClick={() => state.setShowProof(!showProof)}
            className={viewportButton}
            disabled={state.busy && !showProof}
            aria-pressed={showProof}
            aria-label={showProof ? t('退出回贴') : t('烘焙回读校样')}
            title={t('GPU 烘焙并回读实际 TGA 贴图检查接缝与分辨率')}
          >
            <Camera className="w-3.5 h-3.5" /> {showProof ? t('退出回贴') : <span><span className="@max-[38rem]/viewport:hidden">{t('烘焙回读')}</span>{t('校样')}</span>}
          </button>

          {/* Rotatable Sun Light Popover */}
          <div
            ref={openPopover === 'light' ? popoverRef : undefined}
            onBlur={(e) => { if (openPopover === 'light' && !e.currentTarget.contains(e.relatedTarget)) setOpenPopover(null); }}
          >
            <button
              onClick={() => setOpenPopover(openPopover === 'light' ? null : 'light')}
              aria-expanded={openPopover === 'light'}
              aria-controls="viewport-light"
              className={viewportButton}
              title={t('旋转主光源角度，检查金属/亮漆/珠光材质高光')}
            >
              <Sun className="w-3.5 h-3.5" /> <span className="@max-[38rem]/viewport:sr-only">{t('光源')}</span>
            </button>
            {openPopover === 'light' && (
              <div id="viewport-light" className="absolute right-2 top-full z-50 mt-1 w-56 max-w-[calc(100%_-_1rem)] space-y-2 rounded-lg border border-[#454c4a] bg-[#242829] p-3 shadow-xl">
                <div className="text-[11px] font-medium text-[#a4dfcf] flex justify-between">
                  <span>{t('PBR 检视主光源角度')}</span>
                  <button
                    onClick={() => state.setLightAngles([38, 52])}
                    className="text-[#9fa2a6] hover:text-white"
                  >
                    {t('重置')}
                  </button>
                </div>
                <label className="block text-[11px] text-[#b1b2b5]">
                  {t('水平方位角 ({0}°)', lightAngles[0])}
                  <input
                    type="range"
                    min={-180}
                    max={180}
                    value={lightAngles[0]}
                    onChange={(e) => state.setLightAngles([Number(e.target.value), lightAngles[1]])}
                    className="w-full mt-1"
                  />
                </label>
                <label className="block text-[11px] text-[#b1b2b5]">
                  {t('俯仰高度角 ({0}°)', lightAngles[1])}
                  <input
                    type="range"
                    min={5}
                    max={88}
                    value={lightAngles[1]}
                    onChange={(e) => state.setLightAngles([lightAngles[0], Number(e.target.value)])}
                    className="w-full mt-1"
                  />
                </label>
              </div>
            )}
          </div>

          <button
            onClick={() => state.setShowGuides(!showGuides)}
            className={viewportButton}
            aria-pressed={showGuides}
            aria-label={t('显示参考线')}
            title={t('显示/隐藏投影对齐参考线')}
          >
            <Grid className="w-3.5 h-3.5" />
          </button>

          <button
            onClick={() => state.setSnapEnabled(!snapEnabled)}
            className={viewportButton}
            aria-pressed={snapEnabled}
            aria-label={t('参考线吸附')}
            title={t('启用/关闭中心与参考线磁吸')}
          >
            <Magnet className="w-3.5 h-3.5" />
          </button>

          <button
            onClick={() => state.setActiveTool(activeTool === 'agent_pick' ? 'select_transform' : 'agent_pick')}
            className="smart-select-btn inline-flex shrink-0 items-center justify-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[#a8a4ff]"
            aria-label={t('智能选件')}
            aria-pressed={activeTool === 'agent_pick'}
            title={t('点选模型自动生成对称配对、同向整面、共边延展与 UV 岛等智能选区方案')}
          >
            <Sparkles className="w-3.5 h-3.5" /> <span>{t('智能选件')}</span>
          </button>
          <button id="agent-proposal-command" type="button" aria-label={t('Agent 提案')} aria-haspopup="dialog"
            title={t('描述涂装修改并生成待预览的提案')} className={viewportButton}
            onClick={() => { setOpenPopover(null); setAgentOpen(true); }}>
            <MessageSquare className="size-3.5" /> <span className="@max-[38rem]/viewport:hidden">{t('Agent 提案')}</span>
          </button>
          <div
            ref={openPopover === 'help' ? popoverRef : undefined}
            onBlur={(e) => { if (openPopover === 'help' && !e.currentTarget.contains(e.relatedTarget)) setOpenPopover(null); }}
          >
            <button
              type="button"
              className={viewportButton}
              aria-label={t('视口操作帮助')}
              title={t('视口操作帮助')}
              aria-expanded={openPopover === 'help'}
              aria-controls="viewport-help"
              onClick={() => setOpenPopover(openPopover === 'help' ? null : 'help')}
            >
              <CircleHelp className="h-4 w-4" />
            </button>
            {openPopover === 'help' && (
              <div id="viewport-help" className="absolute right-2 top-full z-50 mt-1 w-60 max-w-[calc(100%_-_1rem)] rounded-lg border border-[#454c4a] bg-[#242829] p-3 shadow-xl">
                <p className="mb-2 font-semibold text-[#dce9e5]">{t('视口操作')}</p>
                <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-[#bec5c3]">
                  <dt>{t('当前视角')}</dt><dd>{t('水平 {0}° · 俯仰 {1}°', camera[0].toFixed(0), camera[1].toFixed(0))}</dd>
                  <dt>{t('环绕')}</dt><dd>{t('右键或 Alt + 左键拖动')}</dd>
                  <dt>{t('平移')}</dt><dd>{t('中键拖动')}</dd>
                  <dt>{t('视图缩放')}</dt><dd>{t('滚轮')}</dd>
                  <dt>{t('贴花缩放')}</dt><dd>{t('Shift + 滚轮')}</dd>
                  <dt>{t('贴花旋转')}</dt><dd>{t('Ctrl + 滚轮')}</dd>
                  <dt>{t('退出当前工具')}</dt><dd>Esc</dd>
                </dl>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Live Agent Batch Proposal Review Banner */}
      {agentOpen && <AgentDialog initialPage="request" promptDraft={agentPrompt} returnTo="agent-proposal-command" onClose={() => setAgentOpen(false)} />}
      {pendingProposal && (
        <div className="bg-[#233531] border-b border-[#a4dfcf]/50 px-4 py-2.5 flex items-center justify-between gap-4 z-20">
          <div className="min-w-0">
            <div className="text-xs font-semibold text-[#a4dfcf] flex items-center gap-2">
              <Sparkles className="w-4 h-4 shrink-0" />
              <span>
                {t('Agent 实时提议预览（共 {0} 步操作 · 主视口已实时渲染预览效果）', pendingProposal.operations.length)}
              </span>
            </div>
            {pendingProposal.reason && (
              <div className="text-xs text-[#e2e8e6] mt-0.5 truncate">{pendingProposal.reason}</div>
            )}
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              disabled={state.busy}
              onClick={() => state.acceptProposal()}
              className="px-3 py-1 rounded bg-[#a4dfcf] text-[#171819] font-semibold text-xs hover:bg-[#baf0e2]"
            >
              {t('接受提议')}
            </button>
            <button
              disabled={state.busy}
              onClick={() => state.rejectProposal()}
              className="px-3 py-1 rounded bg-[#333537] text-[#f4f4f2] text-xs hover:bg-[#434649]"
            >
              {t('拒绝提议')}
            </button>
          </div>
        </div>
      )}

      {/* Main WebGL2 Interactive Canvas + Overlays */}
      <div
        ref={containerRef}
        onContextMenu={(e) => e.preventDefault()}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerLeave={() => {
          if (activeHover && hoveredSurface && !dragRef.current) state.setHoveredSurface(null);
        }}
        onPointerUp={handlePointerUp}
        onWheel={handleWheel}
        className={`flex-1 relative overflow-hidden ${
          activeTool !== 'select_transform'
            ? 'cursor-crosshair'
            : 'cursor-default'
        }`}
      >
        <canvas ref={canvasRef} aria-label={t('载具涂装视口')} aria-busy={preview === 'loading' || preview === 'model'}
          className={`w-full h-full block ${preview === 'model' || preview === 'modelFailed' ? 'invisible' : ''}`} />

        <div role="status" aria-atomic="true" data-preview={preview}
          className={`pointer-events-none absolute bottom-2 left-2 max-w-[calc(100%-1rem)] rounded bg-[#171b1c]/95 px-2 py-1 text-[11px] ${preview === 'ready' ? (activeHover && hoveredSurface ? 'sr-only' : 'text-[#a4dfcf]') : 'z-30 text-amber-200'}`}>
          {preview === 'model' ? t('正在加载载具和底图…')
            : preview === 'loading' ? (showProof ? t('正在加载校样贴图…') : t('正在加载素材与分区，预览尚未完成…'))
            : preview === 'ready' ? t('预览已更新')
            : preview === 'modelFailed' ? t('载具预览加载失败') : t('部分资源加载失败，预览不完整')}
          {(preview === 'modelFailed' || preview === 'failed') && (
            <button type="button" className="pointer-events-auto ml-2 rounded border border-current px-2 py-1"
              onPointerDown={e => e.stopPropagation()}
              onClick={() => {
                if (preview === 'modelFailed') setReload(n => n + 1);
                else {
                  engineRef.current?.retryFailed();
                  requestRender();
                }
              }}>
              {t('重试预览')}
            </button>
          )}
        </div>

        {toolLabel && (
          <div className="viewport-hud pointer-events-none absolute inset-x-2 top-2 z-20 flex flex-wrap-reverse items-center gap-1.5">
            <div
              role="status"
              className={`flex min-w-0 max-w-full items-center gap-1.5 rounded-md border px-2 py-1 text-xs font-medium ${
                activeTool === 'agent_pick'
                  ? 'border-[#8d84ff]/75 bg-[#1b1a34]/95 text-[#dcd9ff] shadow-[0_0_16px_rgba(118,108,255,0.32)]'
                  : activeTool === 'place_pending'
                  ? 'border-amber-300/55 bg-[#1b2021]/95 text-amber-200'
                  : comboDraft !== null
                  ? 'border-amber-400/60 bg-[#221f17]/95 text-amber-200'
                  : 'border-[#43514d] bg-[#1b2021]/95 text-[#c0e4d9]'
              }`}
            >
              {activeTool === 'agent_pick' && <Sparkles className="h-3.5 w-3.5 shrink-0 text-[#a5b4fc]" />}
              {activeTool === 'eyedropper' && <Pipette className="h-3.5 w-3.5 shrink-0" />}
              {activeTool === 'place_pending' && <Crosshair className="h-3.5 w-3.5 shrink-0" />}
              <span className="truncate" title={toolLabel}>{toolLabel}</span>
            </div>

            {comboDraft && comboDraft.length > 0 && (
              <button
                type="button"
                aria-pressed={draftPreviewIsolated}
                onPointerDown={(e) => e.stopPropagation()}
                onClick={() => state.setDraftPreviewIsolated(!draftPreviewIsolated)}
                className={`pointer-events-auto inline-flex shrink-0 items-center gap-1.5 rounded-md border px-2 py-1 text-xs font-medium ${
                  draftPreviewIsolated
                    ? 'border-[#a4dfcf] bg-[#2a453f] text-[#d9fff4]'
                    : 'border-amber-400/60 bg-[#2c2618] text-amber-200 hover:bg-[#3a321f]'
                }`}
              >
                <Eye className="h-3.5 w-3.5" />
                {draftPreviewIsolated ? t('返回继续选块') : t('隔离预览已选 ({0})', comboDraft.length)}
              </button>
            )}

            {canExit && (
              <button
                type="button"
                aria-label={`${exitLabel} (Esc)`}
                aria-keyshortcuts="Escape"
                onPointerDown={(e) => e.stopPropagation()}
                onClick={state.cancelInteraction}
                className="pointer-events-auto inline-flex shrink-0 items-center gap-1.5 rounded-md border border-[#69736e] bg-[#262c2b] px-2 py-1 text-xs font-medium text-[#edf3ee] hover:bg-[#39423e] focus-visible:outline-2 focus-visible:outline-[#a4dfcf]"
              >
                {exitLabel}
                <kbd className="text-[10px] text-[#b0bab4]">(Esc)</kbd>
              </button>
            )}
          </div>
        )}

        {/* Purple-Blue Smart Selection Floating Recommendation Panel */}
        {activeTool === 'agent_pick' && smartSelection?.paintable && smartSelection.plans.length > 0 && (
          <section
            aria-label={t('智能选件方案')}
            onPointerDown={(e) => e.stopPropagation()}
            onWheel={(e) => e.stopPropagation()}
            className="smart-select-panel absolute right-3 bottom-3 z-20 flex w-[340px] max-w-[calc(100%-1.5rem)] max-h-[calc(100%-4rem)] flex-col rounded-xl text-xs text-[#e7e8ff] overflow-hidden"
          >
            <div className="flex items-start justify-between gap-2 border-b border-[#6e73cc]/35 px-3 py-2.5 bg-gradient-to-r from-[#313e8a]/40 via-[#4d358c]/35 to-[#643391]/35">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 font-semibold text-[#eef0ff]">
                  <Sparkles className="h-3.5 w-3.5 shrink-0 text-[#a5b4fc]" />
                  <span>{t('智能选件方案')}</span>
                </div>
                <div className="mt-0.5 truncate text-[10px] text-[#b9bef2]">
                  {smartSelection.part} · {smartSelection.mesh}
                  {smartSelection.direction ? ` · ${t(smartSelection.direction)}` : ''}
                </div>
              </div>
              <button
                type="button"
                aria-label={t('关闭智能选件方案')}
                onClick={() => state.setSmartSelection(null)}
                className="rounded p-1 text-[#b5baf0] hover:bg-white/10 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
              {smartSelection.plans.map((plan) => {
                const isSelected = activeSmartPlan?.id === plan.id;
                const isHovered = smartHoveredPlanId === plan.id;
                const loc = localizeSmartPlan(plan, state.language);
                return (
                  <button
                    key={plan.id}
                    type="button"
                    aria-pressed={isSelected}
                    onMouseEnter={() => state.setSmartHoveredPlanId(plan.id)}
                    onMouseLeave={() => state.setSmartHoveredPlanId(null)}
                    onClick={() => {
                      state.setSmartSelectedPlanId(plan.id);
                      useWorkbenchStore.setState({ activeScope: plan.scope });
                      void flushWorkbenchSync().catch(() => {});
                    }}
                    className={`w-full rounded-lg border p-2 text-left transition ${
                      isSelected
                        ? 'border-[#9c92ff] bg-gradient-to-r from-[#3b52c4]/45 to-[#6f44c7]/45 shadow-[0_0_14px_rgba(124,114,255,0.28)]'
                        : isHovered
                        ? 'border-[#7c84eb]/75 bg-[#292d57]/75'
                        : 'border-[#4a4f8a]/45 bg-[#1b1d36]/80 hover:border-[#7c84eb]/70'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1.5">
                      <span className="truncate font-semibold text-[#f3f4ff]">{loc.title}</span>
                      <span
                        className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                          plan.kind === 'mirror_pair'
                            ? 'bg-[#5c78ff]/35 text-[#cde0ff] border border-[#7ea4ff]/50'
                            : plan.kind === 'same_side' || plan.kind === 'adjacent_expand'
                            ? 'bg-[#8b5cf6]/35 text-[#e4d4ff] border border-[#b08cff]/50'
                            : plan.kind === 'uv_island'
                            ? 'bg-[#38bdf8]/25 text-[#bae6fd] border border-[#60c5f7]/45'
                            : 'bg-white/10 text-[#cfd4f8] border border-white/15'
                        }`}
                      >
                        {loc.badge}
                      </span>
                    </div>
                    <p className="mt-1 text-[10px] leading-relaxed text-[#bfc4ef]">{loc.reason}</p>
                    <div className="mt-1 flex items-center justify-between text-[10px] text-[#98a1df] tabular-nums">
                      <span>{loc.stats}</span>
                      {isSelected && <span className="text-[#c5c0ff] font-medium">{t('当前预览')}</span>}
                    </div>
                  </button>
                );
              })}
            </div>

            {activeSmartPlan && (
              <div className="border-t border-[#6e73cc]/35 bg-[#15162c]/90 p-2 space-y-1.5">
                <div className="grid grid-cols-2 gap-1.5">
                  <button
                    type="button"
                    onClick={() => state.applySmartPlan(activeSmartPlan, 'scope')}
                    className="inline-flex items-center justify-center gap-1 rounded-md bg-gradient-to-r from-[#4f6eff] to-[#8758ff] px-2.5 py-1.5 text-[11px] font-semibold text-white shadow hover:brightness-110"
                  >
                    <Check className="h-3.5 w-3.5" /> {t('套用此方案')}
                  </button>
                  <button
                    type="button"
                    disabled={!activeSmartPlan.can_combo}
                    onClick={() => state.applySmartPlan(activeSmartPlan, 'combo')}
                    title={
                      activeSmartPlan.can_combo
                        ? t('载入左侧多块组合草稿，继续手动增减面板或 UV 岛')
                        : t('整件网格请直接套用选区')
                    }
                    className="inline-flex items-center justify-center gap-1 rounded-md border border-[#6c75d9]/60 bg-[#252852] px-2.5 py-1.5 text-[11px] font-medium text-[#dde0ff] hover:bg-[#31366a] disabled:opacity-40"
                  >
                    <Layers className="h-3.5 w-3.5" /> {t('多选微调')}
                  </button>
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  <button
                    type="button"
                    onClick={() => state.applySmartPlan(activeSmartPlan, 'save_group')}
                    className="inline-flex items-center justify-center gap-1 rounded-md border border-[#5a61a8]/55 bg-[#1e2140] px-2.5 py-1 text-[11px] text-[#ced3fa] hover:bg-[#2a2f59]"
                  >
                    <FolderPlus className="h-3.5 w-3.5 text-[#a5b4fc]" /> {t('存为分区')}
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      state.applySmartPlan(activeSmartPlan, 'scope');
                      await flushWorkbenchSync().catch(() => {});
                      setAgentOpen(true);
                    }}
                    className="inline-flex items-center justify-center gap-1 rounded-md border border-[#7c66e0]/60 bg-[#2b224f] px-2.5 py-1 text-[11px] text-[#e3d7ff] hover:bg-[#3a2d6b]"
                  >
                    <MessageSquare className="h-3.5 w-3.5 text-[#c4b5fd]" /> {t('交给 Agent 提案')}
                  </button>
                </div>
              </div>
            )}
          </section>
        )}

        {/* Split 3D <-> UV Divider & Labels */}
        {stageMode === 'split_3d_uv' && (
          <>
            <div className="absolute inset-y-0 left-1/2 w-px bg-[#484c50] pointer-events-none" />
            <span className="pointer-events-none absolute right-2 bottom-2 rounded bg-[#171b1c]/85 px-2 py-0.5 text-[11px] text-[#becdc8]">{t('UV 展开')}</span>
          </>
        )}

        {/* Wipe Compare Divider Handle */}
        {stageMode === 'wipe_compare' && (
          <div
            style={{ left: `${wipePosition * 100}%` }}
            onPointerDown={(e) => {
              e.stopPropagation();
              e.currentTarget.setPointerCapture(e.pointerId);
              dragRef.current = { kind: 'wipe', startX: e.clientX, startY: e.clientY, startCam: [...camera] };
            }}
            className="absolute inset-y-0 -ml-2 w-4 cursor-ew-resize flex items-center justify-center z-20 group"
          >
            <div className="h-full w-0.5 bg-[#a4dfcf] shadow" />
            <div className="absolute bg-[#171819] border border-[#a4dfcf] text-[#a4dfcf] text-[10px] px-1.5 py-0.5 rounded-full shadow">
              A ◀▶ B
            </div>
          </div>
        )}

        {/* Draggable Projection Alignment Guides */}
        {showGuides &&
          stageMode !== 'wipe_compare' &&
          project?.guides.map((g) => {
            if (g.axis === 'v' && g.position !== undefined) {
              const xPx = (paneW - 1600 * stageFit) * 0.5 + g.position * stageFit;
              return (
                <div
                  key={g.id}
                  style={{ left: `${xPx}px` }}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    e.currentTarget.setPointerCapture(e.pointerId);
                    dragRef.current = {
                      kind: 'guide',
                      guideId: g.id,
                      startX: e.clientX,
                      startY: e.clientY,
                      startCam: [...camera],
                    };
                  }}
                  className="absolute top-0 bottom-0 w-2 -ml-1 cursor-ew-resize z-10 group"
                  title={t('垂直参考线 X={0}px（拖拽移动）', g.position)}
                >
                  <div className="h-full w-px mx-auto bg-cyan-400/65 group-hover:bg-cyan-300" />
                </div>
              );
            }
            if (g.axis === 'h' && g.position !== undefined) {
              const yPx = (paneH - 960 * stageFit) * 0.5 + g.position * stageFit;
              return (
                <div
                  key={g.id}
                  style={{ top: `${yPx}px` }}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    e.currentTarget.setPointerCapture(e.pointerId);
                    dragRef.current = {
                      kind: 'guide',
                      guideId: g.id,
                      startX: e.clientX,
                      startY: e.clientY,
                      startCam: [...camera],
                    };
                  }}
                  className="absolute left-0 text-xs cursor-ns-resize h-2 -mt-1 z-10 group"
                  style-width={`${paneW}px`}
                >
                  <div style={{ width: `${paneW}px` }} className="h-px my-auto bg-cyan-400/65 group-hover:bg-cyan-300" />
                </div>
              );
            }
            return null;
          })}

        {/* On-Canvas Transform Gizmo Overlay (when viewing from layer's projection camera) */}
        {showTransform && selectedProjected?.aligned && (
          <div
                style={{
                  left: `${selectedProjected.cx}px`,
                  top: `${selectedProjected.cy}px`,
                  width: `${Math.max(24, selectedProjected.w)}px`,
                  height: `${Math.max(24, selectedProjected.h)}px`,
                  transform: `translate(-50%, -50%) rotate(${selectedProjected.angle}deg)`,
                }}
                className="absolute border border-[#a4dfcf] pointer-events-none z-10"
              >
                {/* Rotation Stem & Handle */}
                <div className="absolute left-1/2 -top-6 w-px h-6 bg-[#a4dfcf]" />
                <div
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    const rect = containerRef.current!.getBoundingClientRect();
                    e.currentTarget.setPointerCapture(e.pointerId);
                    dragRef.current = {
                      kind: 'rotate_layer',
                      startX: e.clientX,
                      startY: e.clientY,
                      startCam: [...camera],
                      layerId: selectedProjected.node.id,
                      initAngle: selectedProjected.node.angle ?? 0,
                      centerScreen: [rect.left + selectedProjected.cx, rect.top + selectedProjected.cy],
                    };
                  }}
                  title={t('拖拽自由旋转（按住 Shift 以 15° 步进吸附）')}
                  className="pointer-events-auto absolute left-1/2 -top-8 -ml-2 w-4 h-4 rounded-full bg-[#171819] border-2 border-[#a4dfcf] cursor-grab"
                />

                {/* Proportional Corner Handle (Bottom-Right) */}
                <div
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    e.currentTarget.setPointerCapture(e.pointerId);
                    dragRef.current = {
                      kind: 'scale_layer',
                      startX: e.clientX,
                      startY: e.clientY,
                      startCam: [...camera],
                      layerId: selectedProjected.node.id,
                      initW: selectedProjected.rawW,
                    };
                  }}
                  title={t('拖拽等比缩放')}
                  className="pointer-events-auto absolute -right-1.5 -bottom-1.5 w-3 h-3 bg-[#a4dfcf] border border-[#171819] cursor-nwse-resize"
                />

                {/* Non-Uniform Width Handle (Middle-Right) */}
                <div
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    e.currentTarget.setPointerCapture(e.pointerId);
                    dragRef.current = {
                      kind: 'scale_w',
                      startX: e.clientX,
                      startY: e.clientY,
                      startCam: [...camera],
                      layerId: selectedProjected.node.id,
                      initW: selectedProjected.rawW,
                      initH: selectedProjected.rawH,
                    };
                  }}
                  title={t('拖拽单独拉伸宽度（非等比缩放）')}
                  className="pointer-events-auto absolute -right-1.5 top-1/2 -mt-1.5 w-2.5 h-3 bg-amber-300 border border-[#171819] cursor-ew-resize"
                />

                {/* Non-Uniform Height Handle (Bottom-Center) */}
                <div
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    e.currentTarget.setPointerCapture(e.pointerId);
                    dragRef.current = {
                      kind: 'scale_h',
                      startX: e.clientX,
                      startY: e.clientY,
                      startCam: [...camera],
                      layerId: selectedProjected.node.id,
                      initW: selectedProjected.rawW,
                      initH: selectedProjected.rawH,
                    };
                  }}
                  title={t('拖拽单独拉伸高度（非等比缩放）')}
                  className="pointer-events-auto absolute left-1/2 -bottom-1.5 -ml-1.5 w-3 h-2.5 bg-amber-300 border border-[#171819] cursor-ns-resize"
                />

                {/* Floating Quick Flip / Reset Aspect Toolbar */}
                <div className="pointer-events-auto absolute left-1/2 -bottom-9 -translate-x-1/2 flex items-center gap-1 bg-[#171819]/90 border border-[#3a3d40] rounded px-1.5 py-0.5 shadow">
                  <button
                    onPointerDown={(e) => e.stopPropagation()}
                    aria-label={t('水平翻转图层')}
                    aria-pressed={Boolean(selectedProjected.node.flip_x)}
                    onClick={() =>
                      state.commitMutation('水平翻转图层', (d) => {
                        const t = findNodeInTree(d.nodes, selectedProjected.node.id);
                        if (t) t.node.flip_x = !t.node.flip_x;
                      })
                    }
                    className={`p-0.5 rounded hover:bg-[#333537] ${
                      selectedProjected.node.flip_x ? 'text-[#a4dfcf]' : 'text-[#b1b2b5]'
                    }`}
                    title={t('独立水平翻转（文字左右正读调整）')}
                  >
                    <FlipHorizontal2 className="w-3.5 h-3.5" />
                  </button>
                  <button
                    onPointerDown={(e) => e.stopPropagation()}
                    aria-label={t('垂直翻转图层')}
                    aria-pressed={Boolean(selectedProjected.node.flip_y)}
                    onClick={() =>
                      state.commitMutation('垂直翻转图层', (d) => {
                        const t = findNodeInTree(d.nodes, selectedProjected.node.id);
                        if (t) t.node.flip_y = !t.node.flip_y;
                      })
                    }
                    className={`p-0.5 rounded hover:bg-[#333537] ${
                      selectedProjected.node.flip_y ? 'text-[#a4dfcf]' : 'text-[#b1b2b5]'
                    }`}
                    title={t('独立垂直翻转')}
                  >
                    <FlipVertical2 className="w-3.5 h-3.5" />
                  </button>
                  {selectedProjected.node.height != null && (
                    <button
                      onPointerDown={(e) => e.stopPropagation()}
                      onClick={() =>
                        state.commitMutation('恢复原始长宽比', (d) => {
                          const t = findNodeInTree(d.nodes, selectedProjected.node.id);
                          if (t) t.node.height = null;
                        })
                      }
                      className="text-[10px] px-1 text-amber-300 hover:underline"
                      title={t('重置为素材原始长宽比')}
                    >
                      {t('等比')}
                    </button>
                  )}
                </div>
              </div>
        )}

        {activeHover && hoveredSurface && (
          <div className="pointer-events-none absolute bottom-2 left-2 max-w-[85%] truncate rounded bg-[#171b1c]/90 px-2 py-0.5 text-[11px] tabular-nums text-[#c1cec9]">
            {t('面板 #{0} · UV 岛 #{1} · ({2}, {3})', hoveredSurface.panelId + 1, hoveredSurface.islandId + 1, hoveredSurface.uv[0].toFixed(3), hoveredSurface.uv[1].toFixed(3))}
          </div>
        )}
      </div>
    </div>
  );
};

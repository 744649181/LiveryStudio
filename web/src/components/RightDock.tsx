import React, { useMemo, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  ChevronRight,
  Copy,
  Eye,
  EyeOff,
  Folder,
  FolderOpen,
  FolderPlus,
  History,
  Image as ImageIcon,
  Lock,
  PaintBucket,
  Pipette,
  RotateCcw,
  Shapes,
  Sparkles,
  Trash2,
  Type,
  Unlock,
} from 'lucide-react';
import { api, engineUrl } from '../api/client';
import { diagnostic, msg, scopeLabel, translations, type UiText } from '../i18n';
import { findNodeInTree, useWorkbenchStore } from '../store/useWorkbenchStore';
import type { BlendMode, LayerNode, MaterialMode, RecolorMode } from '../types';

const BLEND_LABELS: { value: BlendMode; label: string }[] = [
  { value: 'normal', label: '正常 (Normal)' },
  { value: 'multiply', label: '正片叠底 (Multiply)' },
  { value: 'screen', label: '滤色 (Screen)' },
  { value: 'overlay', label: '叠加 (Overlay)' },
  { value: 'soft_light', label: '柔光 (Soft Light)' },
];

const MATERIAL_PRESETS: { mode: MaterialMode; label: string; s: number; m: number }[] = [
  { mode: 'inherit', label: '跟随原车材质', s: 0.42, m: 0.0 },
  { mode: 'matte', label: '哑光混凝土', s: 0.14, m: 0.0 },
  { mode: 'semi_gloss', label: '标准半光军漆', s: 0.42, m: 0.0 },
  { mode: 'gloss', label: '亮光烤漆', s: 0.86, m: 0.04 },
  { mode: 'metal', label: '金属镀金·银徽', s: 0.76, m: 0.92 },
  { mode: 'pearl', label: '珠光流彩涂层', s: 0.8, m: 0.36 },
];

// Sliders preview while dragging or holding a key. Commit once on release.
function rangeCommit(commit: () => void) {
  return {
    onMouseUp: commit,
    onKeyUp: (event: React.KeyboardEvent<HTMLInputElement>) => {
      if (/^(Arrow(Up|Down|Left|Right)|Home|End|PageUp|PageDown)$/.test(event.key)) commit();
    },
  };
}

export const RightDock: React.FC = () => {
  const state = useWorkbenchStore();
  const t = translations[state.language];
  const {
    project,
    vehicleMeta,
    fonts,
    selectedId,
    activeScope,
    history,
    historyIndex,
    eyedropperStats,
    placementScore,
  } = state;

  const [upperTab, setUpperTab] = useState<'layers' | 'history'>('layers');
  const [editingNameId, setEditingNameId] = useState<string | null>(null);
  const [tempName, setTempName] = useState('');
  const [findingSpot, setFindingSpot] = useState(false);

  const selectedEntry = useMemo(() => {
    if (!project || !selectedId) return null;
    return findNodeInTree(project.nodes, selectedId);
  }, [project, selectedId]);

  const selectedNode = selectedEntry?.node || null;

  const foldersList = useMemo(() => {
    const out: { id: string; name: string }[] = [];
    if (!project) return out;
    const walk = (items: LayerNode[]) => {
      for (const n of items) {
        if (n.kind === 'folder') {
          out.push({ id: n.id, name: n.name });
          if (n.children) walk(n.children);
        }
      }
    };
    walk(project.nodes);
    return out;
  }, [project]);

  const anyHasNormalMap = useMemo(
    () => Boolean(vehicleMeta?.parts.some((p) => p.has_normal_map)),
    [vehicleMeta]
  );

  if (!project) return null;

  const updateSelected = (label: UiText, mutator: (n: LayerNode) => void) => {
    if (!selectedNode) return;
    state.commitMutation(label, (draft) => {
      const found = findNodeInTree(draft.nodes, selectedNode.id);
      if (found) mutator(found.node);
    });
  };

  const renderNodeRow = (node: LayerNode, depth = 0): React.ReactNode => {
    const isSelected = node.id === selectedId;
    const isFolder = node.kind === 'folder';

    return (
      <React.Fragment key={node.id}>
        <div
          data-selected={isSelected}
          data-visible={node.visible !== false}
          onClick={() => state.selectNode(node.id)}
          style={{ paddingLeft: `${8 + depth * 16}px` }}
          className={`layer-row pr-2 py-1.5 flex items-center gap-1.5 cursor-pointer border-b border-[#25272a] transition ${
            isSelected ? 'bg-[#2d423e] text-[#f4f4f2]' : 'hover:bg-[#26282b] text-[#d5d7da]'
          }`}
        >
          {/* Folder Expand Toggle */}
          {isFolder ? (
            <button
              aria-expanded={node.expanded !== false}
              aria-label={t('{0}图层组「{1}」', node.expanded !== false ? t('折叠') : t('展开'), node.name)}
              onClick={(e) => {
                e.stopPropagation();
                state.updateNodeSilent(node.id, { expanded: !node.expanded });
              }}
              className="p-0.5 text-[#9fa2a6] hover:text-white"
            >
              {node.expanded !== false ? (
                <ChevronDown className="w-3.5 h-3.5" />
              ) : (
                <ChevronRight className="w-3.5 h-3.5" />
              )}
            </button>
          ) : (
            <span className="w-3.5 shrink-0" />
          )}

          {/* Layer Type Icon or Thumbnail */}
          <div className="w-6 h-6 rounded bg-[#151618] flex items-center justify-center shrink-0 overflow-hidden border border-[#323438]">
            {isFolder ? (
              node.expanded !== false ? (
                <FolderOpen className="w-3.5 h-3.5 text-amber-300" />
              ) : (
                <Folder className="w-3.5 h-3.5 text-amber-300" />
              )
            ) : (node.kind === 'decal' || node.kind === 'tile') && node.asset_id ? (
              <img
                src={engineUrl(`/api/texture/asset/${node.asset_id}?sha=${project.assets[node.asset_id]?.sha256 || '0'}&thumb=1`)}
                alt=""
                className="w-full h-full object-contain"
              />
            ) : node.kind === 'fill_recolor' ? (
              <PaintBucket
                className="w-3.5 h-3.5"
                style={{ color: node.color_spec?.target_color || '#a4dfcf' }}
              />
            ) : node.kind === 'text' ? (
              <Type className="w-3.5 h-3.5 text-[#a4dfcf]" />
            ) : node.kind === 'shape' ? (
              <Shapes className="w-3.5 h-3.5 text-amber-300" />
            ) : (
              <ImageIcon className="w-3.5 h-3.5" />
            )}
          </div>

          {/* Name & Scope Badge */}
          <div
            onDoubleClick={(e) => {
              e.stopPropagation();
              setEditingNameId(node.id);
              setTempName(node.name);
            }}
            className="min-w-0 flex-1"
          >
            {editingNameId === node.id ? (
              <input
                autoFocus
                aria-label={t('图层名称')}
                value={tempName}
                onChange={(e) => setTempName(e.target.value)}
                onBlur={() => {
                  if (tempName.trim()) {
                    state.commitMutation('重命名图层', (d) => {
                      const t = findNodeInTree(d.nodes, node.id);
                      if (t) t.node.name = tempName.trim();
                    });
                  }
                  setEditingNameId(null);
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
                }}
                className="w-full bg-[#171819] border border-[#a4dfcf] rounded px-1 py-0.5 text-xs"
              />
            ) : (
              <button
                className="block w-full min-w-0 text-left"
                aria-label={t('选择图层「{0}」', node.name)}
                aria-pressed={isSelected}
                aria-keyshortcuts="F2"
                title={t('双击名称或按 F2 重命名')}
                onClick={(e) => {
                  e.stopPropagation();
                  state.selectNode(node.id);
                }}
                onKeyDown={(e) => {
                  if (e.key !== 'F2') return;
                  e.preventDefault();
                  setEditingNameId(node.id);
                  setTempName(node.name);
                }}
              >
                <span className="block truncate text-xs font-medium">{node.name}</span>
                <span className="block truncate text-[10px] text-[#9ea3a5]">
                  {node.blend_mode !== 'normal' ? `${node.blend_mode} · ` : ''}
                  {Math.round((node.opacity ?? 1) * 100)}%
                  {node.scope
                    ? ` · ${Array.isArray(node.scope) ? t('组合({0})', node.scope.length) : t(scopeLabel(node.scope))}`
                    : ''}
                </span>
              </button>
            )}
          </div>

          {/* Solo / Lock / Visibility Controls */}
          <div className="layer-controls flex items-center gap-0.5 shrink-0" onClick={(e) => e.stopPropagation()}>
            <button
              onClick={() =>
                state.commitMutation(node.solo ? '取消独显' : '独显图层', (d) => {
                  const t = findNodeInTree(d.nodes, node.id);
                  if (t) t.node.solo = !t.node.solo;
                })
              }
              className={`w-6 h-6 rounded text-[10px] font-bold ${
                node.solo
                  ? 'bg-amber-400 text-[#171819]'
                  : 'text-[#84878c] hover:bg-[#33363a] hover:text-white'
              }`}
              aria-pressed={!!node.solo}
              aria-label={t('独显「{0}」', node.name)}
              title={t('独显图层')}
            >
              S
            </button>
            <button
              onClick={() =>
                state.commitMutation(node.locked ? '解锁图层' : '锁定图层', (d) => {
                  const t = findNodeInTree(d.nodes, node.id);
                  if (t) t.node.locked = !t.node.locked;
                })
              }
              className={`p-1 rounded ${
                node.locked ? 'text-amber-300 bg-amber-400/15' : 'text-[#84878c] hover:text-white'
              }`}
              aria-pressed={!!node.locked}
              aria-label={t('锁定「{0}」', node.name)}
              title={node.locked ? t('解锁图层') : t('锁定图层')}
            >
              {node.locked ? <Lock className="w-3 h-3" /> : <Unlock className="w-3 h-3" />}
            </button>
            <button
              onClick={() =>
                state.commitMutation(node.visible ? '隐藏图层' : '显示图层', (d) => {
                  const t = findNodeInTree(d.nodes, node.id);
                  if (t) t.node.visible = !t.node.visible;
                })
              }
              className={`p-1 rounded ${
                node.visible !== false ? 'text-[#a4dfcf]' : 'text-[#63666a]'
              }`}
              aria-pressed={node.visible !== false}
              aria-label={t('显示「{0}」', node.name)}
              title={node.visible !== false ? t('隐藏图层') : t('显示图层')}
            >
              {node.visible !== false ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5" />}
            </button>
          </div>
        </div>

        {/* Render Folder Children in Top-First Visual Stack Order */}
        {isFolder &&
          node.expanded !== false &&
          node.children &&
          [...node.children].reverse().map((child) => renderNodeRow(child, depth + 1))}
      </React.Fragment>
    );
  };

  return (
    <aside aria-label={t('图层与属性')} className="studio-dock w-80 bg-[#242527] border-l border-[#34363a] flex flex-col shrink-0 text-xs z-20">
      {/* Upper Section: Layer Stack Tree & Jumpable History */}
      <div className="h-[44%] min-h-[210px] flex flex-col border-b border-[#34363a]">
        <div role="group" aria-label={t('图层与历史面板')} className="dock-tabs grid grid-cols-2 bg-[#1c1d1f] border-b border-[#34363a]">
          <button
            aria-pressed={upperTab === 'layers'}
            onClick={() => setUpperTab('layers')}
            className={`py-2 font-medium border-b-2 ${
              upperTab === 'layers'
                ? 'border-[#a4dfcf] text-[#f4f4f2] bg-[#242527]'
                : 'border-transparent text-[#9fa2a6]'
            }`}
          >
            {t('图层堆栈 ({0})', project.nodes.length)}
          </button>
          <button
            aria-pressed={upperTab === 'history'}
            onClick={() => setUpperTab('history')}
            className={`py-2 font-medium border-b-2 flex items-center justify-center gap-1 ${
              upperTab === 'history'
                ? 'border-[#a4dfcf] text-[#f4f4f2] bg-[#242527]'
                : 'border-transparent text-[#9fa2a6]'
            }`}
          >
            <History className="w-3.5 h-3.5" /> {t('历史记录 ({0})', history.length)}
          </button>
        </div>

        {upperTab === 'layers' ? (
          <>
            {/* PS Layer Action Strip */}
            <div role="group" aria-label={t('图层操作')} className="layer-toolbar px-2 py-1.5 bg-[#202224] border-b border-[#303236] flex items-center justify-between gap-1">
              <div className="flex items-center gap-1">
                <button
                  onClick={() => state.addFolder()}
                  className="px-2 py-1 rounded bg-[#2d3034] hover:bg-[#3a3e43] flex items-center gap-1 text-[11px]"
                  title={t('新建作用域图层组（可绑定表面分区统一裁剪）')}
                >
                  <FolderPlus className="w-3.5 h-3.5 text-amber-300" /> {t('编组')}
                </button>
                <button
                  onClick={() => state.addFillRecolorLayer('solid')}
                  className="px-2 py-1 rounded bg-[#2d3034] hover:bg-[#3a3e43] flex items-center gap-1 text-[11px]"
                  title={t('新建填充/吸管换色/HSL 调色层')}
                >
                  <PaintBucket className="w-3.5 h-3.5 text-[#a4dfcf]" /> {t('调色')}
                </button>
              </div>
              <div className="flex items-center gap-0.5">
                <button
                  disabled={!selectedId}
                  onClick={() => selectedId && state.moveNodeStep(selectedId, 1)}
                  className="p-1 rounded hover:bg-[#34373b] disabled:opacity-30"
                  aria-label={t('上移图层')}
                  title={t('上移一层（更晚绘制）')}
                >
                  <ArrowUp className="w-3.5 h-3.5" />
                </button>
                <button
                  disabled={!selectedId}
                  onClick={() => selectedId && state.moveNodeStep(selectedId, -1)}
                  className="p-1 rounded hover:bg-[#34373b] disabled:opacity-30"
                  aria-label={t('下移图层')}
                  title={t('下移一层（更早绘制）')}
                >
                  <ArrowDown className="w-3.5 h-3.5" />
                </button>
                <button
                  disabled={!selectedId}
                  onClick={() => selectedId && state.duplicateNode(selectedId)}
                  className="p-1 rounded hover:bg-[#34373b] disabled:opacity-30"
                  aria-label={t('复制图层')}
                  title={t('复制图层')}
                >
                  <Copy className="w-3.5 h-3.5" />
                </button>
                <button
                  disabled={!selectedId}
                  onClick={() => selectedId && state.deleteNode(selectedId)}
                  aria-label={t('删除图层')}
                  className="dock-danger p-1 rounded hover:bg-[#34373b] text-[#ce9598] disabled:opacity-30"
                  title={t('删除图层 (Delete)')}
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>

            {/* Layer Tree Rows (Top-most rendered at top, like PS) */}
            <div className="flex-1 overflow-y-auto bg-[#1b1c1e]">
              {project.nodes.length === 0 ? (
                <div className="h-full flex flex-col items-center justify-center p-6 text-center text-[#8a8d92] gap-1">
                  <span>{t('当前工程暂无图层')}</span>
                  <span className="text-[11px]">{t('从左侧导入图片，或新建文字与调色层。')}</span>
                </div>
              ) : (
                [...project.nodes].reverse().map((node) => renderNodeRow(node, 0))
              )}
            </div>
          </>
        ) : (
          /* Jumpable History List */
          <div className="flex-1 overflow-y-auto bg-[#1b1c1e] divide-y divide-[#26282b]">
            {history.map((h, idx) => (
              <button
                key={h.id}
                aria-current={idx === historyIndex ? 'step' : undefined}
                onClick={() => state.jumpToHistory(idx)}
                className={`w-full px-3 py-2 text-left flex items-center justify-between text-xs ${
                  idx === historyIndex
                    ? 'bg-[#2d423e] text-[#a4dfcf] font-medium'
                    : idx > historyIndex
                    ? 'text-[#6c6f74] hover:bg-[#242629]'
                    : 'text-[#d4d6d9] hover:bg-[#242629]'
                }`}
              >
                <span className="truncate">
                  {idx + 1}. {t(h.label)}
                </span>
                <span className="text-[10px] font-mono opacity-75 shrink-0 ml-2">{h.timestamp}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Lower Section: Dynamic Node Effect Controls & Inspector */}
      <div className="layer-inspector flex-1 overflow-y-auto p-3 space-y-4">
        {!selectedNode ? (
          <div className="text-center text-[#8a8d92] py-10">
            {t('选择上方图层以查看属性。')}
          </div>
        ) : (
          <>
            {/* Common Compositing & Scope Header */}
            <div className="space-y-2.5">
              <div className="flex items-center justify-between">
                <h2 className="dock-title truncate text-xs font-semibold text-[#c7ded7]" title={selectedNode.name}>
                  {t('属性 · {0}', selectedNode.name)}
                </h2>
                {selectedNode.kind !== 'folder' && foldersList.length > 0 && (
                  <select
                    value={selectedEntry?.parent?.id || ''}
                    onChange={(e) => state.moveNodeToFolder(selectedNode.id, e.target.value || null)}
                    className="bg-[#1b1c1e] border border-[#383b3f] rounded px-1.5 py-0.5 text-[10px] max-w-[115px]"
                    title={t('移入或移出作用域文件夹')}
                  >
                    <option value="">{t('所在组：顶层')}</option>
                    {foldersList.map((f) => (
                      <option key={f.id} value={f.id}>
                        {t('组：{0}', f.name)}
                      </option>
                    ))}
                  </select>
                )}
              </div>

              {/* Blend Mode & Opacity */}
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="text-[10px] text-[#9fa2a6] block mb-1">{t('混合模式')}</label>
                  <select
                    disabled={selectedNode.locked}
                    aria-label={t('混合模式')}
                    value={selectedNode.blend_mode}
                    onChange={(e) =>
                      updateSelected('更改混合模式', (n) => {
                        n.blend_mode = e.target.value as BlendMode;
                      })
                    }
                    className="w-full bg-[#1b1c1e] border border-[#383b3f] rounded px-2 py-1 text-[11px]"
                  >
                    {BLEND_LABELS.map((b) => (
                      <option key={b.value} value={b.value}>
                        {t(b.label)}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="text-[10px] text-[#9fa2a6] block mb-1">
                    {t('不透明度 ({0}%)', Math.round((selectedNode.opacity ?? 1) * 100))}
                  </label>
                  <input
                    disabled={selectedNode.locked}
                    type="range"
                    min={0}
                    max={100}
                    aria-label={t('不透明度')}
                    value={Math.round((selectedNode.opacity ?? 1) * 100)}
                    onChange={(e) =>
                      state.updateNodeSilent(selectedNode.id, { opacity: Number(e.target.value) / 100 })
                    }
                    {...rangeCommit(() => state.checkpointHistory('调整图层不透明度'))}
                    className="w-full mt-1.5"
                  />
                </div>
              </div>

              {/* Rivet & Base AO Detail Preservation Slider */}
              {selectedNode.kind !== 'folder' && (
                <div>
                  <div className="flex justify-between text-[10px] text-[#b1b2b5]">
                    <span>{t('保留铆钉与焊缝阴影 (AO)')}</span>
                    <span className="text-[#a4dfcf] font-mono">
                      {Math.round((selectedNode.detail_preserve ?? 0) * 100)}%
                    </span>
                  </div>
                  <input
                    disabled={selectedNode.locked}
                    type="range"
                    min={0}
                    max={100}
                    aria-label={t('保留铆钉与焊缝阴影')}
                    value={Math.round((selectedNode.detail_preserve ?? 0) * 100)}
                    onChange={(e) =>
                      state.updateNodeSilent(selectedNode.id, {
                        detail_preserve: Number(e.target.value) / 100,
                      })
                    }
                    {...rangeCommit(() => state.checkpointHistory('调整底图铆钉保留强度'))}
                    className="w-full mt-1"
                  />
                </div>
              )}

              {/* Scope Binding */}
              <div className="space-y-1">
                <div className="flex items-center justify-between text-[10px] text-[#9fa2a6]">
                  <span>{selectedNode.kind === 'folder' ? t('文件夹裁剪分区 (组蒙版)') : t('图层作用范围')}</span>
                  {activeScope && activeScope !== selectedNode.scope && (
                    <button
                      onClick={() =>
                        updateSelected('套用当前视口选区', (n) => {
                          n.scope = activeScope;
                        })
                      }
                      className="text-[#a4dfcf] hover:underline"
                    >
                      {t('套用当前选区')}
                    </button>
                  )}
                </div>
                <select
                  disabled={selectedNode.locked}
                  aria-label={t('图层作用范围')}
                  value={typeof selectedNode.scope === 'string' ? selectedNode.scope : '__list__'}
                  onChange={(e) => {
                    if (e.target.value !== '__list__') {
                      updateSelected('修改图层作用范围', (n) => {
                        n.scope = e.target.value;
                      });
                    }
                  }}
                  className="w-full bg-[#1b1c1e] border border-[#383b3f] rounded px-2 py-1 text-[11px]"
                >
                  <option value="">
                    {selectedEntry?.parent ? t('继承所属文件夹范围') : t('整车可见表面')}
                  </option>
                  {Object.keys(project.groups).map((g) => (
                    <option key={g} value={`组合/${g}`}>
                      {t('组合/{0}', g)}
                    </option>
                  ))}
                  {vehicleMeta?.parts.map((p) => (
                    <option key={p.name} value={`材质/${p.name}`}>
                      {t('材质/{0}', p.name)}
                    </option>
                  ))}
                  {typeof selectedNode.scope === 'string' &&
                    (selectedNode.scope.startsWith('面板/') || selectedNode.scope.startsWith('UV岛/')) && (
                      <option value={selectedNode.scope}>{t(scopeLabel(selectedNode.scope))}</option>
                    )}
                  {Array.isArray(selectedNode.scope) && (
                    <option value="__list__">{t('独立分块集合 ({0} 块)', selectedNode.scope.length)}</option>
                  )}
                </select>
              </div>
            </div>

            {/* Kind-Specific Panel 1: Fill & Recolor Layer */}
            {selectedNode.kind === 'fill_recolor' && selectedNode.color_spec && (
              <div className="space-y-2.5 border-t border-[#34363a] pt-3">
                <h3 className="dock-title text-xs font-semibold text-[#d8dadd]">{t('填充与调色')}</h3>
                <div className="grid grid-cols-3 gap-1 bg-[#1b1c1e] p-0.5 rounded border border-[#34363a]">
                  {(
                    [
                      ['solid', '纯色底漆'],
                      ['eyedropper', '吸管换色'],
                      ['hsl', 'HSL 校色'],
                    ] as [RecolorMode, string][]
                  ).map(([m, lbl]) => (
                    <button
                      key={m}
                      aria-pressed={selectedNode.color_spec!.mode === m}
                      onClick={() =>
                        updateSelected(msg('切换调色模式至 {0}', msg(lbl)), (n) => {
                          n.color_spec!.mode = m;
                        })
                      }
                      className={`py-1 rounded text-[11px] ${
                        selectedNode.color_spec!.mode === m
                          ? 'bg-[#2d423e] text-[#a4dfcf] font-medium'
                          : 'text-[#9fa2a6]'
                      }`}
                    >
                      {t(lbl)}
                    </button>
                  ))}
                </div>

                {selectedNode.color_spec.mode === 'eyedropper' && (
                  <div className="space-y-2 bg-[#1c1e20] p-2.5 rounded border border-[#323539]">
                    <div className="flex items-center justify-between gap-2">
                      <button
                        onClick={() => state.setActiveTool('eyedropper')}
                        className="flex-1 py-1.5 px-2 rounded bg-[#a4dfcf] text-[#171819] font-semibold flex items-center justify-center gap-1"
                      >
                        <Pipette className="w-3.5 h-3.5" /> {t('点击模型/UV 吸取源色')}
                      </button>
                      <input
                        type="color"
                        value={selectedNode.color_spec.sample_color.slice(0, 7)}
                        onChange={(e) =>
                          updateSelected('修改源取样色', (n) => {
                            n.color_spec!.sample_color = e.target.value;
                          })
                        }
                        className="w-8 h-7 rounded bg-transparent cursor-pointer"
                        title={t('源匹配底色')}
                      />
                    </div>

                    <div>
                      <div className="flex justify-between text-[10px] text-[#b1b2b5]">
                        <span>{t('颜色匹配容差')}</span>
                        <span className="text-[#a4dfcf] font-mono">
                          {selectedNode.color_spec.tolerance}%
                        </span>
                      </div>
                      <input
                        type="range"
                        min={0}
                        max={100}
                        value={selectedNode.color_spec.tolerance}
                        onChange={(e) => {
                          const tol = Number(e.target.value);
                          state.updateNodeSilent(selectedNode.id, {
                            color_spec: { ...selectedNode.color_spec!, tolerance: tol },
                          });
                        }}
                        {...rangeCommit(async () => {
                          state.checkpointHistory('调整吸管容差');
                          try {
                            const res = await api.eyedropperSample({
                              sample_color: selectedNode.color_spec!.sample_color,
                              scope_chain: selectedNode.scope ? [selectedNode.scope] : [],
                              tolerance: selectedNode.color_spec!.tolerance,
                            });
                            useWorkbenchStore.setState({ eyedropperStats: res.stats });
                          } catch {
                            // Ignore
                          }
                        })}
                        className="w-full mt-1"
                      />
                      {eyedropperStats && (
                        <div className="text-[10px] text-[#9ec7bc] mt-1">
                          {t('命中纹素：{0} / {1}（容差外徽章与字迹保持原色）', eyedropperStats.matched_texels.toLocaleString(), eyedropperStats.writable_texels.toLocaleString())}
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {selectedNode.color_spec.mode !== 'hsl' ? (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] text-[#b1b2b5]">{t('目标替换颜色')}</span>
                      <div className="flex items-center gap-1.5">
                        <input
                          type="color"
                          value={selectedNode.color_spec.target_color.slice(0, 7)}
                          onChange={(e) =>
                            updateSelected('更改目标染色', (n) => {
                              n.color_spec!.target_color = e.target.value;
                            })
                          }
                          className="w-7 h-6 bg-transparent cursor-pointer"
                        />
                        <span className="font-mono text-[11px]">
                          {selectedNode.color_spec.target_color}
                        </span>
                      </div>
                    </div>
                    <label className="flex items-center gap-2 text-[11px]">
                      <input
                        type="checkbox"
                        checked={selectedNode.color_spec.preserve_shading}
                        onChange={(e) =>
                          updateSelected('切换保留原图明暗', (n) => {
                            n.color_spec!.preserve_shading = e.target.checked;
                          })
                        }
                      />
                      {t('保留底层装甲原有明暗阴影与铆钉过渡')}
                    </label>
                  </div>
                ) : (
                  <div className="space-y-2">
                    <label className="block text-[10px] text-[#b1b2b5]">
                      {t('色相偏移 ({0}°)', selectedNode.color_spec.hue_shift)}
                      <input
                        type="range"
                        min={-180}
                        max={180}
                        value={selectedNode.color_spec.hue_shift}
                        onChange={(e) =>
                          state.updateNodeSilent(selectedNode.id, {
                            color_spec: {
                              ...selectedNode.color_spec!,
                              hue_shift: Number(e.target.value),
                            },
                          })
                        }
                        {...rangeCommit(() => state.checkpointHistory('调整 HSL 色相'))}
                        className="w-full"
                      />
                    </label>
                    <label className="block text-[10px] text-[#b1b2b5]">
                      {t('饱和度 ({0}%)', Math.round(selectedNode.color_spec.saturation * 100))}
                      <input
                        type="range"
                        min={-100}
                        max={100}
                        value={Math.round(selectedNode.color_spec.saturation * 100)}
                        onChange={(e) =>
                          state.updateNodeSilent(selectedNode.id, {
                            color_spec: {
                              ...selectedNode.color_spec!,
                              saturation: Number(e.target.value) / 100,
                            },
                          })
                        }
                        {...rangeCommit(() => state.checkpointHistory('调整 HSL 饱和度'))}
                        className="w-full"
                      />
                    </label>
                    <label className="block text-[10px] text-[#b1b2b5]">
                      {t('明度 ({0}%)', Math.round(selectedNode.color_spec.lightness * 100))}
                      <input
                        type="range"
                        min={-100}
                        max={100}
                        value={Math.round(selectedNode.color_spec.lightness * 100)}
                        onChange={(e) =>
                          state.updateNodeSilent(selectedNode.id, {
                            color_spec: {
                              ...selectedNode.color_spec!,
                              lightness: Number(e.target.value) / 100,
                            },
                          })
                        }
                        {...rangeCommit(() => state.checkpointHistory('调整 HSL 明度'))}
                        className="w-full"
                      />
                    </label>
                  </div>
                )}
              </div>
            )}

            {/* Kind-Specific Panel 2: Parametric Text & Plate Editor */}
            {selectedNode.kind === 'text' && selectedNode.text_spec && (
              <div className="space-y-2.5 border-t border-[#34363a] pt-3">
                <h3 className="dock-title text-xs font-semibold text-[#d8dadd]">{t('文字与标牌')}</h3>
                <textarea
                  rows={2}
                  value={selectedNode.text_spec.text}
                  onChange={(e) =>
                    updateSelected('修改文字内容', (n) => {
                      if (e.target.value.trim()) {
                        n.text_spec!.text = e.target.value;
                        n.name = t('文字 · {0}', e.target.value.slice(0, 10));
                      }
                    })
                  }
                  className="w-full bg-[#1b1c1e] border border-[#383b3f] rounded px-2 py-1 text-xs"
                />

                <div className="grid grid-cols-2 gap-2">
                  <select
                    value={selectedNode.text_spec.font}
                    onChange={(e) =>
                      updateSelected('更换文字字体', (n) => {
                        n.text_spec!.font = e.target.value;
                      })
                    }
                    className="bg-[#1b1c1e] border border-[#383b3f] rounded px-2 py-1 text-[11px]"
                  >
                    {fonts.map((f) => (
                      <option key={f.id} value={f.id}>
                        {t(f.label)}
                      </option>
                    ))}
                  </select>

                  <button
                    onClick={() =>
                      updateSelected('切换横竖排版', (n) => {
                        n.text_spec!.vertical = !n.text_spec!.vertical;
                      })
                    }
                    className={`rounded border px-2 py-1 text-[11px] ${
                      selectedNode.text_spec.vertical
                        ? 'bg-[#2d423e] border-[#a4dfcf] text-[#a4dfcf]'
                        : 'bg-[#1b1c1e] border-[#383b3f]'
                    }`}
                  >
                    {selectedNode.text_spec.vertical ? t('竖排汉字') : t('横排排版')}
                  </button>
                </div>

                <div className="grid grid-cols-3 gap-2">
                  <label className="text-[10px] text-[#9fa2a6]">
                    {t('文字色')}
                    <input
                      type="color"
                      value={selectedNode.text_spec.fill.slice(0, 7)}
                      onChange={(e) =>
                        updateSelected('修改文字颜色', (n) => {
                          n.text_spec!.fill = e.target.value;
                        })
                      }
                      className="block w-full h-6 mt-0.5 bg-transparent"
                    />
                  </label>
                  <label className="text-[10px] text-[#9fa2a6]">
                    {t('描边色')}
                    <input
                      type="color"
                      value={selectedNode.text_spec.stroke.slice(0, 7)}
                      onChange={(e) =>
                        updateSelected('修改文字描边色', (n) => {
                          n.text_spec!.stroke = e.target.value;
                        })
                      }
                      className="block w-full h-6 mt-0.5 bg-transparent"
                    />
                  </label>
                  <label className="text-[10px] text-[#9fa2a6]">
                    {t('描边粗细')}
                    <input
                      type="number"
                      min={0}
                      max={40}
                      value={selectedNode.text_spec.stroke_width}
                      onChange={(e) =>
                        updateSelected('修改描边粗细', (n) => {
                          n.text_spec!.stroke_width = Math.max(0, Number(e.target.value));
                        })
                      }
                      className="block w-full bg-[#1b1c1e] border border-[#383b3f] rounded px-1.5 py-0.5 mt-0.5"
                    />
                  </label>
                </div>

                <label className="flex items-center gap-2 text-[11px]">
                  <input
                    type="checkbox"
                    checked={selectedNode.text_spec.plate}
                    onChange={(e) =>
                      updateSelected('切换标牌/车牌底板', (n) => {
                        n.text_spec!.plate = e.target.checked;
                      })
                    }
                  />
                  {t('启用带框标牌 / 车牌底板（如绿牌/黑底金框）')}
                </label>

                {selectedNode.text_spec.plate && (
                  <div className="grid grid-cols-3 gap-2 pl-2 border-l-2 border-[#a4dfcf]/40">
                    <label className="text-[10px] text-[#9fa2a6]">
                      {t('底板主色')}
                      <input
                        type="color"
                        value={selectedNode.text_spec.plate_fill.slice(0, 7)}
                        onChange={(e) =>
                          updateSelected('修改底板色', (n) => {
                            n.text_spec!.plate_fill = e.target.value;
                          })
                        }
                        className="block w-full h-6 mt-0.5"
                      />
                    </label>
                    <label className="text-[10px] text-[#9fa2a6]">
                      {t('底板渐变色')}
                      <input
                        type="color"
                        value={(selectedNode.text_spec.plate_gradient || '#46C96B').slice(0, 7)}
                        onChange={(e) =>
                          updateSelected('设置车牌渐变底色', (n) => {
                            n.text_spec!.plate_gradient = e.target.value;
                          })
                        }
                        className="block w-full h-6 mt-0.5"
                      />
                    </label>
                    <label className="text-[10px] text-[#9fa2a6]">
                      {t('边框色')}
                      <input
                        type="color"
                        value={selectedNode.text_spec.plate_border.slice(0, 7)}
                        onChange={(e) =>
                          updateSelected('修改标牌边框色', (n) => {
                            n.text_spec!.plate_border = e.target.value;
                          })
                        }
                        className="block w-full h-6 mt-0.5"
                      />
                    </label>
                  </div>
                )}
              </div>
            )}

            {/* Kind-Specific Panel 3: Parametric Shape / Stripe / Hazard Editor */}
            {selectedNode.kind === 'shape' && selectedNode.shape_spec && (
              <div className="space-y-2.5 border-t border-[#34363a] pt-3">
                <h3 className="dock-title text-xs font-semibold text-[#d8dadd]">{t('矢量图形')}</h3>
                <select
                  value={selectedNode.shape_spec.shape}
                  onChange={(e) =>
                    updateSelected('切换几何形状类型', (n) => {
                      if (n.shape_spec) {
                        n.shape_spec.shape = e.target.value as typeof n.shape_spec.shape;
                      }
                    })
                  }
                  className="w-full bg-[#1b1c1e] border border-[#383b3f] rounded px-2 py-1 text-[11px]"
                >
                  <option value="stripe">{t('纯色 / 渐变长条斜带')}</option>
                  <option value="hazard">{t('工程斜纹警示条')}</option>
                  <option value="double_line">{t('双平行边线')}</option>
                  <option value="chevron">{t('战术折角箭纹')}</option>
                  <option value="frame">{t('圆角装饰框')}</option>
                  <option value="circle">{t('圆形徽环')}</option>
                  <option value="roundel">{t('同心圆机徽')}</option>
                  <option value="star">{t('五角星徽')}</option>
                </select>

                <div className="grid grid-cols-2 gap-2">
                  <label className="text-[10px] text-[#9fa2a6]">
                    {t('主填充色')}
                    <input
                      type="color"
                      value={selectedNode.shape_spec.fill.slice(0, 7)}
                      onChange={(e) =>
                        updateSelected('修改形状主色', (n) => {
                          n.shape_spec!.fill = e.target.value;
                        })
                      }
                      className="block w-full h-6 mt-0.5"
                    />
                  </label>
                  <label className="text-[10px] text-[#9fa2a6]">
                    {t('渐变/交替副色')}
                    <input
                      type="color"
                      value={(selectedNode.shape_spec.fill_end || '#181C1E').slice(0, 7)}
                      onChange={(e) =>
                        updateSelected('修改形状副色', (n) => {
                          n.shape_spec!.fill_end = e.target.value;
                        })
                      }
                      className="block w-full h-6 mt-0.5"
                    />
                  </label>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <label className="text-[10px] text-[#9fa2a6]">
                    {t('描边色')}
                    <input
                      type="color"
                      value={(selectedNode.shape_spec.stroke || '#14181A').slice(0, 7)}
                      onChange={(e) =>
                        updateSelected('修改形状描边色', (n) => {
                          n.shape_spec!.stroke = e.target.value;
                          if (n.shape_spec!.stroke_width === 0) n.shape_spec!.stroke_width = 6;
                        })
                      }
                      className="block w-full h-6 mt-0.5"
                    />
                  </label>
                  <label className="text-[10px] text-[#9fa2a6]">
                    {t('描边粗细')}
                    <input
                      type="number"
                      min={0}
                      max={40}
                      value={selectedNode.shape_spec.stroke_width}
                      onChange={(e) =>
                        updateSelected('修改形状描边粗细', (n) => {
                          n.shape_spec!.stroke_width = Math.max(0, Number(e.target.value));
                        })
                      }
                      className="block w-full bg-[#1b1c1e] border border-[#383b3f] rounded px-1.5 py-0.5 mt-0.5"
                    />
                  </label>
                </div>

                {selectedNode.shape_spec.shape === 'hazard' && (
                  <label className="block text-[10px] text-[#b1b2b5]">
                    {t('警示条纹间距 ({0} px)', selectedNode.shape_spec.stripe_pitch)}
                    <input
                      type="range"
                      min={16}
                      max={180}
                      value={selectedNode.shape_spec.stripe_pitch}
                      onChange={(e) =>
                        updateSelected('调整警示斜纹间距', (n) => {
                          n.shape_spec!.stripe_pitch = Number(e.target.value);
                        })
                      }
                      className="w-full"
                    />
                  </label>
                )}
              </div>
            )}

            {/* Spatial Transform, Crop, Feather, Normal Falloff & Clean-Surface Score */}
            {selectedNode.kind !== 'folder' && selectedNode.kind !== 'fill_recolor' && (
              <div className="space-y-3 border-t border-[#34363a] pt-3">
                <div className="flex items-center justify-between gap-1">
                  <h3 className="dock-title text-xs font-semibold text-[#d8dadd]">{t('投影与羽化')}</h3>
                  <div className="flex items-center gap-2">
                    <button
                      disabled={selectedNode.locked || findingSpot}
                      onClick={async () => {
                        setFindingSpot(true);
                        try {
                          const w = selectedNode.width ?? 220;
                          const h = selectedNode.height ?? Math.round(w * 0.8);
                          const res = await api.recommendCleanPlacement({
                            camera: selectedNode.camera || state.camera,
                            view: selectedNode.view || state.viewName,
                            width: w,
                            height: h,
                            scope: selectedNode.scope || state.activeScope || '',
                            top_k: 1,
                          });
                          const current = useWorkbenchStore.getState();
                          if (current.project !== project || current.selectedId !== selectedId) return;
                          const best = res.recommendations?.[0];
                          if (!best?.valid) {
                            state.setStatus('没有足够的平整区域。请缩小图层或手动调整位置。');
                            return;
                          }
                          updateSelected('自动落到最佳净面', (n) => {
                            n.x = Math.round(best.center[0]);
                            n.y = Math.round(best.center[1]);
                          });
                          state.setStatus(
                            msg('已移至 ({0}, {1})，平整区域覆盖约 {2}%。可用 Ctrl+Z 撤销。', Math.round(best.center[0]), Math.round(best.center[1]), Math.round(best.overall_score))
                          );
                        } catch (err) {
                          state.setStatus(msg('自动落点失败，可手动拖动图层。{0}', diagnostic((err as Error).message)));
                        } finally {
                          setFindingSpot(false);
                        }
                      }}
                      className="text-[10px] text-[#c4b5fd] hover:underline flex items-center gap-0.5 disabled:opacity-40"
                      title={t('根据图层投影视角寻找平整区域。移动后可检查遮挡和接缝。')}
                    >
                      <Sparkles className="w-3 h-3" /> {findingSpot ? t('正在选点…') : t('自动落净面')}
                    </button>
                    <button
                      onClick={() => state.locateNodeCamera(selectedNode.id)}
                      className="text-[10px] text-[#a4dfcf] hover:underline flex items-center gap-0.5"
                    >
                      <RotateCcw className="w-3 h-3" /> {t('匹配投影机位')}
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-1.5">
                  <label className="text-[10px] text-[#9fa2a6]">
                    {t('宽度 px')}
                    <input
                      disabled={selectedNode.locked}
                      type="number"
                      min={8}
                      max={4800}
                      value={selectedNode.width ?? 200}
                      onChange={(e) =>
                        updateSelected('调整宽度', (n) => {
                          n.width = Math.max(8, Number(e.target.value));
                        })
                      }
                      className="w-full bg-[#1b1c1e] border border-[#383b3f] rounded px-1.5 py-1 mt-0.5"
                    />
                  </label>
                  <label className="text-[10px] text-[#9fa2a6]">
                    {t('高度 (空=等比)')}
                    <input
                      disabled={selectedNode.locked}
                      type="number"
                      placeholder={t('自动等比')}
                      value={selectedNode.height ?? ''}
                      onChange={(e) =>
                        updateSelected('调整非等比高度', (n) => {
                          n.height = e.target.value === '' ? null : Math.max(8, Number(e.target.value));
                        })
                      }
                      className="w-full bg-[#1b1c1e] border border-[#383b3f] rounded px-1.5 py-1 mt-0.5"
                    />
                  </label>
                  <label className="text-[10px] text-[#9fa2a6]">
                    {t('旋转角度 °')}
                    <input
                      disabled={selectedNode.locked}
                      type="number"
                      value={selectedNode.angle ?? 0}
                      onChange={(e) =>
                        updateSelected('调整旋转角度', (n) => {
                          n.angle = Number(e.target.value);
                        })
                      }
                      className="w-full bg-[#1b1c1e] border border-[#383b3f] rounded px-1.5 py-1 mt-0.5"
                    />
                  </label>
                </div>

                <label className="flex items-center gap-2 text-[11px]">
                  <input
                    disabled={selectedNode.locked}
                    type="checkbox"
                    checked={Boolean(selectedNode.mirror)}
                    onChange={(e) =>
                      updateSelected('切换沿中线几何镜像', (n) => {
                        n.mirror = e.target.checked;
                      })
                    }
                  />
                  {t('沿车体中线对称镜像（自动校验对侧配对表面）')}
                </label>

                {selectedNode.kind !== 'tile' && (
                  <div className="space-y-2 bg-[#1c1d1f] p-2 rounded border border-[#313337]">
                    <div className="text-[10px] font-medium text-[#b1b2b5]">
                      {t('非破坏性四边裁切与渐变羽化（消除立绘方贴纸硬边）')}
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <label className="text-[10px] text-[#9fa2a6]">
                        {t('下缘裁切 ({0}%)', Math.round((selectedNode.crop?.[2] ?? 0) * 100))}
                        <input
                          type="range"
                          min={0}
                          max={45}
                          value={Math.round((selectedNode.crop?.[2] ?? 0) * 100)}
                          onChange={(e) => {
                            const c = [...(selectedNode.crop || [0, 0, 0, 0])] as [
                              number,
                              number,
                              number,
                              number,
                            ];
                            c[2] = Number(e.target.value) / 100;
                            state.updateNodeSilent(selectedNode.id, { crop: c });
                          }}
                          {...rangeCommit(() => state.checkpointHistory('调整图层下缘裁切'))}
                          className="w-full"
                        />
                      </label>
                      <label className="text-[10px] text-[#9fa2a6]">
                        {t('下缘渐隐羽化 ({0}%)', Math.round((selectedNode.feather?.[2] ?? 0) * 100))}
                        <input
                          type="range"
                          min={0}
                          max={50}
                          value={Math.round((selectedNode.feather?.[2] ?? 0) * 100)}
                          onChange={(e) => {
                            const f = [...(selectedNode.feather || [0, 0, 0, 0])] as [
                              number,
                              number,
                              number,
                              number,
                            ];
                            f[2] = Number(e.target.value) / 100;
                            state.updateNodeSilent(selectedNode.id, { feather: f });
                          }}
                          {...rangeCommit(() => state.checkpointHistory('调整下缘渐隐羽化'))}
                          className="w-full"
                        />
                      </label>
                    </div>
                    <label className="block text-[10px] text-[#9fa2a6]">
                      {t('四周统一羽化 ({0}%)', Math.round((selectedNode.feather?.[0] ?? 0) * 100))}
                      <input
                        type="range"
                        min={0}
                        max={40}
                        value={Math.round((selectedNode.feather?.[0] ?? 0) * 100)}
                        onChange={(e) => {
                          const v = Number(e.target.value) / 100;
                          state.updateNodeSilent(selectedNode.id, { feather: [v, v, v, v] });
                        }}
                        {...rangeCommit(() => state.checkpointHistory('调整四周渐变羽化'))}
                        className="w-full"
                      />
                    </label>
                  </div>
                )}

                {/* 3D Normal Grazing Falloff */}
                <div>
                  <div className="flex justify-between text-[10px] text-[#b1b2b5]">
                    <span>{t('3D 弧面折角防拉丝衰减起始角')}</span>
                    <span className="text-[#a4dfcf] font-mono">
                      {selectedNode.normal_falloff?.[0] ?? 70}° → {selectedNode.normal_falloff?.[1] ?? 88}°
                    </span>
                  </div>
                  <input
                    type="range"
                    min={35}
                    max={88}
                    value={selectedNode.normal_falloff?.[0] ?? 70}
                    onChange={(e) => {
                      const start = Number(e.target.value);
                      state.updateNodeSilent(selectedNode.id, {
                        normal_falloff: [start, Math.max(start + 2, 88)],
                      });
                    }}
                    {...rangeCommit(() => state.checkpointHistory('调整法线防拉丝衰减阈值'))}
                    className="w-full"
                  />
                </div>

                {/* 1-Click Clean-Surface & Readability Score */}
                <button
                  onClick={async () => {
                    try {
                      const res = await api.scorePlacement({
                        scope: selectedNode.scope || '',
                        view: selectedNode.view || '右侧',
                        camera: selectedNode.camera,
                        x: selectedNode.x,
                        y: selectedNode.y,
                        width: selectedNode.width || 220,
                        height: selectedNode.height || selectedNode.width || 220,
                        angle: selectedNode.angle || 0,
                      });
                      const current = useWorkbenchStore.getState();
                      if (current.project === project && current.selectedId === selectedId) {
                        useWorkbenchStore.setState({ placementScore: res });
                      }
                    } catch (err) {
                      state.setStatus(msg('净面评估失败：{0}', diagnostic((err as Error).message)));
                    }
                  }}
                  className="w-full py-1.5 rounded bg-[#283835] hover:bg-[#314743] border border-[#a4dfcf]/50 text-[#a4dfcf] flex items-center justify-center gap-1.5 font-medium"
                >
                  <Sparkles className="w-3.5 h-3.5" /> {t('检查落点与可读性')}
                </button>

                {placementScore && (
                  <div className="p-2.5 rounded bg-[#192220] border border-[#3a5952] space-y-1.5 text-[11px]">
                    <div className="flex items-center justify-between font-semibold">
                      <span className="text-[#f4f4f2]">{t('多视角净面综合评分')}</span>
                      <span
                        className={
                          placementScore.overall_score >= 80
                            ? 'text-[#a4dfcf]'
                            : placementScore.overall_score >= 60
                            ? 'text-amber-300'
                            : 'text-red-400'
                        }
                      >
                        {placementScore.overall_score} / 100
                      </span>
                    </div>
                    {placementScore.warnings.length === 0 ? (
                      <div className="text-[#a4dfcf]">{t('核心区通过遮挡、UV 和分辨率检查。')}</div>
                    ) : (
                      <ul className="list-disc pl-4 space-y-0.5 text-amber-200/90 text-[10px]">
                        {placementScore.warnings.map((w, i) => (
                          <li key={i}>{t(diagnostic(w))}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* Dagor Engine _n PBR Material Preset & Sliders */}
            <div className="space-y-2 border-t border-[#34363a] pt-3">
              <div className="flex items-center justify-between">
                <h3 className="dock-title text-xs font-semibold text-[#d8dadd]">{t('材质反光 (_n)')}</h3>
                {!anyHasNormalMap && (
                  <span className="text-[10px] text-[#8a8d92]" title={t('从游戏选车提取模板可获得完整 _n 法线贴图')}>
                    {t('仅视口高光预览')}
                  </span>
                )}
              </div>

              <select
                aria-label={t('材质反光预设')}
                value={selectedNode.material?.mode || 'inherit'}
                onChange={(e) => {
                  const chosen = MATERIAL_PRESETS.find((p) => p.mode === e.target.value) || MATERIAL_PRESETS[0];
                  updateSelected(msg('切换材质质感至「{0}」', msg(chosen.label)), (n) => {
                    n.material = { mode: chosen.mode, smoothness: chosen.s, metalness: chosen.m };
                  });
                }}
                className="w-full bg-[#1b1c1e] border border-[#383b3f] rounded px-2 py-1 text-[11px]"
              >
                {MATERIAL_PRESETS.map((p) => (
                  <option key={p.mode} value={p.mode}>
                    {t(p.label)}
                  </option>
                ))}
              </select>

              {selectedNode.material?.mode && selectedNode.material.mode !== 'inherit' && (
                <div className="grid grid-cols-2 gap-2 pt-1">
                  <label className="text-[10px] text-[#9fa2a6]">
                    {t('光滑度 R ({0}%)', Math.round(selectedNode.material.smoothness * 100))}
                    <input
                      type="range"
                      min={0}
                      max={100}
                      value={Math.round(selectedNode.material.smoothness * 100)}
                      onChange={(e) =>
                        state.updateNodeSilent(selectedNode.id, {
                          material: {
                            ...selectedNode.material,
                            smoothness: Number(e.target.value) / 100,
                          },
                        })
                      }
                      {...rangeCommit(() => state.checkpointHistory('微调材质光滑度'))}
                      className="w-full"
                    />
                  </label>
                  <label className="text-[10px] text-[#9fa2a6]">
                    {t('金属度 B ({0}%)', Math.round(selectedNode.material.metalness * 100))}
                    <input
                      type="range"
                      min={0}
                      max={100}
                      value={Math.round(selectedNode.material.metalness * 100)}
                      onChange={(e) =>
                        state.updateNodeSilent(selectedNode.id, {
                          material: {
                            ...selectedNode.material,
                            metalness: Number(e.target.value) / 100,
                          },
                        })
                      }
                      {...rangeCommit(() => state.checkpointHistory('微调材质金属度'))}
                      className="w-full"
                    />
                  </label>
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </aside>
  );
};

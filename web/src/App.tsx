import React, { useEffect, useLayoutEffect, useState } from 'react';
import { Languages } from 'lucide-react';
import { api } from './api/client';
import { diagnostic, msg, translations, type LanguagePreference } from './i18n';
import { LeftDock } from './components/LeftDock';
import { RightDock } from './components/RightDock';
import { StageViewport } from './components/StageViewport';
import { TopBar } from './components/TopBar';
import { flushWorkbenchSync, uid, useWorkbenchStore } from './store/useWorkbenchStore';

export const App: React.FC = () => {
  const state = useWorkbenchStore();
  const t = translations[state.language];
  const status = t(state.statusMessage);
  const { ready, busy, leftCollapsed, rightCollapsed, vehicleMeta, pendingProposal, pendingNode } = state;
  const [draggingFile, setDraggingFile] = useState(false);
  const [savingLanguage, setSavingLanguage] = useState(false);
  const [connection, setConnection] = useState<'ok' | 'retrying' | 'failed' | 'changed'>('ok');
  const [attempt, setAttempt] = useState(0);

  const changeLanguage = async (language: LanguagePreference) => {
    setSavingLanguage(true);
    try {
      const settings = await api.updateSettings({ language });
      useWorkbenchStore.setState({ language: settings.language, languagePreference: settings.language_preference });
    } catch (err) {
      state.setStatus(msg('保存语言设置失败：{0}', diagnostic((err as Error).message)));
    } finally {
      setSavingLanguage(false);
    }
  };

  useLayoutEffect(() => {
    document.documentElement.lang = state.language === 'zh' ? 'zh-CN' : 'en';
    // The launcher identifies this window before returning the first bootstrap.
    document.title = !ready && location.hash === '#desktop'
      ? `Livery Studio [${location.port}]`
      : t('战争雷霆智能涂装工作台 {0}', state.version).trim();
  }, [ready, state.language, state.version, t]);

  useEffect(() => {
    let stopped = false;
    let timer: number;
    let failures = 0;
    const connect = async () => {
      const current = useWorkbenchStore.getState();
      if (!current.ready) {
        await current.init();
        if (stopped) return;
        if (!useWorkbenchStore.getState().ready) {
          if (++failures >= 5) return setConnection('failed');
          setConnection('retrying');
          timer = window.setTimeout(connect, 500 * failures);
          return;
        }
      } else {
        try {
          const res = await api.pollLiveProposal();
          if (stopped) return;
          const s = useWorkbenchStore.getState();
          if (s.sessionId && res.session_id && res.session_id !== s.sessionId) return setConnection('changed');
          if (s.pendingProposal?.id !== res.pending_proposal?.id) {
            useWorkbenchStore.setState({ pendingProposal: res.pending_proposal });
          }
          // Resend the latest in-memory draft, never replay save/export actions.
          if (failures && s.sessionId && s.sessionId === res.session_id && s.dirty && !s.fileBusy && !res.pending_proposal) {
            await flushWorkbenchSync();
          }
        } catch {
          if (stopped) return;
          if (++failures >= 2) setConnection('retrying');
          timer = window.setTimeout(connect, 1200);
          return;
        }
      }
      if (stopped) return;
      failures = 0;
      setConnection('ok');
      timer = window.setTimeout(connect, 1200);
    };
    timer = window.setTimeout(connect, 0);
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [attempt]);

  useEffect(() => {
    if (!state.dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [state.dirty]);

  // Global DCC keyboard shortcuts
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target instanceof HTMLElement ? e.target : null;
      if (e.defaultPrevented || e.isComposing || target?.closest('dialog') || useWorkbenchStore.getState().fileBusy) return;
      const inInput = target?.isContentEditable || !!target?.closest('input, textarea, select');

      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !e.shiftKey && !inInput) {
        e.preventDefault();
        state.undo();
      } else if (
        ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y' && !inInput) ||
        ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === 'z' && !inInput)
      ) {
        e.preventDefault();
        state.redo();
      } else if (e.key === 'Escape') {
        if (!inInput) useWorkbenchStore.getState().cancelInteraction();
      } else if (e.key === 'Delete' && !inInput) {
        const sel = useWorkbenchStore.getState().selectedId;
        if (sel) state.deleteNode(sel);
      } else if (e.key === 'F11') {
        e.preventDefault();
        const bothHidden = leftCollapsed && rightCollapsed;
        useWorkbenchStore.setState({
          leftCollapsed: !bothHidden,
          rightCollapsed: !bothHidden,
        });
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [leftCollapsed, rightCollapsed]);

  const handleDropFiles = async (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDraggingFile(false);
    if (!state.ready || busy || state.fileBusy || document.querySelector('dialog[open]')) return;
    const files = Array.from(e.dataTransfer.files).filter((f) =>
      /\.(png|webp|jpe?g|tga|bmp)$/i.test(f.name)
    );
    if (!files.length) return;

    state.setBusy(true);
    let imported = 0;
    for (const file of files) {
      try {
        const buf = await file.arrayBuffer();
        const bytes = new Uint8Array(buf);
        let binary = '';
        for (let i = 0; i < bytes.length; i += 8192) {
          binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
        }
        const b64 = btoa(binary);
        const res = await api.uploadAssetBase64(file.name, b64);
        state.mergeImportedAssets(res.project);
        imported++;
        if (files.length === 1) {
          state.armNewLayer({
            id: uid('decal'),
            kind: 'decal',
            name: file.name.replace(/\.[^.]+$/, ''),
            visible: true,
            solo: false,
            locked: false,
            opacity: 1,
            blend_mode: 'normal',
            detail_preserve: 0.15,
            scope: state.activeScope || '',
            material: { mode: 'inherit', smoothness: 0.42, metalness: 0 },
            asset_id: res.asset.id,
            view: state.viewName,
            camera: [...state.camera],
            x: 800,
            y: 480,
            width: 240,
            height: null,
            angle: 0,
            flip_x: false,
            flip_y: false,
            mirror: false,
            crop: [0, 0, 0, 0],
            feather: [0, 0, 0, 0],
            normal_falloff: [70, 88],
          });
        }
      } catch (err) {
        state.setStatus(msg('拖入素材失败：{0}', diagnostic((err as Error).message)));
      }
    }
    if (files.length > 1) state.setStatus(msg('拖入 {0} 张，成功 {1} 张，失败 {2} 张。', files.length, imported, files.length - imported));
    state.setBusy(false);
  };

  return (
    <div
      onDragOver={(e) => {
        if (!e.dataTransfer.types.includes('Files')) return;
        e.preventDefault();
        setDraggingFile(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDraggingFile(false);
      }}
      onDrop={handleDropFiles}
      className="h-screen w-screen flex flex-col bg-[#171819] text-[#f4f4f2] overflow-hidden"
    >
      <TopBar />

      {ready && connection !== 'ok' && (
        <div role="alert" className="bg-[#382b18] text-[#ffdc98] px-4 py-2 text-sm text-center">
          {t(connection === 'changed' ? '本地引擎会话已更换，已暂停同步，请保留当前窗口。' : '连接已中断，正在自动重连。当前编辑已保留，请勿刷新。')}
        </div>
      )}
      {!ready ? (
        <div className="flex-1 flex flex-col items-center justify-center gap-3 text-sm text-[#a4dfcf]">
          {connection === 'retrying' ? t('暂时无法连接本地引擎，正在自动重连…') : status}
          {connection === 'failed' && (
            <button className="rounded bg-[#a4dfcf] px-4 py-2 text-[#171819]"
              onClick={() => { setConnection('retrying'); setAttempt(n => n + 1); }}>
              {t('重新连接')}
            </button>
          )}
        </div>
      ) : (
        <main inert={state.fileBusy} aria-busy={state.fileBusy || busy} className="flex-1 flex min-h-0 overflow-hidden">
          {!leftCollapsed && <LeftDock />}
          <StageViewport />
          {!rightCollapsed && <RightDock />}
        </main>
      )}

      {/* Bottom Global Status Bar */}
      <footer aria-label={t('工作台状态')} className="workbench-statusbar h-7 bg-[#1b201e] border-t border-[#373f3b] px-3 flex items-center justify-between gap-4 text-[11px] shrink-0 z-30">
        <div role="status" aria-atomic="true" className="min-w-0 flex flex-1 items-center gap-2 text-[#bac4be]">
          <span aria-hidden="true" className={`size-1.5 shrink-0 rounded-full ${busy ? 'animate-pulse bg-[#a4dfcf] motion-reduce:animate-none' : pendingNode || pendingProposal ? 'bg-[#dab679]' : 'bg-[#728a7d]'}`} />
          <span className="truncate" title={status}>{status}</span>
        </div>
        <div className="flex min-w-0 max-w-[60%] items-center gap-3 text-[#b7c8bd] tabular-nums">
          {vehicleMeta && (
            <span className="truncate">
              {t(
                '{0} · {1} 张贴图槽',
                state.language === 'en' && vehicleMeta.name_en ? vehicleMeta.name_en : vehicleMeta.name,
                vehicleMeta.parts.length
              )}
            </span>
          )}
          {state.version && <span className="shrink-0 border-l border-[#404943] pl-3 text-[#9aa69e]">v{state.version}</span>}
          <label className="flex shrink-0 items-center gap-1" title="界面语言 / Interface language">
            <Languages className="size-3.5" aria-hidden="true" />
            <select id="interface-language" aria-label="界面语言 / Interface language"
              className="h-6 rounded bg-[var(--shell)] px-1 text-[11px] hover:bg-[#303633] disabled:opacity-50"
              value={state.languagePreference} disabled={!ready || savingLanguage}
              onChange={e => void changeLanguage(e.target.value as LanguagePreference)}>
              <option value="auto">{t('跟随系统')}</option>
              <option value="zh" lang="zh-CN">简体中文</option>
              <option value="en" lang="en">English</option>
            </select>
          </label>
        </div>
      </footer>

      {/* Drag & Drop File Overlay */}
      {draggingFile && (
        <div className="fixed inset-0 bg-[#171819]/80 border-2 border-dashed border-[#a4dfcf] flex items-center justify-center z-50 pointer-events-none">
          <div className="text-base font-bold text-[#a4dfcf]">
            {t('松开以导入图片')}
          </div>
        </div>
      )}
    </div>
  );
};

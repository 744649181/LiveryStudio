import { useEffect, useRef, useState } from 'react';
import { ChevronLeft, LoaderCircle, Settings, Sparkles } from 'lucide-react';
import { api, engineUrl, type ModelConnection, type ModelConnectionDraft } from '../api/client';
import { diagnostic, msg, scopeLabel, translations } from '../i18n';
import { flushWorkbenchSync, useWorkbenchStore } from '../store/useWorkbenchStore';
import type { LiveProposal } from '../types';
import { CommandDialog, field, primaryButton, secondaryButton } from './CommandDialog';

type Page = 'settings' | 'request';
let backgroundRequestError = '';
const label = 'grid gap-1.5 font-medium';
const hint = 'text-[11px] leading-relaxed text-[#afb9b2]';
const phases: Record<string, string> = {
  observe: '分析车模、选区和素材', plan: '规划整车配色和构图', layout: '创建图层并定位主图',
  check: '检查遮挡和 UV 接缝', proof: '烘焙四视图校样', review: '模型正在复核初稿',
  refine: '验证修正后的落点', recheck: '模型正在复核修订稿', ready: '准备交付草稿',
  cancelled: '正在停止，等待当前请求结束…',
};

function ModelSettings({ saved, onSaved }: { saved: ModelConnection; onSaved: (settings: ModelConnection) => void }) {
  const t = useWorkbenchStore(s => translations[s.language]);
  const [protocol, setProtocol] = useState(saved.protocol);
  const [baseUrl, setBaseUrl] = useState(saved.base_url);
  const [model, setModel] = useState(saved.model);
  const [secret, setSecret] = useState('');
  const [removeKey, setRemoveKey] = useState(false);
  const [action, setAction] = useState<'test' | 'save' | null>(null);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const changedEndpoint = baseUrl.trim().replace(/\/+$/, '') !== saved.base_url.trim().replace(/\/+$/, '') || protocol !== saved.protocol;
  const hasSavedKey = saved.has_api_key && !changedEndpoint;
  const ready = Boolean(baseUrl.trim() && model.trim()) && !action;
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);

  const submit = async (which: 'test' | 'save') => {
    if (!ready) return;
    const draft: ModelConnectionDraft = { protocol, base_url: baseUrl.trim(), model: model.trim() };
    if (secret || removeKey || changedEndpoint) draft.api_key = secret;
    setMessage('');
    setError('');
    setAction(which);
    try {
      if (which === 'test') {
        await api.testModelSettings(draft);
        if (mounted.current) setMessage('连接成功，模型已响应。');
      } else {
        const result = await api.saveModelSettings(draft);
        if (mounted.current) onSaved(result);
      }
    } catch (err) {
      if (mounted.current) setError((err as Error).message);
    } finally {
      if (mounted.current) setAction(null);
    }
  };

  return (
    <form onSubmit={(e) => { e.preventDefault(); void submit('save'); }}
      onChange={() => { setMessage(''); setError(''); }}>
      <fieldset disabled={Boolean(action)} className="space-y-4">
        <label className={label}>{t('接口协议')}
          <select className={field} value={protocol} onChange={(e) => {
            setProtocol(e.target.value as ModelConnection['protocol']); setSecret('');
          }}>
            <option value="chat_completions">{t('OpenAI 兼容 · Chat Completions')}</option>
            <option value="responses">OpenAI · Responses</option>
            <option value="anthropic">Anthropic Messages · x-api-key</option>
            <option value="anthropic_bearer">Anthropic Messages · Bearer</option>
          </select>
        </label>
        <label className={label}>{t('接口地址')}
          <input className={field} type="url" required autoComplete="off" spellCheck={false}
            placeholder={protocol.startsWith('anthropic') ? 'https://api.anthropic.com' : 'https://api.example.com/v1'}
            value={baseUrl} onChange={(e) => { setBaseUrl(e.target.value); setSecret(''); }} />
        </label>
        <label className={label}>{t('模型 ID')}
          <input className={field} required spellCheck={false} autoComplete="off" placeholder={t('供应商或本地服务中的模型名称')}
            value={model} onChange={(e) => setModel(e.target.value)} />
        </label>
        <div className="space-y-1.5">
          <label className={label}>API Key
            <input className={field} type="password" autoComplete="new-password" spellCheck={false}
              placeholder={hasSavedKey && !removeKey ? t('已保存密钥，输入可替换') : t('免鉴权服务可留空')}
              value={secret} onChange={(e) => setSecret(e.target.value)} />
          </label>
          {hasSavedKey && !secret && (
            <button type="button" className="rounded px-1 py-1 text-[11px] text-[#badacf] underline underline-offset-2 focus-visible:outline-2"
              onClick={() => { setRemoveKey(!removeKey); setMessage(''); setError(''); }}>
              {removeKey ? t('将在保存后清除密钥 · 撤回') : t('清除已存密钥')}
            </button>
          )}
          {changedEndpoint && saved.has_api_key && <p className={hint}>{t('新接口需要重新输入密钥，免鉴权服务可留空。')}</p>}
        </div>
        {error && <p role="alert" className="break-words text-[#ffb1a4]">{t(diagnostic(error))}</p>}
        {message && <p role="status" className="text-[#a4dfcf]">{t(message)}</p>}
        <div className="flex flex-wrap justify-end gap-2 border-t border-[#39403c] pt-3">
          <button type="button" disabled={!ready} className={secondaryButton} onClick={(e) => {
            if (e.currentTarget.form?.reportValidity()) void submit('test');
          }}>{action === 'test' ? t('测试中…') : t('测试连接')}</button>
          <button type="submit" disabled={!ready} className={primaryButton}>{action === 'save' ? t('保存中…') : t('保存模型配置')}</button>
        </div>
      </fieldset>
    </form>
  );
}

export function DesignReview({ proposal, onClose }: { proposal: LiveProposal; onClose: () => void }) {
  const t = useWorkbenchStore(s => translations[s.language]);
  const { vision, fitted, reviews, checks, selection, anchored } = proposal.design!;
  const layers = proposal.preview_project?.nodes.at(-1)?.children || [];
  const [failed, setFailed] = useState(false);
  return (
    <CommandDialog title={t('整车校样与复核')} width="w-[780px]" returnTo="agent-review" onClose={onClose}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-[#a4dfcf]">{t(vision ? '视觉与几何复核' : '几何复核')}</span>
          <span className={hint}>{t('{0} 个新图层 · {1} 次模型调用', layers.length, reviews.length + 1)}</span>
        </div>
        <span className={hint}>{t('右侧、左侧、车顶、右前斜视')}</span>
      </div>
      {failed ? <p role="alert">{t('校样已过期。')}</p> :
        <img className="max-h-[40vh] w-full rounded-md border border-[#46514c] bg-[#181d1b] object-contain" width="1120" height="672"
          alt={t('右侧、左侧、车顶、右前斜视')} onError={() => setFailed(true)}
          src={engineUrl('/api/agent/design?proposal_id=' + encodeURIComponent(proposal.id))} />}
      <div className="space-y-2 break-words leading-relaxed">
        <p>{proposal.reason}</p>
        {selection && <p className={hint}>{t('选区含 {0} 个面板、{1} 个 UV 岛，区外共用 {2} 个纹素。', selection.panels, selection.uv_islands, selection.shared_texels)}
          {anchored !== null && t('已定位「{0}」。', layers[anchored]?.name)}</p>}
        {fitted > 0 && <p className={hint}>{t('已自动改善 {0} 个落点。', fitted)}</p>}
        {reviews.map((review, i) => <p key={i}>
          <span className="mr-2 font-semibold text-[#a4dfcf]">{t('复核 {0}', i + 1)}</span>{review.summary}
          <span className="ml-2 text-[#b5c2bd]">{t('修正 {0} 层', review.applied)}</span>
          {review.skipped > 0 && <span className="ml-2 text-[#f1cc91]">{t('保留 {0} 个评分更好的原落点', review.skipped)}</span>}
        </p>)}
      </div>
      <div className="divide-y divide-[#39433f] rounded-md border border-[#39433f] bg-[#1e2421] px-3">
        {checks.map(row => {
          const surfacePct = Math.round(row.metrics.focus_visible_ratio * 100);
          const overlapPct = Math.round((row.metrics.layer_overlap_ratio ?? 0) * 100);
          const hasOverlap = (row.metrics.layer_overlap_ratio ?? 0) > 0.01 && overlapPct > 0;
          const badgeTone = !row.valid || overlapPct >= 15
            ? 'text-[#ffb1a4]'
            : hasOverlap || row.warnings.length > 0
            ? 'text-[#f1cc91]'
            : 'text-[#a4dfcf]';
          return (
            <div className="space-y-1 py-2" key={row.index}>
              <div className="flex flex-wrap justify-between gap-1">
                <span className="break-all">{layers[row.index]?.name}</span>
                <span className={badgeTone}>
                  {hasOverlap
                    ? t('落点 {0}/100 · 表面可见 {1}% · 层间覆盖 {2}%', row.overall_score, surfacePct, overlapPct)
                    : t('落点 {0}/100 · 表面可见 {1}% · 层间无覆盖', row.overall_score, surfacePct)}
                </span>
              </div>
              {row.warnings.map((warning, i) => <p key={i} className="text-[11px] leading-relaxed text-[#e4c89d]">{t(diagnostic(warning))}</p>)}
            </div>
          );
        })}
      </div>
      <div className="flex justify-end"><button type="button" className={primaryButton} onClick={onClose}>{t('返回视口查看草稿')}</button></div>
    </CommandDialog>
  );
}

export function AgentDialog({ initialPage, returnTo, onClose, promptDraft }: {
  initialPage: Page; returnTo: string; onClose: () => void; promptDraft?: { current: string };
}) {
  const [page, setPage] = useState(initialPage);
  const [saved, setSaved] = useState<ModelConnection | null>(null);
  const [prompt, setPrompt] = useState(promptDraft?.current || '');
  const [error, setError] = useState('');
  const [loadAttempt, setLoadAttempt] = useState(0);
  const mounted = useRef(true);
  const state = useWorkbenchStore();
  const t = translations[state.language];
  const scope = state.comboDraft ?? state.activeScope;
  const [autonomous, setAutonomous] = useState(false);
  const [vision, setVision] = useState(false);
  const [anchor, setAnchor] = useState(true);
  const [assetId, setAssetId] = useState(state.selectedAssetId || '');
  const [job, setJob] = useState<{ id: string; phase: string } | null>(null);
  const assets = state.project?.assets || {};
  const art = assets[assetId];
  const hasScope = Boolean(scope?.length);
  const scopeName = (Array.isArray(scope) ? scope.map(s => t(scopeLabel(s))).join(state.language === 'zh' ? '、' : ', ')
    : t(scopeLabel(scope))) || t('整车');

  useEffect(() => {
    mounted.current = true;
    let live = true;
    api.modelSettings().then((result) => { if (live) setSaved(result); })
      .catch((err) => { if (live) setError((err as Error).message); });
    return () => { live = false; mounted.current = false; };
  }, [loadAttempt]);

  const watchingJob = useRef(false);
  useEffect(() => {
    if (state.modelRequestPending && initialPage === 'request') {
      watchingJob.current = true;
      let live = true;
      let timer: number;
      const poll = async () => {
        try {
          const result = await api.designStatus();
          if (live) setJob(result.job);
        } catch { /* The original request reports connection errors. */ }
        if (live) timer = window.setTimeout(poll, 650);
      };
      void poll();
      return () => { live = false; window.clearTimeout(timer); };
    }
    if (watchingJob.current) {
      watchingJob.current = false;
      setJob(null);
      if (state.pendingProposal) {
        onClose();
      } else if (backgroundRequestError) {
        setError(backgroundRequestError);
        backgroundRequestError = '';
      }
    }
  }, [state.modelRequestPending, initialPage, state.pendingProposal, onClose]);

  const send = async () => {
    if (!prompt.trim() || !saved?.base_url || !saved.model || useWorkbenchStore.getState().modelRequestPending || state.pendingProposal) return;
    setError('');
    backgroundRequestError = '';
    useWorkbenchStore.setState({ modelRequestPending: true, statusMessage: '模型正在生成涂装提案…' });
    try {
      const { revision } = await flushWorkbenchSync();
      const { proposal } = autonomous
        ? await api.designLivery(prompt.trim(), revision, art?.id || '', vision, hasScope && anchor)
        : await api.requestModelProposal(prompt.trim(), revision);
      if (promptDraft && promptDraft.current === prompt) promptDraft.current = '';
      useWorkbenchStore.setState({ pendingProposal: proposal, statusMessage: '涂装提案已生成，可在视口预览并决定是否接受。' });
      if (mounted.current) onClose();
    } catch (err) {
      const message = (err as Error).message;
      if (mounted.current) setError(message);
      else backgroundRequestError = message;
      state.setStatus(message.startsWith('已停止自主创作') ? message : msg('生成提案失败：{0}', diagnostic(message)));
    } finally {
      useWorkbenchStore.setState({ modelRequestPending: false });
      if (mounted.current) setJob(null);
    }
  };

  return (
    <CommandDialog title={page === 'settings' ? t('自定义大模型') : t('Agent 提案')} width="w-[480px]" returnTo={returnTo} onClose={onClose}>
      {!saved ? (
        error ? <div className="space-y-3"><p role="alert" className="text-[#ffb1a4]">{t(diagnostic(error))}</p>
          <button className={secondaryButton} onClick={() => { setError(''); setLoadAttempt(loadAttempt + 1); }}>{t('重新读取配置')}</button></div>
          : <p role="status" className={hint}>{t('正在读取模型配置…')}</p>
      ) : page === 'settings' ? (
        <>
          {initialPage === 'request' && <button className={secondaryButton} onClick={() => { setPage('request'); setError(''); }}>
            <ChevronLeft className="size-3.5" /> {t('返回提案')}
          </button>}
          <ModelSettings saved={saved} onSaved={(settings) => {
            setSaved(settings); state.setStatus('自定义模型配置已保存。');
            if (initialPage === 'request') setPage('request'); else onClose();
          }} />
        </>
      ) : state.modelRequestPending && job ? (
        <div className="space-y-4">
          <div role="status" className="flex items-center gap-2 font-medium text-[#a4dfcf]">
            <LoaderCircle className="size-4 animate-spin motion-reduce:animate-none" />
            {t(phases[job.phase] || '正在生成…')}
          </div>
          <p className={hint}>{t('关闭窗口后任务继续。停止会丢弃草稿，已发送的请求无法撤回。')}</p>
          <div className="flex justify-end gap-2">
            <button className={secondaryButton} disabled={job.phase === 'cancelled'} onClick={() => {
              void api.cancelDesign(job.id).catch(err => setError((err as Error).message));
            }}>{t('停止创作')}</button>
            <button className={primaryButton} onClick={onClose}>{t('后台继续')}</button>
          </div>
        </div>
      ) : (
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void send(); }}>
          <div className="grid grid-cols-2 gap-1 rounded-lg border border-[#3c4641] bg-[#191e1c] p-1">
            {[false, true].map(mode => (
              <button key={String(mode)} type="button" aria-pressed={mode === autonomous}
                className="inline-flex items-center justify-center gap-1.5 rounded-md px-2 py-2 font-semibold text-[#b7c4bf] hover:text-white aria-pressed:bg-[#32534b] aria-pressed:text-[#c0f4e3] focus-visible:outline-2 focus-visible:outline-[#a4dfcf]"
                onClick={() => { setAutonomous(mode); setError(''); }}>
                {mode && <Sparkles className="size-3.5" />}{t(mode ? 'AI 自主创作' : '单次提案')}
              </button>
            ))}
          </div>
          <div className="flex items-center justify-between gap-2 rounded-md border border-[#3d4842] bg-[#1e2421] px-3 py-2">
            <div className="min-w-0"><span className={hint}>{t('当前模型')}</span>
              <p className="break-all font-medium text-[#e7ede8]">{saved.model || t('尚未配置')}</p></div>
            <button type="button" className={secondaryButton} onClick={() => { setError(''); setPage('settings'); }}>
              <Settings className="size-3.5" /> {t('模型设置')}
            </button>
          </div>
          {autonomous ? <div className="space-y-3">
            <div className="flex items-end gap-3">
              <label className="grid min-w-0 flex-1 gap-1.5 font-medium">{t('整车主图 · 可选')}
                <select className={field} value={art ? assetId : ''} onChange={e => setAssetId(e.target.value)}>
                  <option value="">{t('仅用配色、图形和文字')}</option>
                  {Object.values(assets).map(a => <option key={a.id} value={a.id} disabled={a.missing}>{a.name}</option>)}
                </select>
              </label>
              {art && <img alt={art.name} className="size-12 rounded-md border border-[#47534d] bg-[#1b211f] object-contain"
                src={engineUrl('/api/texture/asset/' + encodeURIComponent(art.id) + '?thumb=1&sha=' + art.sha256)} />}
            </div>
            {hasScope && <label className="flex items-start gap-2 break-all leading-relaxed">
              <input type="checkbox" checked={anchor} onChange={e => setAnchor(e.target.checked)} className="mt-0.5 accent-[#a4dfcf]" />
              <span>{t('主图或首个标记优先放在选区，其余覆盖整车')} <span className={hint}>{scopeName}</span></span>
            </label>}
          </div> : <div className="flex items-start justify-between gap-2">
            <div className="min-w-0"><span className={hint}>{t('修改范围')}</span><p className="break-all">{scopeName}</p></div>
            <button type="button" className="smart-select-btn inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium shrink-0" onClick={() => { state.setActiveTool('agent_pick'); onClose(); }}>
              <Sparkles className="size-3.5" /> {t('智能选件')}
            </button>
          </div>}
          <label className={label}>{t(autonomous ? '整车设计要求' : '修改描述')}
            <textarea className={`${field} min-h-24 resize-y`} maxLength={4000} disabled={state.modelRequestPending}
              placeholder={t(autonomous ? '例如，深青色哑光底漆，亮橙斜带，左右两侧用白色编号 07，主图不要被文字遮挡。' : '例如，在选中的炮塔侧板加白色编号 07')} value={prompt} onChange={(e) => {
                setPrompt(e.target.value); setError(''); if (promptDraft) promptDraft.current = e.target.value;
              }} />
          </label>
          {autonomous ? <div className="space-y-2 rounded-md border border-[#3d4842] bg-[#1e2421] p-3">
            <label className="flex items-center gap-2 font-medium">
              <input type="checkbox" className="accent-[#a4dfcf]" checked={vision} onChange={e => setVision(e.target.checked)} />
              {t('允许发送图片给视觉模型复核')}
            </label>
            <p className={hint}>{t(vision
              ? '会发送包含现有涂装的四视图校样、所选主图缩略图及设计数据。请确认有权将这些内容交给模型。'
              : '仅发送描述、几何统计、主图配色和新增图层参数。四视图校样留在本机。')}</p>
            <p className={hint}>{t('规划、试排与复核共调用模型 2–3 次，可能产生费用。接受前不会修改工程。')}</p>
          </div> : <p className={hint}>{t('描述、选区和工程摘要将发送到已配置的模型。生成后可在视口预览。')}</p>}
          {error && <p role="alert" className="break-words text-[#ffb1a4]">{t(diagnostic(error))}</p>}
          {state.pendingProposal && <p role="status" className="text-[#e4ce98]">{t('请先接受或拒绝视口中的待审提议。')}</p>}
          <div className="flex justify-end border-t border-[#39403c] pt-3">
            <button type="submit" disabled={!saved.base_url || !saved.model || !prompt.trim() || state.busy || state.modelRequestPending || Boolean(state.pendingProposal)} className={primaryButton}>
              {state.modelRequestPending && <LoaderCircle className="size-3.5 animate-spin motion-reduce:animate-none" />}
              {state.modelRequestPending ? t('正在生成…') : t(autonomous ? '开始整车创作' : '生成提案')}
            </button>
          </div>
        </form>
      )}
    </CommandDialog>
  );
}

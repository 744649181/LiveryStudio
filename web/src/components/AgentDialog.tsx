import { useEffect, useRef, useState } from 'react';
import { ChevronLeft, LoaderCircle, Settings, Sparkles } from 'lucide-react';
import { api, type ModelConnection, type ModelConnectionDraft } from '../api/client';
import { diagnostic, msg, scopeLabel, translations } from '../i18n';
import { flushWorkbenchSync, useWorkbenchStore } from '../store/useWorkbenchStore';
import { CommandDialog, field, primaryButton, secondaryButton } from './CommandDialog';

type Page = 'settings' | 'request';
const label = 'grid gap-1.5 font-medium';
const hint = 'text-[11px] leading-relaxed text-[#afb9b2]';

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
  const scopeName = (Array.isArray(scope) ? scope.map(s => t(scopeLabel(s))).join(state.language === 'zh' ? '、' : ', ')
    : t(scopeLabel(scope))) || t('整车');

  useEffect(() => {
    mounted.current = true;
    let live = true;
    api.modelSettings().then((result) => { if (live) setSaved(result); })
      .catch((err) => { if (live) setError((err as Error).message); });
    return () => { live = false; mounted.current = false; };
  }, [loadAttempt]);

  const send = async () => {
    if (!prompt.trim() || !saved?.base_url || !saved.model || useWorkbenchStore.getState().modelRequestPending || state.pendingProposal) return;
    setError('');
    useWorkbenchStore.setState({ modelRequestPending: true, statusMessage: '模型正在生成涂装提案…' });
    try {
      const { revision } = await flushWorkbenchSync();
      const { proposal } = await api.requestModelProposal(prompt.trim(), revision);
      if (promptDraft && promptDraft.current === prompt) promptDraft.current = '';
      useWorkbenchStore.setState({ pendingProposal: proposal, statusMessage: '涂装提案已生成，可在视口预览并决定是否接受。' });
      if (mounted.current) onClose();
    } catch (err) {
      const message = (err as Error).message;
      if (mounted.current) setError(message);
      state.setStatus(msg('生成提案失败：{0}', diagnostic(message)));
    } finally {
      useWorkbenchStore.setState({ modelRequestPending: false });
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
      ) : (
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void send(); }}>
          <div className="flex items-center justify-between gap-2 rounded-md border border-[#3d4842] bg-[#1e2421] px-3 py-2">
            <div className="min-w-0"><span className={hint}>{t('当前模型')}</span>
              <p className="break-all font-medium text-[#e7ede8]">{saved.model || t('尚未配置')}</p></div>
            <button type="button" className={secondaryButton} onClick={() => { setError(''); setPage('settings'); }}>
              <Settings className="size-3.5" /> {t('模型设置')}
            </button>
          </div>
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0"><span className={hint}>{t('修改范围')}</span><p className="break-all">{scopeName}</p></div>
            <button type="button" className="smart-select-btn inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium shrink-0" onClick={() => { state.setActiveTool('agent_pick'); onClose(); }}>
              <Sparkles className="size-3.5" /> {t('智能选件')}
            </button>
          </div>
          <label className={label}>{t('修改描述')}
            <textarea className={`${field} min-h-24 resize-y`} maxLength={4000} disabled={state.modelRequestPending}
              placeholder={t('例如，在选中的炮塔侧板加白色编号 07')} value={prompt} onChange={(e) => {
                setPrompt(e.target.value); setError(''); if (promptDraft) promptDraft.current = e.target.value;
              }} />
          </label>
          <p className={hint}>{t('描述、选区和工程摘要将发送到已配置的模型。生成后可在视口预览。')}</p>
          {error && <p role="alert" className="break-words text-[#ffb1a4]">{t(diagnostic(error))}</p>}
          {state.pendingProposal && <p role="status" className="text-[#e4ce98]">{t('请先接受或拒绝视口中的待审提议。')}</p>}
          <div className="flex justify-end border-t border-[#39403c] pt-3">
            <button type="submit" disabled={!saved.base_url || !saved.model || !prompt.trim() || state.busy || state.modelRequestPending || Boolean(state.pendingProposal)} className={primaryButton}>
              {state.modelRequestPending && <LoaderCircle className="size-3.5 animate-spin motion-reduce:animate-none" />}
              {state.modelRequestPending ? t('正在生成…') : t('生成提案')}
            </button>
          </div>
        </form>
      )}
    </CommandDialog>
  );
}

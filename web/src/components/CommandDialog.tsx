import { useLayoutEffect, useRef, type ReactNode } from 'react';
import { X } from 'lucide-react';
import { translations } from '../i18n';
import { useWorkbenchStore } from '../store/useWorkbenchStore';

const dialogCloseButton = 'relative inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-[#b8bfbe] hover:bg-[#343b3a] hover:text-white active:bg-[#293632] focus-visible:outline-2 focus-visible:outline-[#a4dfcf] disabled:opacity-35 disabled:pointer-events-none';
export const secondaryButton = 'inline-flex min-h-8 items-center justify-center gap-1.5 rounded-md border border-[#434b48] bg-[#292e2c] px-3 text-xs font-medium text-[#e1e7e4] hover:border-[#64746d] hover:bg-[#333c38] active:bg-[#222925] focus-visible:outline-2 focus-visible:outline-[#a4dfcf] disabled:opacity-40 disabled:pointer-events-none';
export const primaryButton = 'inline-flex min-h-8 items-center justify-center gap-1.5 rounded-md bg-[#a4dfcf] px-3 text-xs font-semibold text-[#15221d] hover:bg-[#b8ebda] active:bg-[#88c9b6] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#a4dfcf] disabled:opacity-40 disabled:pointer-events-none';
export const field = 'min-w-0 rounded-md border border-[#444d48] bg-[#1a1e1c] px-2.5 py-2 text-[#edf1ef] placeholder:text-[#929c96] hover:border-[#637068] focus-visible:border-[#a4dfcf] focus-visible:outline-1 focus-visible:outline-[#a4dfcf]';

export function CommandDialog({ title, width, onClose, returnTo, children }: {
  title: string; width: string; onClose: () => void; returnTo: string; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const t = useWorkbenchStore(s => translations[s.language]);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    const opener = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (opener instanceof HTMLElement && opener.isConnected && opener !== document.body) {
        opener.focus();
      } else {
        document.getElementById(returnTo)?.focus();
      }
    };
  }, [returnTo]);
  return (
    <dialog ref={ref} aria-label={title}
      onCancel={(e) => { e.preventDefault(); onClose(); }}
      className={`workbench-dialog m-auto max-w-[calc(100vw-2rem)] max-h-[88vh] overflow-hidden open:flex open:flex-col rounded-xl border border-[#49514d] bg-[#242927] p-0 text-xs text-[#e4eae5] shadow-2xl backdrop:bg-black/60 ${width}`}>
      <div className="flex shrink-0 items-center justify-between border-b border-[#39403c] px-5 py-3">
        <h2 className="text-sm font-semibold text-[#f1f5f2]">{title}</h2>
        <button aria-label={t('关闭{0}', title)} title={t('关闭 (Esc)')} onClick={onClose} className={dialogCloseButton}>
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-5">{children}</div>
    </dialog>
  );
}

import { useEffect, useRef, type ReactNode } from 'react';
import { X } from 'lucide-react';

export function Dialog({ title, close, children, wide = false }: { title: string; close: () => void; children: ReactNode; wide?: boolean }) {
  const element = useRef<HTMLDialogElement>(null);
  useEffect(() => { const dialog = element.current!; dialog.showModal(); return () => { dialog.close(); }; }, []);
  return <dialog ref={element} className={'dialog ' + (wide ? 'wide' : '')} onCancel={close} onClick={event => { if (event.target === element.current) close(); }} aria-label={title}>
    <div className="dialog-header"><h2>{title}</h2><button aria-label="关闭" onClick={close}><X size={20} /></button></div>{children}
  </dialog>;
}

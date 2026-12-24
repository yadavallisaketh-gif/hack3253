import { type ReactNode, useEffect, useRef } from "react";

/** The page on a small screen. The browser's own dialog keeps the focus inside and closes on Esc. */
export function PageSheet({ children, onClose }: { children: ReactNode; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
  }, []);
  const close = () => dialog.current?.close(); // gives the focus back to the button that opened it

  return (
    <dialog
      ref={dialog}
      className="sheet"
      aria-label="The page of the filing"
      onClose={onClose}
      onClick={(event) => event.target === dialog.current && close()}
    >
      <div className="sheet-inside">
        <button type="button" className="button sheet-close" onClick={close}>
          Close
        </button>
        {children}
      </div>
    </dialog>
  );
}

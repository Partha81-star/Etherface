import { useEffect, useRef, useState, type ReactNode } from "react";
import { LoaderCircle, RefreshCw, Trash2, X } from "lucide-react";
import { reenrollMember, type Member } from "../../api/client";
import { readableError } from "../../utils/errors";
import { FaceCapture } from "../FaceCapture";

type ModalProps = {
  title: string;
  onClose: () => void;
  children: ReactNode;
  wide?: boolean;
};

export function Modal({ title, onClose, children, wide = false }: ModalProps) {
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    panelRef.current?.focus();
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
      previous?.focus();
    };
  }, [onClose]);

  return (
    <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div ref={panelRef} className={wide ? "modal-panel wide" : "modal-panel"} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1}>
        <div className="modal-heading">
          <h2>{title}</h2>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close dialog"><X size={17} /></button>
        </div>
        {children}
      </div>
    </div>
  );
}

type ConfirmProps = {
  member: Member;
  onCancel: () => void;
  onConfirm: () => Promise<void>;
};

export function EraseMemberDialog({ member, onCancel, onConfirm }: ConfirmProps) {
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      await onConfirm();
    } catch (caught) {
      setError(readableError(caught));
      setBusy(false);
    }
  }

  return (
    <Modal title="Erase member permanently" onClose={busy ? () => undefined : onCancel}>
      <p className="modal-copy">
        This deletes <strong>{member.full_name}</strong> ({member.member_code}), their face template and all active sessions.
        Past sign-in attempts stay in the audit log anonymously, and the ledger keeps an <em>erased</em> record with the member ID only.
      </p>
      <label className="field-label">
        <span>Type <code>{member.member_code}</code> to confirm</span>
        <input className="text-input" value={typed} onChange={(event) => setTyped(event.target.value.toUpperCase())} autoFocus />
      </label>
      {error && <p className="form-error mt-4" role="alert">{error}</p>}
      <div className="modal-actions">
        <button type="button" className="button-secondary" onClick={onCancel} disabled={busy}>Cancel</button>
        <button type="button" className="button-danger" onClick={confirm} disabled={busy || typed !== member.member_code}>
          {busy ? <LoaderCircle className="animate-spin" size={16} /> : <Trash2 size={16} />} Erase member
        </button>
      </div>
    </Modal>
  );
}

type ReenrollProps = {
  token: string;
  member: Member;
  onClose: () => void;
  onUpdated: (member: Member) => void;
};

export function ReenrollDialog({ token, member, onClose, onUpdated }: ReenrollProps) {
  const [image, setImage] = useState<File | null>(null);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    if (!image) return;
    setBusy(true);
    setError(null);
    try {
      onUpdated(await reenrollMember(token, member.id, image));
    } catch (caught) {
      setError(readableError(caught));
      setBusy(false);
    }
  }

  return (
    <Modal title={`Re-enroll face · ${member.member_code}`} onClose={busy ? () => undefined : onClose} wide>
      <p className="modal-copy">
        Capture a fresh front-facing photo of <strong>{member.full_name}</strong>. The new template replaces the old one immediately.
        {member.needs_reenrollment && " Their current template was made with an older face model, so they cannot sign in until this is done."}
      </p>
      <FaceCapture value={image} onChange={setImage} disabled={busy} title="Capture the member’s face" description="Front-facing, even lighting, one person in frame." />
      <label className="consent-check">
        <input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />
        <span><strong>Consent re-confirmed</strong><small>The member agreed to have their face template replaced.</small></span>
      </label>
      {error && <p className="form-error mt-4" role="alert">{error}</p>}
      <div className="modal-actions">
        <button type="button" className="button-secondary" onClick={onClose} disabled={busy}>Cancel</button>
        <button type="button" className="button-primary" onClick={submit} disabled={busy || !image || !consent}>
          {busy ? <LoaderCircle className="animate-spin" size={16} /> : <RefreshCw size={16} />} Replace face template
        </button>
      </div>
    </Modal>
  );
}

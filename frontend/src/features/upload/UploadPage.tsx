import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { docsApi } from "../../api/endpoints";
import { ApiError } from "../../api/client";
import { Spinner } from "../../components/Loading";
import { Disclaimer } from "../../components/Disclaimer";

const ALLOWED = ["application/pdf", "image/jpeg", "image/png"];

export function UploadPage() {
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [dischargeDate, setDischargeDate] = useState("");
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pick = (incoming: File | null) => {
    setError(null);
    if (!incoming) return;
    if (!ALLOWED.includes(incoming.type)) {
      setError("Please upload a PDF, JPEG, or PNG file.");
      return;
    }
    if (incoming.size > 20 * 1024 * 1024) {
      setError("Files must be under 20 MB.");
      return;
    }
    setFile(incoming);
  };

  const submit = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const doc = await docsApi.upload(file, dischargeDate || undefined);
      navigate(`/app/documents/${doc.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Upload failed. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <header>
        <p className="eyebrow">New document</p>
        <h1 className="mt-1 text-3xl font-extrabold text-ink-900">Upload your discharge summary</h1>
        <p className="mt-1 text-sm text-ink-500">
          A typed PDF works best. Photos are read with OCR. You can delete the document at any time.
        </p>
      </header>

      <div
        className={`card flex flex-col items-center justify-center gap-3 border-2 border-dashed p-10 text-center transition ${
          dragging ? "border-brand-500 bg-brand-50" : "border-black/10"
        }`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          pick(e.dataTransfer.files?.[0] || null);
        }}
      >
        <span className="grid h-14 w-14 place-items-center rounded-2xl bg-brand-100 text-2xl" aria-hidden="true">
          📄
        </span>
        {file ? (
          <>
            <p className="text-sm font-bold text-ink-900">{file.name}</p>
            <p className="text-xs text-ink-500">{(file.size / 1024 / 1024).toFixed(2)} MB · {file.type}</p>
            <div className="flex gap-2">
              <button className="btn-outline !py-2 text-xs" onClick={() => inputRef.current?.click()}>
                Choose another file
              </button>
              <button className="btn-ghost !py-2 text-xs text-red-600" onClick={() => setFile(null)}>
                Remove
              </button>
            </div>
          </>
        ) : (
          <>
            <p className="text-base font-semibold text-ink-900">Drag and drop your file here</p>
            <p className="text-xs text-ink-500">PDF, JPEG or PNG · up to 20 MB · max 30 pages</p>
            <button className="btn-primary !py-2.5" onClick={() => inputRef.current?.click()}>
              Choose a file
            </button>
          </>
        )}
        <input
          ref={inputRef}
          type="file"
          accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
          className="sr-only"
          onChange={(e) => pick(e.target.files?.[0] || null)}
        />
      </div>

      <div className="card space-y-4 p-5">
        <div>
          <label className="label" htmlFor="discharge_date">
            Discharge date (optional)
          </label>
          <input
            id="discharge_date"
            type="date"
            className="input max-w-xs"
            value={dischargeDate}
            onChange={(e) => setDischargeDate(e.target.value)}
          />
          <p className="mt-1 text-xs text-ink-500">
            Used only to place relative follow-ups ("after 7 days") on your calendar. It does not
            change what the document says.
          </p>
        </div>

        {error && (
          <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
            {error}
          </p>
        )}

        <button className="btn-primary w-full !py-3" disabled={!file || busy} onClick={submit}>
          {busy ? <Spinner /> : null} {busy ? "Uploading…" : "Upload and build my plan"}
        </button>
      </div>

      <div className="rounded-2xl bg-white p-5 ring-1 ring-black/5">
        <h2 className="text-sm font-bold text-ink-900">What happens next</h2>
        <ol className="mt-2 space-y-2 text-sm text-ink-700">
          {[
            "The text is read from every page (OCR for photos and scans).",
            "Medicines, follow-ups, diet, activity and warning signs are extracted with their exact source lines.",
            "Each detail is checked against the source. Unclear details are flagged for your care team, never guessed.",
            "Your plan opens automatically when it is ready.",
          ].map((line, i) => (
            <li key={line} className="flex gap-2">
              <span className="font-bold text-brand-600">{i + 1}.</span>
              {line}
            </li>
          ))}
        </ol>
      </div>

      <Disclaimer />
    </div>
  );
}

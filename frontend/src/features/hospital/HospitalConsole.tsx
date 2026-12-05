import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { hospitalApi } from "../../api/endpoints";
import { ApiError } from "../../api/client";
import { EmptyState, Spinner, Skeleton } from "../../components/Loading";
import { StatusBadge } from "../../components/StatusBadge";

interface Hospital {
  id: string;
  name: string;
  verification_status: string;
  membership_role: string;
}

export function HospitalConsole() {
  const [hospitals, setHospitals] = useState<Hospital[] | null>(null);
  const [documents, setDocuments] = useState<Record<string, unknown>[]>([]);
  const [doctors, setDoctors] = useState<Record<string, unknown>[]>([]);
  const [active, setActive] = useState<Hospital | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [flash, setFlash] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [patientName, setPatientName] = useState("");

  const load = useCallback(async () => {
    try {
      const res = await hospitalApi.mine();
      setHospitals(res.hospitals);
      setActive((prev) => prev || res.hospitals[0] || null);
      const docs = await hospitalApi.documents();
      setDocuments(docs.documents);
    } catch {
      setHospitals([]);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!active) return;
    hospitalApi.doctors(active.id).then((res) => setDoctors(res.doctors)).catch(() => setDoctors([]));
  }, [active]);

  const attest = async (doctorId: string) => {
    if (!active) return;
    setBusy(true);
    try {
      await hospitalApi.attest(active.id, doctorId);
      setFlash("Affiliation attested. The doctor still needs platform-admin licence verification.");
      const res = await hospitalApi.doctors(active.id);
      setDoctors(res.doctors);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not attest this doctor.");
    } finally {
      setBusy(false);
    }
  };

  const upload = async (file: File | null) => {
    if (!file || !active) return;
    setUploading(true);
    setError(null);
    try {
      const res = await hospitalApi.upload(file, active.id, patientName || "Ward patient");
      setFlash(`Uploaded. Processing started (${res.id.slice(0, 8)}…).`);
      setPatientName("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Upload failed.");
    } finally {
      setUploading(false);
    }
  };

  if (!hospitals) return <Skeleton className="h-40" />;

  if (hospitals.length === 0) {
    return (
      <EmptyState
        icon="🏥"
        title="No hospital linked yet"
        body="Your hospital registration is pending review, or your admin account is not yet active. You can check the status in settings."
        action={
          <Link to="/app/settings" className="btn-primary">
            Open settings
          </Link>
        }
      />
    );
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="eyebrow">Hospital console</p>
          <h1 className="mt-1 text-3xl font-extrabold text-ink-900">{active?.name}</h1>
          <p className="mt-1 flex items-center gap-2 text-sm text-ink-500">
            Verification: <StatusBadge status={active?.verification_status || "pending"} small />
          </p>
        </div>
        {hospitals.length > 1 && (
          <select
            className="input max-w-xs"
            value={active?.id}
            onChange={(e) => setActive(hospitals.find((h) => h.id === e.target.value) || null)}
            aria-label="Select hospital"
          >
            {hospitals.map((h) => (
              <option key={h.id} value={h.id}>
                {h.name}
              </option>
            ))}
          </select>
        )}
      </header>

      {active?.verification_status !== "verified" && (
        <p className="rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-800">
          Review features stay locked until a platform admin verifies the hospital's registration.
        </p>
      )}
      {flash && <p role="status" className="rounded-xl bg-brand-50 px-4 py-3 text-sm font-medium text-brand-800">{flash}</p>}
      {error && <p role="alert" className="rounded-xl bg-red-50 px-4 py-3 text-sm font-medium text-red-700">{error}</p>}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
        <section className="card p-5" aria-labelledby="docs-title">
          <div className="flex items-center justify-between">
            <h2 id="docs-title" className="section-title">
              Discharge documents
            </h2>
            <span className="text-xs text-ink-500">{documents.length} total</span>
          </div>
          {documents.length === 0 ? (
            <p className="mt-3 text-sm text-ink-500">Upload a patient's discharge summary to get started.</p>
          ) : (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full min-w-[520px] text-left text-sm">
                <thead>
                  <tr className="text-[11px] uppercase tracking-wide text-ink-500">
                    <th className="pb-2 font-semibold">File</th>
                    <th className="pb-2 font-semibold">Patient</th>
                    <th className="pb-2 font-semibold">Status</th>
                    <th className="pb-2 font-semibold">Flags</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-black/5">
                  {documents.map((doc) => (
                    <tr key={String(doc.id)}>
                      <td className="py-2.5 pr-3 font-medium text-ink-900">{String(doc.filename)}</td>
                      <td className="py-2.5 pr-3 text-ink-700">{String(doc.patient_name || "—")}</td>
                      <td className="py-2.5 pr-3">
                        <StatusBadge status={String(doc.status)} small />
                      </td>
                      <td className="py-2.5 text-ink-700">{Number(doc.open_flags || 0) || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <div className="space-y-5">
          <section className="card p-5" aria-labelledby="upload-title">
            <h2 id="upload-title" className="section-title">
              Upload for a patient
            </h2>
            <p className="mt-1 text-xs text-ink-500">
              Admitted patient without an account? Upload here. Only synthetic or permitted documents in
              this demo.
            </p>
            <label className="label mt-3" htmlFor="patient-name">
              Patient name (label only)
            </label>
            <input
              id="patient-name"
              className="input"
              value={patientName}
              onChange={(e) => setPatientName(e.target.value)}
              placeholder="Ward patient"
            />
            <label className="btn-outline mt-3 w-full cursor-pointer justify-center">
              {uploading ? <Spinner /> : "📄"} {uploading ? "Uploading…" : "Choose discharge file"}
              <input
                type="file"
                className="sr-only"
                accept=".pdf,.jpg,.jpeg,.png"
                onChange={(e) => upload(e.target.files?.[0] || null)}
                disabled={uploading}
              />
            </label>
          </section>

          <section className="card p-5" aria-labelledby="doctors-title">
            <h2 id="doctors-title" className="section-title">
              Doctors
            </h2>
            <ul className="mt-3 space-y-2">
              {doctors.map((doc) => {
                const attested = Boolean(doc.attested_at);
                return (
                  <li key={String(doc.user_id)} className="rounded-xl bg-sand-50 p-3 ring-1 ring-black/5">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <p className="text-sm font-bold text-ink-900">{String(doc.name)}</p>
                        <p className="text-[11px] text-ink-500">
                          {String(doc.registration_number || "No registration")} · {String(doc.council || "")}
                        </p>
                      </div>
                      <span className={`chip text-[10px] ${doc.doctor_status === "verified" ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}`}>
                        {String(doc.doctor_status || "pending")}
                      </span>
                    </div>
                    {!attested ? (
                      <button className="btn-outline mt-2 w-full !py-1.5 text-[11px]" disabled={busy} onClick={() => attest(String(doc.user_id))}>
                        Attest affiliation
                      </button>
                    ) : (
                      <p className="mt-2 text-[11px] font-semibold text-brand-700">✓ Affiliation attested</p>
                    )}
                  </li>
                );
              })}
              {doctors.length === 0 && <li className="text-sm text-ink-500">No doctors linked yet.</li>}
            </ul>
          </section>
        </div>
      </div>
    </div>
  );
}

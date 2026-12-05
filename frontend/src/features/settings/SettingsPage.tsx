import { useEffect, useState } from "react";
import { authApi, doctorApi, hospitalApi, metaApi } from "../../api/endpoints";
import { useAuth } from "../../auth/AuthContext";
import { ApiError } from "../../api/client";
import { Spinner } from "../../components/Loading";
import { Disclaimer } from "../../components/Disclaimer";

const CONSENT_LABELS: Record<string, string> = {
  terms: "Terms of use",
  data_processing: "Processing my discharge document",
  voice_assistant: "Voice assistant",
  transcript_storage: "Store voice conversation text",
  push_notifications: "Reminder notifications",
};

export function SettingsPage() {
  const { profile, refreshProfile } = useAuth();
  const [consentTexts, setConsentTexts] = useState<Record<string, string>>({});
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mfa, setMfa] = useState<{ secret: string; provisioning_uri: string } | null>(null);
  const [mfaCode, setMfaCode] = useState("");
  const [doctor, setDoctor] = useState<Record<string, unknown> | null>(null);
  const [hospitals, setHospitals] = useState<{ id: string; name: string; verification_status: string }[]>([]);
  const [regForm, setRegForm] = useState({ medical_registration_number: "", registration_council: "", hospital_id: "" });
  const [flash, setFlash] = useState<string | null>(null);

  useEffect(() => {
    metaApi.config().then((res) => setConsentTexts(res.consent_texts)).catch(() => undefined);
    if (profile?.role === "doctor") {
      doctorApi.me().then(setDoctor).catch(() => setDoctor(null));
      hospitalApi.mine().then((res) => setHospitals(res.hospitals)).catch(() => undefined);
    }
  }, [profile?.role]);

  const toggle = async (type: string, granted: boolean) => {
    setBusyKey(type);
    setError(null);
    try {
      if (granted) await authApi.withdrawConsent(type);
      else await authApi.grantConsent(type);
      await refreshProfile();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update the consent.");
    } finally {
      setBusyKey(null);
    }
  };

  const startMfa = async () => {
    setError(null);
    try {
      setMfa(await authApi.mfaEnroll());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start MFA setup.");
    }
  };

  const confirmMfa = async () => {
    try {
      await authApi.mfaVerify(mfaCode);
      setMfa(null);
      setMfaCode("");
      setFlash("Two-factor authentication is now on.");
      await refreshProfile();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That code is not valid.");
    }
  };

  const submitDoctorVerification = async () => {
    setError(null);
    try {
      await doctorApi.submitVerification({
        medical_registration_number: regForm.medical_registration_number,
        registration_council: regForm.registration_council,
        hospital_id: regForm.hospital_id || undefined,
      });
      setFlash("Registration submitted. Your hospital admin and a platform admin must each verify it.");
      setDoctor(await doctorApi.me());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not submit the registration.");
    }
  };

  if (!profile) return null;

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <header>
        <p className="eyebrow">Account</p>
        <h1 className="mt-1 text-3xl font-extrabold text-ink-900">Settings</h1>
      </header>

      <section className="card p-5">
        <h2 className="section-title">Profile</h2>
        <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wide text-ink-500">Name</dt>
            <dd className="mt-0.5 font-medium text-ink-900">{profile.full_name}</dd>
          </div>
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wide text-ink-500">Email</dt>
            <dd className="mt-0.5 font-medium text-ink-900">{profile.email}</dd>
          </div>
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wide text-ink-500">Role</dt>
            <dd className="mt-0.5 font-medium capitalize text-ink-900">{profile.role.replace("_", " ")}</dd>
          </div>
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wide text-ink-500">Preferred language</dt>
            <dd className="mt-0.5 font-medium text-ink-900">{profile.preferred_language || "en-IN"}</dd>
          </div>
        </dl>
      </section>

      <section className="card p-5">
        <h2 className="section-title">Consents</h2>
        <p className="mt-1 text-xs text-ink-500">
          You can withdraw any consent at any time. Withdrawing voice or transcript consent turns those
          features off immediately.
        </p>
        <ul className="mt-3 divide-y divide-black/5">
          {Object.keys(CONSENT_LABELS).map((type) => {
            const granted = profile.consents.includes(type);
            return (
              <li key={type} className="flex items-start justify-between gap-4 py-3">
                <div>
                  <p className="text-sm font-semibold text-ink-900">{CONSENT_LABELS[type]}</p>
                  <p className="mt-0.5 text-xs text-ink-500">{consentTexts[type] || "Consent text unavailable."}</p>
                </div>
                <button
                  className={`btn shrink-0 !px-3 !py-1.5 text-xs ${granted ? "bg-emerald-50 text-emerald-700" : "btn-outline"}`}
                  onClick={() => toggle(type, granted)}
                  disabled={busyKey === type || type === "terms"}
                  aria-pressed={granted}
                >
                  {busyKey === type ? <Spinner /> : granted ? "Granted ✓" : "Grant"}
                </button>
              </li>
            );
          })}
        </ul>
      </section>

      <section className="card p-5">
        <h2 className="section-title">Two-factor authentication</h2>
        {profile.mfa_enabled ? (
          <p className="mt-2 text-sm text-ink-700">
            Two-factor authentication is on. You will be asked for a code when signing in.
          </p>
        ) : (
          <>
            <p className="mt-1 text-xs text-ink-500">
              Required for doctors and administrators before reviewing patient data. Use any TOTP app.
            </p>
            {!mfa ? (
              <button className="btn-primary mt-3" onClick={startMfa}>
                Set up authenticator
              </button>
            ) : (
              <div className="mt-3 space-y-3">
                <p className="rounded-xl bg-sand-50 p-3 text-sm">
                  Manual key: <span className="font-mono font-semibold">{mfa.secret}</span>
                </p>
                <div className="flex gap-2">
                  <input
                    className="input max-w-40 tracking-[0.3em]"
                    inputMode="numeric"
                    maxLength={6}
                    placeholder="123456"
                    value={mfaCode}
                    onChange={(e) => setMfaCode(e.target.value.replace(/\D/g, ""))}
                  />
                  <button className="btn-primary" onClick={confirmMfa} disabled={mfaCode.length !== 6}>
                    Verify code
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </section>

      {profile.role === "doctor" && (
        <section className="card p-5">
          <h2 className="section-title">Medical registration</h2>
          <p className="mt-1 text-xs text-ink-500">
            Status:{" "}
            <span className="font-semibold text-ink-900">
              {String((doctor?.verification_status as string) || "pending")}
            </span>
            . A hospital admin attests affiliation; a platform admin verifies the licence.
          </p>
          <div className="mt-3 grid gap-3 sm:grid-cols-3">
            <input
              className="input"
              placeholder="Registration number"
              value={regForm.medical_registration_number}
              onChange={(e) => setRegForm((p) => ({ ...p, medical_registration_number: e.target.value }))}
              aria-label="Medical registration number"
            />
            <input
              className="input"
              placeholder="Council"
              value={regForm.registration_council}
              onChange={(e) => setRegForm((p) => ({ ...p, registration_council: e.target.value }))}
              aria-label="Registration council"
            />
            <select
              className="input"
              value={regForm.hospital_id}
              onChange={(e) => setRegForm((p) => ({ ...p, hospital_id: e.target.value }))}
              aria-label="Hospital"
            >
              <option value="">Select hospital</option>
              {hospitals.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.name}
                </option>
              ))}
            </select>
          </div>
          <button className="btn-primary mt-3" onClick={submitDoctorVerification}>
            Submit for verification
          </button>
        </section>
      )}

      {flash && <p role="status" className="rounded-xl bg-brand-50 px-4 py-3 text-sm font-medium text-brand-800">{flash}</p>}
      {error && <p role="alert" className="rounded-xl bg-red-50 px-4 py-3 text-sm font-medium text-red-700">{error}</p>}
      <Disclaimer />
    </div>
  );
}

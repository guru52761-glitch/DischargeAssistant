import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { homeForRole, useAuth } from "../../auth/AuthContext";
import { ApiError } from "../../api/client";
import { Logo } from "../../components/Logo";
import { Spinner } from "../../components/Loading";

type RoleChoice = "patient" | "doctor" | "hospital_admin";

const ROLE_CARDS: { value: RoleChoice; title: string; body: string }[] = [
  { value: "patient", title: "I am a patient", body: "Upload my discharge summary and get a recovery plan." },
  { value: "doctor", title: "I am a doctor", body: "Review flagged details for my hospital's patients." },
  { value: "hospital_admin", title: "I manage a hospital", body: "Register the hospital, add doctors, upload for patients." },
];

export function RegisterPage() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [role, setRole] = useState<RoleChoice>("patient");
  const [form, setForm] = useState({
    full_name: "",
    email: "",
    password: "",
    hospital_name: "",
    hospital_registration_number: "",
    hospital_registration_authority: "",
    medical_registration_number: "",
    registration_council: "",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((prev) => ({ ...prev, [key]: e.target.value }));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const payload: Record<string, unknown> = {
        full_name: form.full_name,
        email: form.email.trim(),
        password: form.password,
        role,
      };
      if (role === "hospital_admin") {
        payload.hospital_name = form.hospital_name;
        payload.hospital_registration_number = form.hospital_registration_number;
        payload.hospital_registration_authority = form.hospital_registration_authority;
      }
      if (role === "doctor") {
        payload.medical_registration_number = form.medical_registration_number;
        payload.registration_council = form.registration_council;
      }
      const user = await register(payload);
      navigate(homeForRole(user.role), { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create the account. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-sand-50">
      <header className="mx-auto flex max-w-5xl items-center justify-between px-4 py-5 sm:px-6">
        <Logo />
        <Link to="/login" className="btn-ghost">
          Sign in
        </Link>
      </header>
      <main className="mx-auto max-w-2xl px-4 pb-16 pt-4 sm:px-6">
        <h1 className="text-3xl font-extrabold text-ink-900">Create your account</h1>
        <p className="mt-1 text-sm text-ink-500">
          In this demonstration build, emails are pre-verified so you can start immediately.
        </p>

        <form className="mt-8 space-y-6" onSubmit={submit}>
          <fieldset>
            <legend className="label">I am signing up as</legend>
            <div className="grid gap-2 sm:grid-cols-3">
              {ROLE_CARDS.map((card) => (
                <label
                  key={card.value}
                  className={`cursor-pointer rounded-2xl border p-3 transition ${
                    role === card.value
                      ? "border-brand-500 bg-brand-50 ring-1 ring-brand-500"
                      : "border-black/10 bg-white hover:border-brand-300"
                  }`}
                >
                  <input
                    type="radio"
                    name="role"
                    className="sr-only"
                    checked={role === card.value}
                    onChange={() => setRole(card.value)}
                  />
                  <span className="block text-sm font-bold text-ink-900">{card.title}</span>
                  <span className="mt-1 block text-xs leading-relaxed text-ink-500">{card.body}</span>
                </label>
              ))}
            </div>
          </fieldset>

          <div className="card space-y-4 p-5">
            <div>
              <label className="label" htmlFor="full_name">
                Full name
              </label>
              <input id="full_name" className="input" required value={form.full_name} onChange={set("full_name")} placeholder="Ananya Shetty" />
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="label" htmlFor="email">
                  Email
                </label>
                <input id="email" type="email" className="input" required value={form.email} onChange={set("email")} placeholder="you@example.com" />
              </div>
              <div>
                <label className="label" htmlFor="password">
                  Password
                </label>
                <input
                  id="password"
                  type="password"
                  className="input"
                  required
                  minLength={10}
                  value={form.password}
                  onChange={set("password")}
                  placeholder="At least 10 characters"
                />
              </div>
            </div>

            {role === "hospital_admin" && (
              <div className="space-y-4 rounded-xl bg-sand-50 p-4 ring-1 ring-black/5">
                <p className="text-xs font-bold uppercase tracking-wide text-brand-700">Hospital details</p>
                <div>
                  <label className="label" htmlFor="hospital_name">Hospital name</label>
                  <input id="hospital_name" className="input" required value={form.hospital_name} onChange={set("hospital_name")} />
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className="label" htmlFor="reg_no">Registration number</label>
                    <input id="reg_no" className="input" required value={form.hospital_registration_number} onChange={set("hospital_registration_number")} />
                  </div>
                  <div>
                    <label className="label" htmlFor="reg_auth">Registration authority</label>
                    <input id="reg_auth" className="input" value={form.hospital_registration_authority} onChange={set("hospital_registration_authority")} />
                  </div>
                </div>
                <p className="text-xs text-ink-500">
                  A platform admin verifies the registration before review features unlock.
                </p>
              </div>
            )}

            {role === "doctor" && (
              <div className="space-y-4 rounded-xl bg-sand-50 p-4 ring-1 ring-black/5">
                <p className="text-xs font-bold uppercase tracking-wide text-brand-700">Medical registration</p>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className="label" htmlFor="med_reg">Registration number</label>
                    <input id="med_reg" className="input" value={form.medical_registration_number} onChange={set("medical_registration_number")} />
                  </div>
                  <div>
                    <label className="label" htmlFor="council">Registration council</label>
                    <input id="council" className="input" value={form.registration_council} onChange={set("registration_council")} />
                  </div>
                </div>
                <p className="text-xs text-ink-500">
                  Requires hospital attestation and platform-admin licence verification before you can review.
                </p>
              </div>
            )}

            {error && (
              <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
                {error}
              </p>
            )}
            <button className="btn-primary w-full !py-3" disabled={busy}>
              {busy ? <Spinner /> : null} {busy ? "Creating account…" : "Create account"}
            </button>
            <p className="text-center text-xs text-ink-500">
              By continuing you agree to the Terms of Use and to the processing of your discharge
              document as described in the privacy notice.
            </p>
          </div>
        </form>
      </main>
    </div>
  );
}

import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { homeForRole, useAuth } from "../../auth/AuthContext";
import { metaApi } from "../../api/endpoints";
import { ApiError } from "../../api/client";
import { Logo } from "../../components/Logo";
import { Spinner } from "../../components/Loading";
import type { DemoAccount } from "../../api/types";

export function LoginPage() {
  const { login, user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [totp, setTotp] = useState("");
  const [needsTotp, setNeedsTotp] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [demos, setDemos] = useState<DemoAccount[]>([]);

  useEffect(() => {
    if (user) navigate(homeForRole(user.role), { replace: true });
  }, [user, navigate]);

  useEffect(() => {
    metaApi
      .demoAccounts()
      .then((res) => setDemos(res.accounts))
      .catch(() => setDemos([]));
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const loggedIn = await login(email.trim(), password, needsTotp ? totp : undefined);
      const from = (location.state as { from?: string } | null)?.from;
      navigate(from || homeForRole(loggedIn.role), { replace: true });
    } catch (err) {
      if (err instanceof ApiError && err.code === "mfa_required") {
        setNeedsTotp(true);
        setError("Enter the 6-digit code from your authenticator app.");
      } else {
        setError(err instanceof ApiError ? err.message : "Could not sign in. Please try again.");
      }
    } finally {
      setBusy(false);
    }
  };

  const useDemo = (account: DemoAccount) => {
    setEmail(account.email);
    setPassword(account.password);
    setError(null);
  };

  return (
    <div className="grid min-h-screen bg-sand-50 lg:grid-cols-2">
      <div className="hidden flex-col justify-between bg-brand-800 p-10 text-brand-50 lg:flex">
        <Logo />
        <div>
          <h1 className="max-w-sm text-3xl font-extrabold leading-tight text-white">
            Your recovery plan, checked against the page it came from.
          </h1>
          <ul className="mt-6 space-y-3 text-sm text-brand-100">
            {[
              "Medicines with times that come from your document.",
              "Follow-ups and warning signs, always visible first.",
              "Unclear details flagged for your care team — never guessed.",
            ].map((line) => (
              <li key={line} className="flex gap-2">
                <span aria-hidden="true" className="text-brand-300">✓</span>
                {line}
              </li>
            ))}
          </ul>
        </div>
        <p className="text-xs text-brand-200">
          This assistant explains your discharge document. It does not replace your doctor.
        </p>
      </div>

      <div className="flex items-center justify-center px-4 py-10">
        <div className="w-full max-w-md">
          <div className="mb-8 lg:hidden">
            <Logo />
          </div>
          <h2 className="text-2xl font-extrabold text-ink-900">Welcome back</h2>
          <p className="mt-1 text-sm text-ink-500">Sign in to see your recovery plan.</p>

          <form className="mt-6 space-y-4" onSubmit={submit}>
            <div>
              <label className="label" htmlFor="email">
                Email
              </label>
              <input
                id="email"
                className="input"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
              />
            </div>
            <div>
              <label className="label" htmlFor="password">
                Password
              </label>
              <input
                id="password"
                className="input"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••"
              />
            </div>
            {needsTotp && (
              <div>
                <label className="label" htmlFor="totp">
                  Authenticator code
                </label>
                <input
                  id="totp"
                  className="input tracking-[0.3em]"
                  inputMode="numeric"
                  maxLength={6}
                  value={totp}
                  onChange={(e) => setTotp(e.target.value.replace(/\D/g, ""))}
                  placeholder="123456"
                />
              </div>
            )}
            {error && (
              <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
                {error}
              </p>
            )}
            <button className="btn-primary w-full !py-3" disabled={busy}>
              {busy ? <Spinner /> : null} {busy ? "Signing in…" : "Sign in"}
            </button>
          </form>

          <p className="mt-4 text-sm text-ink-500">
            New here?{" "}
            <Link to="/register" className="font-semibold text-brand-700 hover:underline">
              Create an account
            </Link>
          </p>

          {demos.length > 0 && (
            <div className="mt-8 rounded-2xl border border-dashed border-brand-200 bg-white p-4">
              <p className="text-xs font-bold uppercase tracking-wide text-brand-700">Demo accounts (development)</p>
              <p className="mt-1 text-xs text-ink-500">
                One click fills the form. All data is synthetic.
              </p>
              <div className="mt-3 grid gap-2">
                {demos.map((account) => (
                  <button
                    key={account.email}
                    type="button"
                    onClick={() => useDemo(account)}
                    className="flex items-center justify-between rounded-xl bg-sand-50 px-3 py-2 text-left text-sm ring-1 ring-black/5 hover:bg-brand-50"
                  >
                    <span>
                      <span className="font-semibold text-ink-900">{account.name}</span>
                      <span className="block text-[11px] text-ink-500">{account.email}</span>
                    </span>
                    <span className="chip bg-white text-brand-700 ring-1 ring-brand-100">Use</span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

import { useState, type ReactNode } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { useAuth, homeForRole } from "../auth/AuthContext";
import { Logo } from "../components/Logo";
import { Disclaimer } from "../components/Disclaimer";

const NAV: Record<string, { to: string; label: string; icon: string }[]> = {
  patient: [
    { to: "/app", label: "Home", icon: "🏠" },
    { to: "/app/upload", label: "New upload", icon: "⬆️" },
    { to: "/app/settings", label: "Settings", icon: "⚙️" },
  ],
  doctor: [
    { to: "/review", label: "Review queue", icon: "🩺" },
    { to: "/app/settings", label: "Settings", icon: "⚙️" },
  ],
  hospital_admin: [
    { to: "/hospital", label: "Hospital", icon: "🏥" },
    { to: "/app/settings", label: "Settings", icon: "⚙️" },
  ],
  platform_admin: [
    { to: "/admin", label: "Verifications", icon: "✅" },
    { to: "/app/settings", label: "Settings", icon: "⚙️" },
  ],
};

export function AppShell({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const role = user?.role || "patient";
  const links = NAV[role] || NAV.patient;

  const onLogout = async () => {
    await logout();
    navigate("/login");
  };

  return (
    <div className="min-h-screen bg-sand-50">
      <header className="sticky top-0 z-30 border-b border-black/5 bg-sand-50/85 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-4 sm:px-6">
          <div className="flex items-center gap-6">
            <Logo to={homeForRole(role)} />
            <nav className="hidden items-center gap-1 md:flex" aria-label="Main">
              {links.map((link) => (
                <NavLink
                  key={link.to}
                  to={link.to}
                  end={link.to === "/app" || link.to === "/review" || link.to === "/hospital" || link.to === "/admin"}
                  className={({ isActive }) =>
                    `rounded-lg px-3 py-1.5 text-sm font-semibold transition ${
                      isActive ? "bg-brand-100 text-brand-800" : "text-ink-500 hover:bg-black/5 hover:text-ink-900"
                    }`
                  }
                >
                  {link.label}
                </NavLink>
              ))}
            </nav>
          </div>
          <div className="flex items-center gap-2">
            <span className="hidden text-right text-xs leading-tight text-ink-500 sm:block">
              <span className="block font-semibold text-ink-900">{user?.full_name}</span>
              <span className="capitalize">{role.replace("_", " ")}</span>
            </span>
            <button className="btn-outline !px-3 !py-2 text-xs" onClick={onLogout}>
              Sign out
            </button>
            <button
              className="btn-outline !px-3 !py-2 text-xs md:hidden"
              aria-label="Open menu"
              onClick={() => setOpen((v) => !v)}
            >
              ☰
            </button>
          </div>
        </div>
        {open && (
          <nav className="border-t border-black/5 bg-white px-4 py-2 md:hidden" aria-label="Mobile">
            {links.map((link) => (
              <Link
                key={link.to}
                to={link.to}
                onClick={() => setOpen(false)}
                className="block rounded-lg px-3 py-2 text-sm font-semibold text-ink-700 hover:bg-black/5"
              >
                {link.label}
              </Link>
            ))}
          </nav>
        )}
      </header>
      <main className="mx-auto w-full max-w-6xl px-4 pb-16 pt-6 sm:px-6">{children}</main>
      <footer className="border-t border-black/5 bg-white/60">
        <div className="mx-auto flex max-w-6xl flex-col gap-2 px-4 py-6 sm:px-6 md:flex-row md:items-center md:justify-between">
          <Disclaimer />
          <p className="text-xs text-ink-500">Synthetic demo data · IGNITE 2.0 · PES College of Engineering, Mandya</p>
        </div>
      </footer>
    </div>
  );
}

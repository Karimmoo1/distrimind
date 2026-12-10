"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError, SESSION_EXPIRED_MESSAGE } from "@/lib/api";
import { demoAccounts } from "@/lib/demoAccounts";
import { readToken, saveSession } from "@/lib/session";

// Read at build time; off unless NEXT_PUBLIC_SHOW_DEMO_HINT=true.
const demo = demoAccounts(process.env.NEXT_PUBLIC_SHOW_DEMO_HINT);

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState("login");
  const [form, setForm] = useState({
    email: "",
    password: "",
    full_name: "",
    business_name: "",
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [expired, setExpired] = useState(false);

  useEffect(() => {
    if (readToken()) router.replace("/chat");
    // Read here, not with useSearchParams, so the page needs no Suspense boundary.
    setExpired(new URLSearchParams(window.location.search).get("expired") === "1");
  }, [router]);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      let tokens;
      if (mode === "login") {
        tokens = await api.login(form.email, form.password);
      } else {
        tokens = await api.signup({
          email: form.email,
          password: form.password,
          full_name: form.full_name,
          business_name: form.business_name,
        });
      }
      const user = await api.me(tokens.access_token);
      saveSession(tokens, user);
      router.replace("/chat");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to sign in");
    } finally {
      setBusy(false);
    }
  }

  function update(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
  }

  const signup = mode === "signup";

  return (
    <main className="auth-page">
      {/* Brand panel: what the product is, in a few calm lines. */}
      <section className="auth-brand" aria-label="About DistriMind">
        <div className="auth-wordmark">
          <img src="/logo-mark.svg" alt="" width={36} height={36} />
          <span>Distri<span className="sidebar-brand-accent">Mind</span></span>
        </div>
        <div className="auth-brand-body">
          <p className="auth-tagline">Your distribution, planned and approved in one place.</p>
          <ul className="auth-points">
            <li>Demand forecasts and stock alerts</li>
            <li>Delivery route planning</li>
            <li>Manager approval before anything changes</li>
          </ul>
        </div>
        <p className="auth-footer">DistriMind, a DEPI capstone project</p>
      </section>

      <section className="auth-form-side">
        <div className="auth-form">
          <h1>{signup ? "Create a retailer account" : "Sign in"}</h1>
          <p className="muted">
            {signup
              ? "Register your shop to order and track deliveries."
              : "Use your manager, sales rep or retailer account."}
          </p>
          {expired && !error && <div className="warning">{SESSION_EXPIRED_MESSAGE}</div>}
          {error && <div className="error">{error}</div>}
          <form onSubmit={submit}>
            {signup && (
              <>
                <label>Full name<input required autoComplete="name" value={form.full_name} onChange={(e) => update("full_name", e.target.value)} /></label>
                <label>Business name<input required autoComplete="organization" value={form.business_name} onChange={(e) => update("business_name", e.target.value)} /></label>
              </>
            )}
            <label>Email<input required type="email" autoComplete="email" value={form.email} onChange={(e) => update("email", e.target.value)} /></label>
            <label>
              Password
              <input
                required
                minLength={12}
                type="password"
                autoComplete={signup ? "new-password" : "current-password"}
                aria-describedby={signup ? "password-hint" : undefined}
                value={form.password}
                onChange={(e) => update("password", e.target.value)}
              />
            </label>
            {signup && <p id="password-hint" className="field-hint">At least 12 characters</p>}
            <div className="form-actions">
              <button className="primary" disabled={busy} type="submit">{busy ? "Please wait..." : signup ? "Create account" : "Sign in"}</button>
              <button
                type="button"
                className="link"
                disabled={busy}
                onClick={() => { setMode(signup ? "login" : "signup"); setError(""); }}
              >
                {signup ? "Back to sign in" : "Register as a retailer"}
              </button>
            </div>
          </form>
          {demo.length > 0 && !signup && (
            <details className="details demo-accounts">
              <summary>Demo accounts</summary>
              <p className="field-hint">Click an email to fill it in. Ask the team for the password.</p>
              <ul>
                {demo.map((item) => (
                  <li key={item.email}>
                    <span className="demo-role">{item.role}</span>
                    <button type="button" className="link" onClick={() => update("email", item.email)}>
                      {item.email}
                    </button>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      </section>
    </main>
  );
}

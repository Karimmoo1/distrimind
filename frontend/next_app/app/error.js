"use client";

export default function Error({ error, reset }) {
  return (
    <main className="shell">
      <section className="card">
        <h1>Something went wrong</h1>
        <p className="muted">{error?.message || "Unexpected application error."}</p>
        <button onClick={reset}>Try again</button>
      </section>
    </main>
  );
}

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { linksFor, roleTitle } from "../lib/roles";
import { clearSession, readUser } from "../lib/session";

// Pages without the sidebar: the login card and the redirecting home page.
const NO_SIDEBAR = new Set(["/", "/login"]);

export default function Nav() {
  const pathname = usePathname();
  // Read after the page loads: the server has no localStorage, so reading it
  // during render made the server HTML and the browser HTML differ
  // (a hydration warning). Read again on every page change (after sign-in).
  const [user, setUser] = useState(null);
  useEffect(() => {
    setUser(readUser());
  }, [pathname]);

  if (NO_SIDEBAR.has(pathname)) return null;

  return (
    <aside className="sidebar">
      <Link href="/chat" className="sidebar-brand">
        {/* The mark is decorative: the link's name is the wordmark text. */}
        <img src="/logo-mark.svg" alt="" width={28} height={28} />
        <span>Distri<span className="sidebar-brand-accent">Mind</span></span>
      </Link>
      <nav className="sidebar-nav" aria-label="Main">
        {linksFor(user).map((link) => {
          const active = pathname === link.href;
          return (
            <Link
              key={link.href}
              href={link.href}
              className={active ? "active" : ""}
              aria-current={active ? "page" : undefined}
            >
              {link.label}
            </Link>
          );
        })}
      </nav>
      {user && (
        <div className="sidebar-account">
          {/* Long emails are cut with "..."; the full one shows on hover. */}
          <span className="sidebar-email" title={user.email}>{user.email}</span>
          {roleTitle(user.role) && <span className="sidebar-role">{roleTitle(user.role)}</span>}
          <button
            type="button"
            className="sidebar-signout"
            onClick={() => { clearSession(); window.location.assign("/login"); }}
          >
            Sign out
          </button>
        </div>
      )}
    </aside>
  );
}

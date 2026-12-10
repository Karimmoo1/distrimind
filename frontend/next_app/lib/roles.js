/**
 * Which pages each role may open. The backend sends roles in upper case
 * ("MANAGER", see backend/app/auth/enums.py), so we compare in lower case.
 * This only hides links and pages: the API itself enforces every role.
 */

export const NAV_LINKS = [
  { href: "/chat", label: "Chat", roles: ["manager", "sales_rep", "retailer"] },
  { href: "/approvals", label: "Approvals", roles: ["manager"] },
  { href: "/dashboards", label: "Dashboards", roles: ["manager", "sales_rep"] },
  { href: "/retailer", label: "My orders", roles: ["retailer"] },
];

export function normalizeRole(role) {
  return typeof role === "string" && role.trim() ? role.trim().toLowerCase() : null;
}

const ROLE_TITLES = { manager: "Manager", sales_rep: "Sales rep", retailer: "Retailer" };

/** "MANAGER" -> "Manager", "SALES_REP" -> "Sales rep"; "" when unknown. */
export function roleTitle(role) {
  const key = normalizeRole(role);
  if (!key) return "";
  if (ROLE_TITLES[key]) return ROLE_TITLES[key];
  const text = key.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function hasRole(user, roles) {
  const role = normalizeRole(user?.role);
  return role !== null && roles.includes(role);
}

export function linksFor(user) {
  return NAV_LINKS.filter((link) => hasRole(user, link.roles));
}

export function canOpen(user, href) {
  const link = NAV_LINKS.find((item) => item.href === href);
  return link ? hasRole(user, link.roles) : false;
}

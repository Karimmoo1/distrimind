/**
 * Demo sign-in emails for the login page (emails only, never passwords).
 * Shown only when NEXT_PUBLIC_SHOW_DEMO_HINT is "true"; off by default.
 * The emails match backend/scripts/seed_database.py.
 */
const ACCOUNTS = [
  { role: "Manager", email: "manager@distrimin.local" },
  { role: "Sales rep", email: "salesrep01@distrimin.local" },
  { role: "Retailer", email: "retailer01@distrimin.local" },
];

export function demoAccounts(flag) {
  return flag === "true" ? ACCOUNTS.map((item) => ({ ...item })) : [];
}

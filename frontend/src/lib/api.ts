const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

export type MenuItem = { id: string; name: string; category: string; description: string; price_pkr: number; available: boolean };
export type CartLine = { menu_item_id: string; name: string; quantity: number; unit_price_pkr: number };
export type MenuOption = { id: string; name: string; price_pkr: number };

export async function getMenu(branch: string): Promise<MenuItem[]> {
  const response = await fetch(API_BASE + "/api/menu?branch=" + encodeURIComponent(branch));
  if (!response.ok) throw new Error("Could not load the menu");
  return (await response.json()).items;
}

export async function sendMessage(sessionId: string, sessionToken: string, message: string, branch: string, language: "en" | "roman_urdu" = "en") {
  const response = await fetch(API_BASE + "/api/chat", {
    method: "POST", headers: { "Content-Type": "application/json", "X-Session-Token": sessionToken },
    body: JSON.stringify({ session_id: sessionId, message, branch, language }),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "The waiter is temporarily unavailable");
  return data as { reply: string; cart: CartLine[]; subtotal_pkr: number; branch: string; stage: string; options?: MenuOption[] };
}

export async function getSession(sessionId: string, sessionToken: string) {
  const response = await fetch(API_BASE + "/api/session/" + encodeURIComponent(sessionId), { headers: { "X-Session-Token": sessionToken } });
  if (!response.ok) throw new Error("Could not restore your session");
  return response.json() as Promise<{ cart: CartLine[]; subtotal_pkr: number; history: {role: string; text: string}[]; branch: string; stage?: string }>;
}

export async function resetSession(sessionId: string, sessionToken: string) {
  await fetch(API_BASE + "/api/session/" + encodeURIComponent(sessionId) + "/reset", { method: "POST", headers: { "X-Session-Token": sessionToken } });
}

export async function getHealth() {
  const response = await fetch(API_BASE + "/api/health");
  return response.json() as Promise<{ status: string; database: boolean }>;
}
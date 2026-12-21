export const agentPage = "/training-assistant";

export function agentLoginPath(path) {
  return path === agentPage ? "/login?next=training-assistant" : "/login";
}

export function authLandingPath(pendingJoin, current) {
  if (pendingJoin) return "/space";
  const [path, query] = current.split("?");
  return path === "/login" && new URLSearchParams(query).get("next") === "training-assistant" ? agentPage : "/home";
}

export function assistantView(path, hasSession, hasWorkspace, actions) {
  if (path !== agentPage) return "panel";
  if (!hasSession) return "login";
  if (!hasWorkspace) return "no-workspace";
  return actions.includes("assistants.use") ? "full" : "forbidden";
}

export function assistantReturnPath(hash) {
  const path = (hash || "").replace(/^#/, "");
  return /^\/(?![/\\])[a-z][^\\#\r\n]*$/.test(path)
    && ![agentPage, "/login", "/register", "/setup", "/reset-password", "/join"].includes(path.split("?")[0])
    ? path : "/home";
}

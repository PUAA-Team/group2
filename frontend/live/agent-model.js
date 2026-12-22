// Only present the published destination's origin, never credentials or query strings.
export function modelRecipient(endpoint) {
  try {
    const value = new URL(endpoint);
    return value.protocol === "https:" ? value.host : "";
  } catch {
    return "";
  }
}

export function sameModelDestination(a, b) {
  return Boolean(a && b && a.endpoint === b.endpoint && a.model === b.model);
}

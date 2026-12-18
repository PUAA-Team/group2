export function hasJobReadAccess(actions = []) {
  return actions.includes("training.read") || actions.includes("services.read");
}

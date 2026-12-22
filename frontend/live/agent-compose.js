// Text is never a routing input. Capability hints do not replace backend ACLs or approvals.
export function assistantAvailability(model, actions) {
  return {
    providerReady: Boolean(model),
    mayProposeExperiment: ["datasets.read", "models.read", "training.read", "training.write"]
      .every(action => actions.includes(action)),
  };
}

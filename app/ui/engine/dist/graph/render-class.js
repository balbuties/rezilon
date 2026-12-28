// Render-class + alpha-mode: the small, closed, engine-owned vocabularies that carry
// pass integration for a style group. A group's shader graph is pure shading; these select
// how the engine wires that shading into the passes. Not user-extensible — this is where
// rendering correctness lives (stencil, cull, draw order, alpha test). See
// docs/style-groups-spec.md §5.
export const RENDER_CLASSES = [
    { id: "auto", label: "Standard", description: "Opaque or transparent, derived from material alpha." },
    { id: "eye", label: "Eye", description: "Stamps the see-through stencil; visible through hair.", pairsWith: "hair" },
    {
        id: "hair",
        label: "Hair",
        description: "Reads the eye stencil so eyes show through the silhouette.",
        pairsWith: "eye",
    },
];

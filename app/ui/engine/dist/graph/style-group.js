// Style groups — the user-facing unit of material styling. A group binds a set of
// materials to a shader graph (pure shading) plus the engine-owned pass-integration axes
// (renderClass + alphaMode). Each material belongs to at most one group; grouped
// materials render via the group's compiled-graph pipeline, ungrouped ones fall back to
// the hand-written preset path. See docs/style-groups-spec.md.
/** A colour dial's value: three finite numbers (a fourth, if sent, is ignored). */
export const isStyleColor = (v) => Array.isArray(v) && v.length >= 3 && v.slice(0, 3).every((x) => typeof x === "number" && Number.isFinite(x));
/** Two groups' dial records hold the same values. By key, not by JSON text: a
 *  host's record may come back from a store that reorders keys (Postgres
 *  jsonb), and the same dials in another order are not a change. */
export const sameStyleParams = (a, b) => {
    const ka = Object.keys(a ?? {});
    if (ka.length !== Object.keys(b ?? {}).length)
        return false;
    return ka.every((k) => {
        const x = a[k];
        const y = b?.[k];
        if (typeof x === "number" || typeof y === "number")
            return x === y;
        return Array.isArray(x) && Array.isArray(y) && x.length === y.length && x.every((c, i) => c === y[i]);
    });
};

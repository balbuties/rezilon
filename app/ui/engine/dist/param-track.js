import { bezierInterpolate } from "./animation";
const lerp = (a, b, k) => a + (b - a) * k;
/**
 * The value at `t`.
 *
 * Outside the track it HOLDS rather than extrapolating: a parameter that ran
 * off the end of its keys and kept going would leave the scene somewhere its
 * author never described, and the last key is the last thing they said.
 *
 * Keys must be sorted by `t` — setStyleParamTrack sorts on the way in, so this
 * can binary-search rather than scan, and a track with a thousand keys costs
 * the same per frame as one with four.
 */
export function sampleParamTrack(keys, t) {
    if (keys.length === 0)
        return null;
    if (keys.length === 1 || t <= keys[0].t)
        return keys[0].v;
    const last = keys[keys.length - 1];
    if (t >= last.t)
        return last.v;
    // The last key at or before t.
    let lo = 0;
    let hi = keys.length - 1;
    while (lo < hi) {
        const mid = (lo + hi + 1) >> 1;
        if (keys[mid].t <= t)
            lo = mid;
        else
            hi = mid - 1;
    }
    const a = keys[lo];
    const b = keys[lo + 1];
    const span = b.t - a.t;
    // Two keys at the same instant are a STEP, and the later one wins. Dividing
    // by the zero span would be a NaN written into a uniform every frame.
    if (span <= 0)
        return b.v;
    if (b.e === "hold")
        return a.v;
    const u = (t - a.t) / span;
    // Smoothstep: no jump in speed at either key, which is what makes a dial
    // that eases between two values read as a move rather than as a ramp.
    const k = b.b
        ? bezierInterpolate(b.b[0], b.b[2], b.b[1], b.b[3], u)
        : b.e === "ease"
            ? u * u * (3 - 2 * u)
            : u;
    if (typeof a.v === "number" && typeof b.v === "number")
        return lerp(a.v, b.v, k);
    // Mixed scalar and vector keys are an authoring mistake, not something to
    // guess at: hold the segment's start rather than inventing a conversion.
    if (typeof a.v === "number" || typeof b.v === "number")
        return a.v;
    return [lerp(a.v[0], b.v[0], k), lerp(a.v[1], b.v[1], k), lerp(a.v[2], b.v[2], k)];
}
/** Whether a freshly sampled value differs from the last one written. Tracks are
 *  evaluated every frame and most of them are flat most of the time, so this is
 *  what keeps a still scene from writing a uniform per parameter per frame. */
export function paramChanged(a, b) {
    if (a === null || b === null)
        return a !== b;
    if (typeof a === "number" || typeof b === "number")
        return a !== b;
    return a[0] !== b[0] || a[1] !== b[1] || a[2] !== b[2];
}

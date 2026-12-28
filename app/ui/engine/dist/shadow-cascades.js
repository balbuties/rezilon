import { Mat4, Vec3 } from "./math";
/**
 * ONE ATLAS, FOUR TILES, as the game's pipeline (and URP) lays its sun shadow
 * out: one depth texture, cascade i in tile (i mod 2, i div 2). One texture
 * means one binding for every reader — materials, ground, effects, particles —
 * and room in the same scheme for the local lights' shadows later.
 */
export const SHADOW_ATLAS_SIZE = 4096;
const TILE = SHADOW_ATLAS_SIZE / 2;
export const SHADOW_CASCADES = [0, 1, 2, 3].map((i) => ({
    mapSize: TILE,
    origin: [(i % 2) * TILE, Math.floor(i / 2) * TILE],
}));
/** How far past the camera's point of interest the inner cascade reaches, in
 *  world units: the dancer and the floor around her. Half the old two-map
 *  reach, which keeps her texel where it was at half the tile; the three
 *  outer cascades carry the rest of the room. */
export const NEAR_REACH = 20;
/** The cast's radius rounds up to this, in world units. The radius sets the
 *  texel, so following it exactly would swim every shadow edge with her arms. */
const SUBJECT_RADIUS_STEP = 2;
const HEAD_RADIUS_STEP = 0.5;
/** The deepest a cascade reaches along the view, in world units — the far
 *  plane's old cap, which is where every stage's shadows were fitted before. */
const SHADOW_FAR = 8000;
/**
 * Where each cascade's slice of the view starts and ends, as distances along
 * the view, inner to outer: every slice starts at the near plane and they
 * nest, the innermost ending just past the point of interest and the
 * outermost where the scene ends, the two between spaced evenly in ratio.
 * Nested rather than abutting so the invariant above holds: the outermost
 * box contains all of them, and the sampler takes the first that holds a point.
 */
export function cascadeSlices(view, bounds) {
    let farFit = view.near + 200;
    if (bounds) {
        let deepest = 0;
        for (let i = 0; i < 8; i++) {
            const cx = (i & 1 ? bounds.max : bounds.min)[0] - view.eye.x;
            const cy = (i & 2 ? bounds.max : bounds.min)[1] - view.eye.y;
            const cz = (i & 4 ? bounds.max : bounds.min)[2] - view.eye.z;
            deepest = Math.max(deepest, cx * view.forward.x + cy * view.forward.y + cz * view.forward.z);
        }
        farFit = deepest + 1;
    }
    // Never past SHADOW_FAR, whatever the camera's far plane: a stage's sky dome
    // a kilometre out is in the scene's bounds, and fitting the far cascade to it
    // would spread the stage's shadow map across the sky.
    farFit = Math.min(view.far, SHADOW_FAR, Math.max(view.near + 1, farFit));
    const first = Math.min(farFit, Math.max(view.near + 8, view.focus + NEAR_REACH));
    const n = SHADOW_CASCADES.length;
    const out = [];
    for (let i = 0; i < n; i++) {
        const end = i === n - 1 ? farFit : first * Math.pow(farFit / first, i / (n - 1));
        out.push([view.near, end]);
    }
    return out;
}
/** The bounding sphere of a frustum slice: on the view axis, at the depth that
 *  balances the near and far rectangles' corners. */
function sliceSphere(view, n, f) {
    const t = Math.tan(view.fov / 2);
    const k2 = t * t * (1 + view.aspect * view.aspect);
    let depth;
    let radius;
    if (k2 >= (f - n) / (f + n)) {
        depth = f;
        radius = f * Math.sqrt(k2);
    }
    else {
        depth = 0.5 * (f + n) * (1 + k2);
        radius = 0.5 * Math.sqrt((f - n) * (f - n) + 2 * (f * f + n * n) * k2 + (f + n) * (f + n) * k2 * k2);
    }
    const center = new Vec3(view.eye.x + view.forward.x * depth, view.eye.y + view.forward.y * depth, view.eye.z + view.forward.z * depth);
    return { center, radius };
}
const stepped = (s, step) => ({
    center: new Vec3(s.x, s.y, s.z),
    radius: Math.ceil(s.radius / step) * step,
});
/** How many cascades sit on the cast: none with nobody in the near slice, the
 *  figure's alone, or the head's and the figure's. */
export function castCascades(view, bounds) {
    const s = view.subject;
    if (!s || s.radius <= 0)
        return 0;
    const [n, f] = cascadeSlices(view, bounds)[0];
    const near = sliceSphere(view, n, f);
    const body = stepped(s, SUBJECT_RADIUS_STEP);
    if (Math.hypot(s.x - near.center.x, s.y - near.center.y, s.z - near.center.z) >= near.radius + body.radius)
        return 0;
    const h = view.head;
    return h && h.radius > 0 && stepped(h, HEAD_RADIUS_STEP).radius < body.radius ? 2 : 1;
}
/** The sphere each cascade fits, inner to outer: the view's slices, unless any
 *  of the cast is in the near one. Then the head and the figure go first, and
 *  the view keeps what is left. */
function cascadeFits(view, bounds) {
    const spheres = cascadeSlices(view, bounds).map(([n, f]) => sliceSphere(view, n, f));
    const onCast = castCascades(view, bounds);
    if (onCast === 0)
        return spheres;
    const body = stepped(view.subject, SUBJECT_RADIUS_STEP);
    return onCast === 2 ? [stepped(view.head, HEAD_RADIUS_STEP), body, spheres[1], spheres[3]] : [body, spheres[1], spheres[2], spheres[3]];
}
/** The eight corners of a slice, for tests and for the fit's own checks. */
export function sliceCorners(view, n, f) {
    const out = [];
    for (const d of [n, f]) {
        const h = d * Math.tan(view.fov / 2);
        const w = h * view.aspect;
        for (const sy of [-1, 1])
            for (const sx of [-1, 1])
                out.push({
                    x: view.eye.x + view.forward.x * d + view.right.x * w * sx + view.up.x * h * sy,
                    y: view.eye.y + view.forward.y * d + view.right.y * w * sx + view.up.y * h * sy,
                    z: view.eye.z + view.forward.z * d + view.right.z * w * sx + view.up.z * h * sy,
                });
    }
    return out;
}
/**
 * One cascade's view-projection: an orthographic box around the slice's
 * sphere (the slice's own unless `sphere` is given), snapped to the map's texel grid in the light's right/up plane so a
 * moving camera doesn't shimmer its shadow edges, and reaching along the light
 * from the nearest thing in the scene to the farthest, so everything that
 * could cast into the slice does.
 *
 * Writes the 16 floats into `out` at `offset` and returns `out`.
 */
export function fitShadowVP(view, slice, sunDirection, bounds, cascade, out, offset, sphere = sliceSphere(view, slice[0], slice[1])) {
    const dir = new Vec3(sunDirection.x, sunDirection.y, sunDirection.z);
    dir.normalize();
    const up = Math.abs(dir.y) > 0.99 ? new Vec3(0, 0, -1) : new Vec3(0, 1, 0);
    const right = Vec3.crossInto(up, dir, new Vec3(0, 0, 0)).normalize();
    const upv = Vec3.crossInto(dir, right, new Vec3(0, 0, 0));
    const { center, radius } = sphere;
    // A texel of the map, in world units; the radius is rounded up onto the
    // grid too, so the box's size does not drift with the fov by fractions.
    const texel = Math.max((2 * radius) / cascade.mapSize, 1e-4);
    const half = Math.ceil(radius / texel) * texel;
    const tr = Math.round(center.dot(right) / texel) * texel;
    const tu = Math.round(center.dot(upv) / texel) * texel;
    const td = center.dot(dir);
    const snapped = new Vec3(right.x * tr + upv.x * tu + dir.x * td, right.y * tr + upv.y * tu + dir.y * td, right.z * tr + upv.z * tu + dir.z * td);
    // Along the light: from the scene's nearest point to its farthest, with a
    // margin so a caster on the box's own face is not clipped. With nothing to
    // fit, the sphere itself.
    let zmin = td - half;
    let zmax = td + half;
    if (bounds) {
        for (let i = 0; i < 8; i++) {
            const z = (i & 1 ? bounds.max : bounds.min)[0] * dir.x + (i & 2 ? bounds.max : bounds.min)[1] * dir.y + (i & 4 ? bounds.max : bounds.min)[2] * dir.z;
            zmin = Math.min(zmin, z);
            zmax = Math.max(zmax, z);
        }
    }
    const margin = 2 + 0.02 * (zmax - zmin);
    const back = td - zmin + margin;
    const far = back + (zmax - td) + margin;
    const eye = new Vec3(snapped.x - dir.x * back, snapped.y - dir.y * back, snapped.z - dir.z * back);
    const viewM = Mat4.lookAt(eye, snapped, up);
    const proj = Mat4.orthographicLh(-half, half, -half, half, 1, far + 1);
    out.set(proj.multiply(viewM).values, offset);
    return out;
}
/** Every cascade's bounding sphere (centre, radius), inner to outer — the
 *  split spheres a game shader picks its cascade by (_CascadeShadowSplitSpheres). */
export function cascadeSpheres(view, bounds) {
    return cascadeFits(view, bounds);
}
/** Every cascade's view-projection in a row, inner to outer. */
export function buildShadowCascades(view, sunDirection, bounds, out) {
    const slices = cascadeSlices(view, bounds);
    const fits = cascadeFits(view, bounds);
    for (let i = 0; i < SHADOW_CASCADES.length; i++)
        fitShadowVP(view, slices[i], sunDirection, bounds, SHADOW_CASCADES[i], out, i * 16, fits[i]);
    return out;
}

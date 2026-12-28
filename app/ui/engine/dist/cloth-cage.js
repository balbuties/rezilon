// Cloth on a cage. PROTOTYPE (Engine.setCloth).
//
// What Blender's MMD users do to a skirt: the rig's grid of rigid bodies is
// turned into a low-poly cloth cage — one vertex a body, pinned along the
// waist — cloth is solved on the cage, and the skirt's bones follow it. The
// mesh, with every frill and layer, still rides its bones, so nothing tears.
//
// The cage here is built from what a PMX already carries, with no input:
//   vertex     a simulated rigid body of the garment, at its centre
//   pin        the head of each chain's first bone, carried by that bone's parent
//   structure  down each bone chain, and across chains along the rig's joints
//              (or to the nearest bodies of the same row where a rig has none)
//   shear      the diagonals of each cell
//   bend       every other vertex, down and across
// It collides with the model's other rigid bodies under the groups and masks
// the author set, and each bone is turned by the cage's cell around it: bones
// keep their length, as Blender's do.
import { RigidbodyShape, RigidbodyType } from "./physics/types";
export const DEFAULT_CLOTH_OPTIONS = {
    substeps: 8,
    stretch: 0,
    shear: 2e-5,
    bend: 2e-4,
    damping: 0.5,
    gravity: [0, -98, 0],
    thickness: 1,
    friction: 0.2,
    shape: 0.5,
    reach: 0,
};
export class ClothCage {
    constructor(input) {
        this.started = false;
        this.options = { ...DEFAULT_CLOTH_OPTIONS, ...input.options };
        const { bones, inverseBind, rigidbodies, joints, store, select } = input;
        const R = rigidbodies.length;
        this.parents = Int32Array.from(bones, (b) => b.parentIndex);
        // The garment's vertices: one simulated body a bone.
        const vertexOfBone = new Map();
        const vertexOfBody = new Int32Array(R).fill(-1);
        const body = [];
        for (let b = 0; b < R; b++) {
            const bone = rigidbodies[b].boneIndex;
            if (store.type[b] !== RigidbodyType.Dynamic || bone < 0 || !select(bone) || vertexOfBone.has(bone))
                continue;
            vertexOfBone.set(bone, body.length);
            vertexOfBody[b] = body.length;
            body.push(b);
        }
        const n = body.length;
        this.n = n;
        this.body = Int32Array.from(body);
        this.bone = Int32Array.from(body, (b) => rigidbodies[b].boneIndex);
        // Up each chain; a chain's first vertex hangs from a pin.
        const up = new Int32Array(n).fill(-1);
        const pinOf = []; // vertex each pin holds
        for (let i = 0; i < n; i++) {
            for (let p = bones[this.bone[i]].parentIndex; p >= 0; p = bones[p].parentIndex) {
                const above = vertexOfBone.get(p);
                if (above !== undefined) {
                    up[i] = above;
                    break;
                }
            }
        }
        for (let i = 0; i < n; i++) {
            if (up[i] < 0 && bones[this.bone[i]].parentIndex >= 0) {
                up[i] = n + pinOf.length;
                pinOf.push(i);
            }
        }
        const total = n + pinOf.length;
        this.total = total;
        this.up = up;
        const depth = new Int32Array(n);
        const depthOf = (i) => (depth[i] ? depth[i] : (depth[i] = up[i] >= 0 && up[i] < n ? depthOf(up[i]) + 1 : 1));
        for (let i = 0; i < n; i++)
            depthOf(i);
        this.depth = depth;
        this.order = Int32Array.from(Array.from({ length: n }, (_, i) => i).sort((a, b) => depth[a] - depth[b]));
        const down = new Int32Array(n).fill(-1);
        for (let i = 0; i < n; i++)
            if (up[i] >= 0 && up[i] < n && down[up[i]] < 0)
                down[up[i]] = i;
        this.down = down;
        // Rest places, and the bone that carries each: the parent of its chain's first bone.
        const rest = new Float32Array(total * 3);
        const carrier = new Int32Array(total).fill(-1);
        const bindHead = (bone, out, o) => {
            // translation of inverse(inverseBind): −Rᵀ·t
            const m = bone * 16;
            const tx = inverseBind[m + 12];
            const ty = inverseBind[m + 13];
            const tz = inverseBind[m + 14];
            out[o] = -(inverseBind[m] * tx + inverseBind[m + 1] * ty + inverseBind[m + 2] * tz);
            out[o + 1] = -(inverseBind[m + 4] * tx + inverseBind[m + 5] * ty + inverseBind[m + 6] * tz);
            out[o + 2] = -(inverseBind[m + 8] * tx + inverseBind[m + 9] * ty + inverseBind[m + 10] * tz);
        };
        for (let i = 0; i < n; i++) {
            const p = rigidbodies[body[i]].shapePosition;
            rest[i * 3] = p.x;
            rest[i * 3 + 1] = p.y;
            rest[i * 3 + 2] = p.z;
        }
        for (let k = 0; k < pinOf.length; k++) {
            bindHead(this.bone[pinOf[k]], rest, (n + k) * 3);
            carrier[n + k] = bones[this.bone[pinOf[k]]].parentIndex;
        }
        for (const i of this.order)
            carrier[i] = up[i] >= 0 ? carrier[up[i]] : -1;
        this.rest = rest;
        this.carrier = carrier;
        this.local = new Float32Array(total * 3);
        for (let p = 0; p < total; p++) {
            if (carrier[p] >= 0)
                transformPoint(inverseBind, carrier[p] * 16, rest, p * 3, this.local, p * 3);
            else
                this.local.set(rest.subarray(p * 3, p * 3 + 3), p * 3);
        }
        this.radius = new Float32Array(n);
        for (let i = 0; i < n; i++) {
            const b = body[i];
            const s = store.size;
            this.radius[i] = store.shape[b] === RigidbodyShape.Box ? Math.min(s[b * 3], s[b * 3 + 1], s[b * 3 + 2]) : s[b * 3];
        }
        // Across the chains: the rig's joints, then the nearest of the same row.
        const dist = (a, b) => hyp(rest[a * 3] - rest[b * 3], rest[a * 3 + 1] - rest[b * 3 + 1], rest[a * 3 + 2] - rest[b * 3 + 2]);
        const cross = Array.from({ length: n }, () => []);
        const link = (a, b) => {
            if (a === b || cross[a].includes(b))
                return false;
            cross[a].push(b);
            cross[b].push(a);
            return true;
        };
        let jointLinks = 0;
        let guessedLinks = 0;
        for (const j of joints) {
            const a = j.rigidbodyIndexA >= 0 && j.rigidbodyIndexA < R ? vertexOfBody[j.rigidbodyIndexA] : -1;
            const b = j.rigidbodyIndexB >= 0 && j.rigidbodyIndexB < R ? vertexOfBody[j.rigidbodyIndexB] : -1;
            if (a < 0 || b < 0 || up[a] === b || up[b] === a)
                continue;
            if (link(a, b))
                jointLinks++;
        }
        const rows = new Map();
        for (let i = 0; i < n; i++)
            rows.set(depth[i], [...(rows.get(depth[i]) ?? []), i]);
        const columnOf = (i) => (up[i] >= 0 && up[i] < n ? columnOf(up[i]) : i);
        for (const row of rows.values()) {
            for (const i of row) {
                if (cross[i].length >= 2)
                    continue;
                const near = row.filter((q) => q !== i && columnOf(q) !== columnOf(i)).sort((a, b) => dist(i, a) - dist(i, b));
                if (near.length === 0)
                    continue;
                const limit = dist(i, near[0]) * 1.6;
                for (const q of near) {
                    if (cross[i].length >= 2 || dist(i, q) > limit)
                        break;
                    if (link(i, q))
                        guessedLinks++;
                }
            }
        }
        // The two cross neighbours a bone's frame is taken from: the pair most opposed.
        this.side = new Int32Array(n * 2).fill(-1);
        for (let i = 0; i < n; i++) {
            const c = cross[i];
            if (c.length === 1)
                this.side[i * 2] = c[0];
            let best = 1;
            for (let a = 0; a < c.length; a++) {
                for (let b = a + 1; b < c.length; b++) {
                    let d = 0;
                    for (let k = 0; k < 3; k++)
                        d += (rest[c[a] * 3 + k] - rest[i * 3 + k]) * (rest[c[b] * 3 + k] - rest[i * 3 + k]);
                    d /= dist(i, c[a]) * dist(i, c[b]) || 1;
                    if (d < best) {
                        best = d;
                        this.side[i * 2] = c[a];
                        this.side[i * 2 + 1] = c[b];
                    }
                }
            }
        }
        // Springs.
        const seen = new Set();
        const edges = [];
        const kinds = [];
        const spring = (a, b, kind) => {
            if (a < 0 || b < 0 || a === b || (a >= n && b >= n))
                return;
            const k = a < b ? a * total + b : b * total + a;
            if (seen.has(k))
                return;
            seen.add(k);
            edges.push(a, b);
            kinds.push(kind);
        };
        for (let i = 0; i < n; i++)
            spring(i, up[i], 0);
        for (let i = 0; i < n; i++)
            for (const q of cross[i])
                spring(i, q, 0);
        for (let i = 0; i < n; i++) {
            for (const q of cross[i]) {
                spring(i, up[q], 1);
                spring(up[i], q, 1);
            }
        }
        for (let i = 0; i < n; i++) {
            if (up[i] >= 0 && up[i] < n)
                spring(i, up[up[i]], 2);
            const c = cross[i];
            for (let a = 0; a < c.length; a++)
                for (let b = a + 1; b < c.length; b++)
                    spring(c[a], c[b], 2);
        }
        this.edges = Uint32Array.from(edges);
        this.edgeKind = Uint8Array.from(kinds);
        this.edgeRest = new Float32Array(kinds.length);
        for (let e = 0; e < kinds.length; e++)
            this.edgeRest[e] = dist(edges[e * 2], edges[e * 2 + 1]);
        // Each bone's rest frame in the cage, its bind rotation, and its head in its parent's frame.
        this.restFrame = new Float32Array(n * 9);
        this.bindRot = new Float32Array(n * 9);
        this.head = new Float32Array(n * 3);
        const h = new Float32Array(3);
        for (let i = 0; i < n; i++) {
            this.frame(rest, i, this.restFrame, i * 9);
            const m = this.bone[i] * 16;
            // inverse of the inverse bind's rotation: its transpose (rigs are unscaled)
            for (let c = 0; c < 3; c++)
                for (let r = 0; r < 3; r++)
                    this.bindRot[i * 9 + c * 3 + r] = inverseBind[m + r * 4 + c];
            bindHead(this.bone[i], h, 0);
            const parent = bones[this.bone[i]].parentIndex;
            if (parent >= 0)
                transformPoint(inverseBind, parent * 16, h, 0, this.head, i * 3);
            else
                this.head.set(h, i * 3);
        }
        // Colliders: the model's other bodies some vertex is set to collide with.
        const colliders = [];
        for (let j = 0; j < R; j++) {
            if (vertexOfBody[j] >= 0)
                continue;
            for (let i = 0; i < n; i++) {
                const b = body[i];
                if (store.willCollideMask[b] & store.collisionGroup[j] && store.willCollideMask[j] & store.collisionGroup[b]) {
                    colliders.push(j);
                    break;
                }
            }
        }
        this.colliders = Int32Array.from(colliders);
        this.bodyFrom = new Float32Array(colliders.length * 7);
        this.bodyTo = new Float32Array(colliders.length * 7);
        this.x = new Float32Array(total * 3);
        this.v = new Float32Array(n * 3);
        this.prev = new Float32Array(n * 3);
        this.pinFrom = new Float32Array(pinOf.length * 3);
        this.pinTo = new Float32Array(pinOf.length * 3);
        this.target = new Float32Array(n * 3);
        this.stats = {
            vertices: n,
            pins: pinOf.length,
            structure: kinds.filter((k) => k === 0).length,
            shear: kinds.filter((k) => k === 1).length,
            bend: kinds.filter((k) => k === 2).length,
            jointLinks,
            guessedLinks,
            colliders: colliders.length,
            rows: rows.size,
            ms: 0,
        };
    }
    /** The bones the cage drives. */
    get drivenBones() {
        return this.bone;
    }
    getStats() {
        return { ...this.stats };
    }
    /** Start again from the rig's own shape at the next step (a seek, a reset). */
    reset() {
        this.started = false;
    }
    /**
     * One frame. `world` holds the bones as the animation and the physics left
     * them; the cage's bones are rewritten in place.
     */
    step(dt, world, inverseBind, store) {
        const t0 = performance.now();
        const { n, total, x, v, prev, options: o } = this;
        const pins = total - n;
        // Where the pins and the colliders are now; last frame's to move between.
        this.pinFrom.set(this.pinTo);
        let jump = 0;
        for (let k = 0; k < pins; k++) {
            const p = n + k;
            transformPoint(world[this.carrier[p]].values, 0, this.local, p * 3, this.pinTo, k * 3);
            if (this.started)
                jump = Math.max(jump, hyp(this.pinTo[k * 3] - this.pinFrom[k * 3], this.pinTo[k * 3 + 1] - this.pinFrom[k * 3 + 1], this.pinTo[k * 3 + 2] - this.pinFrom[k * 3 + 2]));
        }
        this.bodyFrom.set(this.bodyTo);
        for (let c = 0; c < this.colliders.length; c++) {
            const j = this.colliders[c];
            this.bodyTo.set(store.positions.subarray(j * 3, j * 3 + 3), c * 7);
            this.bodyTo.set(store.orientations.subarray(j * 4, j * 4 + 4), c * 7 + 3);
        }
        for (let i = 0; i < n; i++) {
            if (this.carrier[i] >= 0)
                transformPoint(world[this.carrier[i]].values, 0, this.local, i * 3, this.target, i * 3);
            else
                this.target.set(this.rest.subarray(i * 3, i * 3 + 3), i * 3);
        }
        // A cut (a scrub, a teleport): the cloth goes with the rig, at rest.
        if (!this.started || jump > 4) {
            this.pinFrom.set(this.pinTo);
            this.bodyFrom.set(this.bodyTo);
            x.set(this.target);
            v.fill(0);
            this.started = true;
        }
        const steps = dt > 0 ? Math.max(1, Math.round(o.substeps)) : 0;
        const h = steps ? Math.min(dt, 1 / 20) / steps : 0;
        const keep = Math.pow(1 - Math.min(Math.max(o.damping, 0), 0.999), h);
        const alpha = [o.stretch / (h * h), o.shear / (h * h), o.bend / (h * h)];
        const g = hyp(o.gravity[0], o.gravity[1], o.gravity[2]) || 1;
        const maxDepth = this.stats.rows || 1;
        for (let s = 1; s <= steps; s++) {
            const f = s / steps;
            for (let k = 0; k < pins; k++) {
                for (let a = 0; a < 3; a++)
                    x[(n + k) * 3 + a] = this.pinFrom[k * 3 + a] + (this.pinTo[k * 3 + a] - this.pinFrom[k * 3 + a]) * f;
            }
            for (let i = 0; i < n * 3; i++) {
                prev[i] = x[i];
                v[i] = (v[i] + o.gravity[i % 3] * h) * keep;
                x[i] += v[i] * h;
            }
            for (let e = 0; e < this.edgeRest.length; e++) {
                const a = this.edges[e * 2];
                const b = this.edges[e * 2 + 1];
                const wa = a < n ? 1 : 0;
                const wb = b < n ? 1 : 0;
                const dx = x[a * 3] - x[b * 3];
                const dy = x[a * 3 + 1] - x[b * 3 + 1];
                const dz = x[a * 3 + 2] - x[b * 3 + 2];
                const l = hyp(dx, dy, dz);
                if (l < 1e-9)
                    continue;
                const c = (l - this.edgeRest[e]) / ((wa + wb + alpha[this.edgeKind[e]]) * l);
                x[a * 3] -= dx * c * wa;
                x[a * 3 + 1] -= dy * c * wa;
                x[a * 3 + 2] -= dz * c * wa;
                x[b * 3] += dx * c * wb;
                x[b * 3 + 1] += dy * c * wb;
                x[b * 3 + 2] += dz * c * wb;
            }
            // The pull to the rig's own shape, and the farthest a vertex may leave it.
            for (let i = 0; i < n; i++) {
                const row = this.depth[i] / maxDepth;
                const i3 = i * 3;
                if (o.shape > 0) {
                    // a spring of compliance a sags a·g under gravity
                    const k = 1 / (1 + ((o.shape / g) * row) / (h * h));
                    for (let a = 0; a < 3; a++)
                        x[i3 + a] += (this.target[i3 + a] - x[i3 + a]) * k;
                }
                if (o.reach > 0) {
                    const dx = x[i3] - this.target[i3];
                    const dy = x[i3 + 1] - this.target[i3 + 1];
                    const dz = x[i3 + 2] - this.target[i3 + 2];
                    const l = hyp(dx, dy, dz);
                    const far = o.reach * this.depth[i];
                    if (l > far)
                        for (let a = 0; a < 3; a++)
                            x[i3 + a] = this.target[i3 + a] + (x[i3 + a] - this.target[i3 + a]) * (far / l);
                }
            }
            this.collide(f, store);
            for (let i = 0; i < n * 3; i++) {
                if (!Number.isFinite(x[i])) {
                    x[i] = prev[i];
                    v[i] = 0;
                }
                else
                    v[i] = (x[i] - prev[i]) / h;
            }
        }
        this.writeBones(world, inverseBind);
        this.stats.ms = performance.now() - t0;
    }
    collide(f, store) {
        const { n, x, prev, options: o } = this;
        for (let c = 0; c < this.colliders.length; c++) {
            const j = this.colliders[c];
            const A = this.bodyFrom;
            const B = this.bodyTo;
            const o7 = c * 7;
            const cx = A[o7] + (B[o7] - A[o7]) * f;
            const cy = A[o7 + 1] + (B[o7 + 1] - A[o7 + 1]) * f;
            const cz = A[o7 + 2] + (B[o7 + 2] - A[o7 + 2]) * f;
            let sign = A[o7 + 3] * B[o7 + 3] + A[o7 + 4] * B[o7 + 4] + A[o7 + 5] * B[o7 + 5] + A[o7 + 6] * B[o7 + 6] < 0 ? -1 : 1;
            let qx = A[o7 + 3] + (sign * B[o7 + 3] - A[o7 + 3]) * f;
            let qy = A[o7 + 4] + (sign * B[o7 + 4] - A[o7 + 4]) * f;
            let qz = A[o7 + 5] + (sign * B[o7 + 5] - A[o7 + 5]) * f;
            let qw = A[o7 + 6] + (sign * B[o7 + 6] - A[o7 + 6]) * f;
            sign = 1 / (hyp(qx, qy, qz, qw) || 1);
            qx *= sign;
            qy *= sign;
            qz *= sign;
            qw *= sign;
            const shape = store.shape[j];
            const sx = store.size[j * 3];
            const sy = store.size[j * 3 + 1];
            const sz = store.size[j * 3 + 2];
            const group = store.collisionGroup[j];
            const mask = store.willCollideMask[j];
            const bound = hyp(sx, sy, sz) + sy;
            for (let i = 0; i < n; i++) {
                const b = this.body[i];
                if (!(store.willCollideMask[b] & group && mask & store.collisionGroup[b]))
                    continue;
                const r = this.radius[i] * o.thickness;
                const i3 = i * 3;
                const wx = x[i3] - cx;
                const wy = x[i3 + 1] - cy;
                const wz = x[i3 + 2] - cz;
                if (Math.abs(wx) > bound + r || Math.abs(wy) > bound + r || Math.abs(wz) > bound + r)
                    continue;
                // into the collider's frame: q⁻¹·w
                let tx = 2 * (-qy * wz + qz * wy);
                let ty = 2 * (-qz * wx + qx * wz);
                let tz = 2 * (-qx * wy + qy * wx);
                const lx = wx + qw * tx + (-qy * tz + qz * ty);
                const ly = wy + qw * ty + (-qz * tx + qx * tz);
                const lz = wz + qw * tz + (-qx * ty + qy * tx);
                let nx = 0;
                let ny = 0;
                let nz = 0;
                let depth = 0;
                if (shape === RigidbodyShape.Box) {
                    const rx = sx + r - Math.abs(lx);
                    const ry = sy + r - Math.abs(ly);
                    const rz = sz + r - Math.abs(lz);
                    if (rx > 0 && ry > 0 && rz > 0) {
                        if (rx <= ry && rx <= rz) {
                            nx = lx < 0 ? -1 : 1;
                            depth = rx;
                        }
                        else if (ry <= rz) {
                            ny = ly < 0 ? -1 : 1;
                            depth = ry;
                        }
                        else {
                            nz = lz < 0 ? -1 : 1;
                            depth = rz;
                        }
                    }
                }
                else {
                    const half = shape === RigidbodyShape.Capsule ? sy * 0.5 : 0;
                    const ey = ly - Math.min(Math.max(ly, -half), half);
                    const d = hyp(lx, ey, lz);
                    if (d < sx + r) {
                        depth = sx + r - d;
                        if (d > 1e-9) {
                            nx = lx / d;
                            ny = ey / d;
                            nz = lz / d;
                        }
                        else
                            nx = 1;
                    }
                }
                if (depth <= 0)
                    continue;
                // back to the world: q·n
                tx = 2 * (qy * nz - qz * ny);
                ty = 2 * (qz * nx - qx * nz);
                tz = 2 * (qx * ny - qy * nx);
                const ux = nx + qw * tx + (qy * tz - qz * ty);
                const uy = ny + qw * ty + (qz * tx - qx * tz);
                const uz = nz + qw * tz + (qx * ty - qy * tx);
                x[i3] += ux * depth;
                x[i3 + 1] += uy * depth;
                x[i3 + 2] += uz * depth;
                const mx = x[i3] - prev[i3];
                const my = x[i3 + 1] - prev[i3 + 1];
                const mz = x[i3 + 2] - prev[i3 + 2];
                const along = mx * ux + my * uy + mz * uz;
                x[i3] -= (mx - ux * along) * o.friction;
                x[i3 + 1] -= (my - uy * along) * o.friction;
                x[i3 + 2] -= (mz - uz * along) * o.friction;
            }
        }
    }
    /** A bone's frame in the cage: down its chain, across to its neighbours. */
    frame(x, i, out, o, fallback) {
        const a = this.up[i] >= 0 ? this.up[i] : i;
        const b = this.down[i] >= 0 ? this.down[i] : i;
        if (a === b)
            return false;
        let dx = x[b * 3] - x[a * 3];
        let dy = x[b * 3 + 1] - x[a * 3 + 1];
        let dz = x[b * 3 + 2] - x[a * 3 + 2];
        let l = hyp(dx, dy, dz);
        if (l < 1e-9)
            return false;
        dx /= l;
        dy /= l;
        dz /= l;
        const s0 = this.side[i * 2];
        const s1 = this.side[i * 2 + 1];
        let sx = 0;
        let sy = 0;
        let sz = 0;
        if (s0 >= 0) {
            const from = s1 >= 0 ? s1 : i;
            sx = x[s0 * 3] - x[from * 3];
            sy = x[s0 * 3 + 1] - x[from * 3 + 1];
            sz = x[s0 * 3 + 2] - x[from * 3 + 2];
        }
        else if (fallback) {
            sx = fallback[0];
            sy = fallback[1];
            sz = fallback[2];
        }
        else {
            // no neighbour: any steady direction off the chain
            if (Math.abs(dy) < 0.9)
                sy = 1;
            else
                sx = 1;
        }
        const along = sx * dx + sy * dy + sz * dz;
        sx -= dx * along;
        sy -= dy * along;
        sz -= dz * along;
        l = hyp(sx, sy, sz);
        if (l < 1e-9)
            return false;
        sx /= l;
        sy /= l;
        sz /= l;
        out[o] = dx;
        out[o + 1] = dy;
        out[o + 2] = dz;
        out[o + 3] = sx;
        out[o + 4] = sy;
        out[o + 5] = sz;
        out[o + 6] = dy * sz - dz * sy;
        out[o + 7] = dz * sx - dx * sz;
        out[o + 8] = dx * sy - dy * sx;
        return true;
    }
    /** Each bone turned by its cell of the cage, head on its parent: no bone stretches. */
    writeBones(world, inverseBind) {
        const F = _frame;
        const R = _rot;
        for (const i of this.order) {
            const bone = this.bone[i];
            const m = world[bone].values;
            // A chain with no neighbour has no twist of its own: it takes its carrier's.
            let fallback;
            const carrier = this.carrier[i];
            if (this.side[i * 2] < 0 && carrier >= 0) {
                const e = this.restFrame;
                const ib = carrier * 16;
                const w = world[carrier].values;
                const lx = inverseBind[ib] * e[i * 9 + 3] + inverseBind[ib + 4] * e[i * 9 + 4] + inverseBind[ib + 8] * e[i * 9 + 5];
                const ly = inverseBind[ib + 1] * e[i * 9 + 3] + inverseBind[ib + 5] * e[i * 9 + 4] + inverseBind[ib + 9] * e[i * 9 + 5];
                const lz = inverseBind[ib + 2] * e[i * 9 + 3] + inverseBind[ib + 6] * e[i * 9 + 4] + inverseBind[ib + 10] * e[i * 9 + 5];
                _side[0] = w[0] * lx + w[4] * ly + w[8] * lz;
                _side[1] = w[1] * lx + w[5] * ly + w[9] * lz;
                _side[2] = w[2] * lx + w[6] * ly + w[10] * lz;
                fallback = _side;
            }
            if (!this.frame(this.x, i, F, 0, fallback))
                continue;
            const F0 = this.restFrame;
            const o = i * 9;
            // R = F · F0ᵀ
            for (let r = 0; r < 3; r++)
                for (let c = 0; c < 3; c++)
                    R[c * 3 + r] = F[r] * F0[o + c] + F[3 + r] * F0[o + 3 + c] + F[6 + r] * F0[o + 6 + c];
            const B = this.bindRot;
            for (let c = 0; c < 3; c++) {
                for (let r = 0; r < 3; r++)
                    m[c * 4 + r] = R[r] * B[o + c * 3] + R[3 + r] * B[o + c * 3 + 1] + R[6 + r] * B[o + c * 3 + 2];
            }
            const parent = this.parents[bone];
            if (parent >= 0)
                transformPoint(world[parent].values, 0, this.head, i * 3, m, 12);
        }
    }
}
/** Math.hypot is slow in V8. */
function hyp(a, b, c, d = 0) {
    return Math.sqrt(a * a + b * b + c * c + d * d);
}
const _frame = new Float32Array(9);
const _rot = new Float32Array(9);
const _side = new Float32Array(3);
/** out = M·p for a column-major 4×4 at `mo`. */
function transformPoint(m, mo, p, po, out, oo) {
    const x = p[po];
    const y = p[po + 1];
    const z = p[po + 2];
    out[oo] = m[mo] * x + m[mo + 4] * y + m[mo + 8] * z + m[mo + 12];
    out[oo + 1] = m[mo + 1] * x + m[mo + 5] * y + m[mo + 9] * z + m[mo + 13];
    out[oo + 2] = m[mo + 2] * x + m[mo + 6] * y + m[mo + 10] * z + m[mo + 14];
}

// Cloth on a model's own mesh. PROTOTYPE, off unless a host asks (Engine.setCloth).
//
// An MMD skirt is a lattice of rigid boxes on springs with the mesh skinned to
// them: it swings as plates, and a leg goes through the gap between two boxes.
// Here the mesh itself is the cloth. Every vertex the chosen physics bones carry
// becomes a particle held to its neighbours along the mesh's own edges, pinned
// where the mesh meets bones that are not simulated (the waist), and pushed out
// of the model's own bone-following rigid bodies (legs, hips). No new input: the
// ready model's mesh, weights and collision bodies are all it reads.
//
// The method is the usual real-time one: XPBD with small steps (Macklin et al.,
// "Small Steps in Physics Simulation") — one constraint pass per substep —
// with distance constraints for stretch, a distance across each shared edge for
// bending, and long-range attachments (Kim et al.) so a tall skirt cannot
// stretch however few substeps it gets.
//
// HOW IT REACHES THE SCREEN. Every pass skins a vertex in its own vertex shader
// by the blend L of its bones' matrices. So the solver hands back not the
// particle's position p but L⁻¹·p: the rest position that blend carries exactly
// to p. Nothing downstream — colour, depth, shadow, outline, mirror — knows.
// Normals are the mesh's AUTHORED normals turned by each triangle's own motion
// (rest frame to current frame), so hard edges, flipped inner layers and
// hand-edited toon normals survive.
import { RigidbodyShape, RigidbodyType } from "./physics/types";
export const DEFAULT_CLOTH_OPTIONS = {
    substeps: 20,
    stretch: 0,
    bend: 2e-4,
    damping: 0.35,
    gravity: [0, -98, 0],
    thickness: 0.12,
    friction: 0.3,
    tether: 1.03,
    floor: true,
    shape: 0.6,
    relax: 1.5,
    tie: 0.5,
};
const VERTEX_STRIDE = 8;
/** Words a particle and a written vertex take in ClothSolver.pack. */
export const CLOTH_PARTICLE_WORDS = 16;
export const CLOTH_VERTEX_WORDS = 12;
export class ClothSolver {
    constructor(input) {
        this.started = false;
        this.lastMs = 0;
        /** The store the collision bodies' shapes are read from, as the last step was given it. */
        this.storeShapes = null;
        this.options = { ...DEFAULT_CLOTH_OPTIONS, ...input.options };
        const { vertices, indices, joints, weights, clothBones } = input;
        this.rest = vertices;
        this.joints = joints;
        this.weights = weights;
        const V = vertices.length / VERTEX_STRIDE;
        // How much of each vertex the cloth bones carry.
        const share = new Float32Array(V);
        for (let v = 0; v < V; v++) {
            let s = 0;
            let sum = 0;
            for (let k = 0; k < 4; k++) {
                const w = weights[v * 4 + k];
                sum += w;
                if (w > 0 && clothBones.has(joints[v * 4 + k]))
                    s += w;
            }
            share[v] = sum > 0 ? s / sum : 0;
        }
        const isFree = (v) => share[v] >= 0.5;
        // The cloth's triangles: any with a free corner. Their other corners come along, pinned.
        const triVerts = [];
        for (let i = 0; i + 2 < indices.length; i += 3) {
            const a = indices[i];
            const b = indices[i + 1];
            const c = indices[i + 2];
            if (isFree(a) || isFree(b) || isFree(c))
                triVerts.push(a, b, c);
        }
        // Particles: the triangles' vertices, welded by position so a UV seam or a
        // doubled inner layer is one sheet.
        const particleOfVertex = new Map();
        const byPlace = new Map();
        const px = [];
        const free = [];
        const rep = [];
        for (const v of triVerts) {
            if (particleOfVertex.has(v))
                continue;
            const o = v * VERTEX_STRIDE;
            const key = `${Math.round(vertices[o] * 2000)},${Math.round(vertices[o + 1] * 2000)},${Math.round(vertices[o + 2] * 2000)}`;
            let p = byPlace.get(key);
            if (p === undefined) {
                p = free.length;
                byPlace.set(key, p);
                px.push(vertices[o], vertices[o + 1], vertices[o + 2]);
                free.push(false);
                rep.push(v);
            }
            if (isFree(v))
                free[p] = true;
            // A pinned particle is placed by a vertex the cloth bones carry least.
            else if (!free[p] && share[v] < share[rep[p]])
                rep[p] = v;
            particleOfVertex.set(v, p);
        }
        const P = free.length;
        this.count = P;
        this.x = new Float32Array(px);
        this.prev = new Float32Array(P * 3);
        this.v = new Float32Array(P * 3);
        this.invMass = new Float32Array(P);
        this.repVertex = new Uint32Array(rep);
        this.pinFrom = new Float32Array(P * 3);
        this.pinTo = new Float32Array(P * 3);
        for (let p = 0; p < P; p++)
            this.invMass[p] = free[p] ? 1 : 0;
        // Triangles as particles (a triangle welded flat is dropped), edges and bends.
        const tris = [];
        const triOfInput = []; // per kept triangle, its index into triVerts / 3
        const edgeKey = (a, b) => (a < b ? a * P + b : b * P + a);
        const edgeSet = new Map(); // edge → the particles opposite it
        for (let t = 0; t < triVerts.length; t += 3) {
            const a = particleOfVertex.get(triVerts[t]);
            const b = particleOfVertex.get(triVerts[t + 1]);
            const c = particleOfVertex.get(triVerts[t + 2]);
            if (a === b || b === c || a === c)
                continue;
            tris.push(a, b, c);
            triOfInput.push(t / 3);
            const add = (u, w, opp) => {
                const k = edgeKey(u, w);
                const list = edgeSet.get(k);
                if (!list)
                    edgeSet.set(k, [opp]);
                else if (!list.includes(opp))
                    list.push(opp);
            };
            add(a, b, c);
            add(b, c, a);
            add(c, a, b);
        }
        const dist = (a, b) => Math.hypot(px[a * 3] - px[b * 3], px[a * 3 + 1] - px[b * 3 + 1], px[a * 3 + 2] - px[b * 3 + 2]);
        const edges = [];
        const edgeRest = [];
        const bends = [];
        const bendRest = [];
        const bendSeen = new Set();
        for (const [k, opp] of edgeSet) {
            const a = Math.floor(k / P);
            const b = k % P;
            if (free[a] || free[b]) {
                edges.push(a, b);
                edgeRest.push(dist(a, b));
            }
            if (opp.length === 2 && (free[opp[0]] || free[opp[1]])) {
                const bk = edgeKey(opp[0], opp[1]);
                if (!bendSeen.has(bk) && !edgeSet.has(bk)) {
                    bendSeen.add(bk);
                    bends.push(opp[0], opp[1]);
                    bendRest.push(dist(opp[0], opp[1]));
                }
            }
        }
        this.edges = new Uint32Array(edges);
        this.edgeRest = new Float32Array(edgeRest);
        this.bends = new Uint32Array(bends);
        this.bendRest = new Float32Array(bendRest);
        // Long-range attachments: each free particle's nearest pinned one along the
        // mesh, and how far that is. Relaxed over the edges until nothing shortens.
        const reach = new Float32Array(P).fill(Infinity);
        const anchor = new Int32Array(P).fill(-1);
        for (let p = 0; p < P; p++) {
            if (!free[p]) {
                reach[p] = 0;
                anchor[p] = p;
            }
        }
        const allEdges = [];
        const allRest = [];
        for (const k of edgeSet.keys()) {
            const a = Math.floor(k / P);
            const b = k % P;
            allEdges.push(a, b);
            allRest.push(dist(a, b));
        }
        for (let pass = 0, changed = true; changed && pass < 512; pass++) {
            changed = false;
            for (let e = 0; e < allRest.length; e++) {
                const a = allEdges[e * 2];
                const b = allEdges[e * 2 + 1];
                const l = allRest[e];
                if (reach[a] + l < reach[b]) {
                    reach[b] = reach[a] + l;
                    anchor[b] = anchor[a];
                    changed = true;
                }
                if (reach[b] + l < reach[a]) {
                    reach[a] = reach[b] + l;
                    anchor[a] = anchor[b];
                    changed = true;
                }
            }
        }
        // Ties between layers: pieces of the mesh that share no edge, lying close.
        const piece = new Int32Array(P);
        for (let p = 0; p < P; p++)
            piece[p] = p;
        const find = (a) => {
            while (piece[a] !== a) {
                piece[a] = piece[piece[a]];
                a = piece[a];
            }
            return a;
        };
        for (let e = 0; e < allRest.length; e++)
            piece[find(allEdges[e * 2])] = find(allEdges[e * 2 + 1]);
        const ties = [];
        const tieRest = [];
        const R = this.options.tie;
        if (R > 0) {
            const cell = (a) => Math.floor(a / R);
            const grid = new Map();
            for (let p = 0; p < P; p++) {
                const k = `${cell(px[p * 3])},${cell(px[p * 3 + 1])},${cell(px[p * 3 + 2])}`;
                const list = grid.get(k);
                if (list)
                    list.push(p);
                else
                    grid.set(k, [p]);
            }
            const tied = new Set();
            for (let p = 0; p < P; p++) {
                if (this.invMass[p] === 0)
                    continue;
                const mine = find(p);
                let near = -1;
                let nearD = R;
                const cx = cell(px[p * 3]);
                const cy = cell(px[p * 3 + 1]);
                const cz = cell(px[p * 3 + 2]);
                for (let dx = -1; dx <= 1; dx++) {
                    for (let dy = -1; dy <= 1; dy++) {
                        for (let dz = -1; dz <= 1; dz++) {
                            for (const q of grid.get(`${cx + dx},${cy + dy},${cz + dz}`) ?? []) {
                                if (find(q) === mine)
                                    continue;
                                const d = dist(p, q);
                                if (d < nearD) {
                                    nearD = d;
                                    near = q;
                                }
                            }
                        }
                    }
                }
                if (near < 0)
                    continue;
                const k = edgeKey(p, near);
                if (tied.has(k))
                    continue;
                tied.add(k);
                ties.push(p, near);
                tieRest.push(nearD);
            }
        }
        this.ties = new Uint32Array(ties);
        this.tieRest = new Float32Array(tieRest);
        // A layer that hangs from nothing itself (a frill, an apron's ruffle, wholly
        // on physics bones) hangs from the layer it is tied to.
        for (let pass = 0, changed = true; changed && pass < 512; pass++) {
            changed = false;
            const relax = (a, b, l) => {
                if (reach[a] + l < reach[b]) {
                    reach[b] = reach[a] + l;
                    anchor[b] = anchor[a];
                    changed = true;
                }
            };
            for (let e = 0; e < tieRest.length; e++) {
                relax(ties[e * 2], ties[e * 2 + 1], tieRest[e]);
                relax(ties[e * 2 + 1], ties[e * 2], tieRest[e]);
            }
            for (let e = 0; e < allRest.length; e++) {
                relax(allEdges[e * 2], allEdges[e * 2 + 1], allRest[e]);
                relax(allEdges[e * 2 + 1], allEdges[e * 2], allRest[e]);
            }
        }
        // A piece no pinned particle reaches (an accessory wholly on physics bones)
        // has nothing to hang from: it stays with its bones, as before.
        let unanchored = 0;
        for (let p = 0; p < P; p++) {
            if (free[p] && anchor[p] < 0) {
                unanchored++;
                this.invMass[p] = 0;
            }
        }
        this.unanchored = unanchored;
        this.tetherAnchor = anchor;
        this.tetherReach = reach;
        // The authored shape: each free particle's rest place, carried by the
        // heaviest bone of the vertex its anchor is pinned by.
        this.restPlace = new Float32Array(px);
        this.holdBone = new Int32Array(P).fill(-1);
        this.holdAlpha = new Float32Array(P);
        let reachSum = 0;
        let reachN = 0;
        for (let p = 0; p < P; p++) {
            if (this.invMass[p] > 0) {
                reachSum += reach[p];
                reachN++;
            }
        }
        const reachMean = reachN ? reachSum / reachN : 1;
        const g = Math.hypot(this.options.gravity[0], this.options.gravity[1], this.options.gravity[2]) || 1;
        for (let p = 0; p < P; p++) {
            if (this.invMass[p] === 0 || this.options.shape <= 0)
                continue;
            const rv = rep[anchor[p]];
            let best = 0;
            for (let k = 1; k < 4; k++)
                if (weights[rv * 4 + k] > weights[rv * 4 + best])
                    best = k;
            this.holdBone[p] = joints[rv * 4 + best];
            // A spring of compliance a sags a·g under gravity: `shape` at the mean reach.
            this.holdAlpha[p] = (this.options.shape / g) * (reach[p] / reachMean);
        }
        // What the solver writes: the free vertices of anchored particles.
        const written = [];
        for (const [v, p] of particleOfVertex)
            if (isFree(v) && this.invMass[p] > 0)
                written.push(v);
        written.sort((a, b) => a - b);
        this.vertices = new Uint32Array(written);
        this.out = new Float32Array(written.length * 6);
        this.particleOf = new Uint32Array(written.length);
        for (let i = 0; i < written.length; i++)
            this.particleOf[i] = particleOfVertex.get(written[i]);
        const runs = [];
        for (let i = 0; i < written.length;) {
            let j = i + 1;
            while (j < written.length && written[j] === written[j - 1] + 1)
                j++;
            runs.push(i, j - i);
            i = j;
        }
        this.runs = new Uint32Array(runs);
        // Normals: each kept triangle's rest frame, inverted, and each written
        // vertex's own triangles (by RENDER vertex, so an authored hard edge stays).
        const T = tris.length / 3;
        this.tris = new Uint32Array(tris);
        this.triRestInv = new Float32Array(T * 9);
        this.triTurn = new Float32Array(T * 9);
        const m = new Float64Array(9);
        for (let t = 0; t < T; t++) {
            triFrame(this.x, tris[t * 3], tris[t * 3 + 1], tris[t * 3 + 2], m);
            invert3(m, this.triRestInv, t * 9);
        }
        const slot = new Map();
        for (let i = 0; i < written.length; i++)
            slot.set(written[i], i);
        const counts = new Uint32Array(written.length + 1);
        for (let t = 0; t < T; t++) {
            for (let k = 0; k < 3; k++) {
                const s = slot.get(triVerts[triOfInput[t] * 3 + k]);
                if (s !== undefined)
                    counts[s + 1]++;
            }
        }
        for (let i = 0; i < written.length; i++)
            counts[i + 1] += counts[i];
        this.vertTriStart = counts;
        this.vertTris = new Uint32Array(counts[written.length]);
        const fill = new Uint32Array(written.length);
        for (let t = 0; t < T; t++) {
            for (let k = 0; k < 3; k++) {
                const s = slot.get(triVerts[triOfInput[t] * 3 + k]);
                if (s !== undefined)
                    this.vertTris[counts[s] + fill[s]++] = t;
            }
        }
        // Collision bodies: the model's bone-following bodies that the cloth bones'
        // own bodies were set to collide with, by PMX's group and mask.
        const bodies = [];
        const store = input.store;
        if (store) {
            let clothGroups = 0;
            let clothMasks = 0;
            for (let i = 0; i < store.count; i++) {
                if (store.type[i] === RigidbodyType.Dynamic && clothBones.has(store.boneIndex[i])) {
                    clothGroups |= store.collisionGroup[i];
                    clothMasks |= store.willCollideMask[i];
                }
            }
            for (let i = 0; i < store.count; i++) {
                if (store.type[i] === RigidbodyType.Dynamic)
                    continue;
                if ((clothMasks & store.collisionGroup[i]) === 0 || (store.willCollideMask[i] & clothGroups) === 0)
                    continue;
                bodies.push(i);
            }
        }
        this.bodies = new Int32Array(bodies);
        this.bodyFrom = new Float32Array(bodies.length * 7);
        this.bodyTo = new Float32Array(bodies.length * 7);
        // The bones a skin matrix is needed for: every written or pinning vertex's.
        const need = new Set();
        const take = (v) => {
            for (let k = 0; k < 4; k++)
                if (weights[v * 4 + k] > 0)
                    need.add(joints[v * 4 + k]);
        };
        for (const v of written)
            take(v);
        for (let p = 0; p < P; p++) {
            if (this.invMass[p] === 0)
                take(rep[p]);
            if (this.holdBone[p] >= 0)
                need.add(this.holdBone[p]);
        }
        this.bones = new Int32Array([...need]);
        this.skin = new Float32Array(input.boneCount * 16);
    }
    /**
     * The same cloth for the compute passes (shaders/passes/cloth.ts), as flat
     * words. `particles`: CLOTH_PARTICLE_WORDS a particle, then the adjacency
     * (three words a constraint end: the other particle, the rest length, the
     * compliance). `output`: CLOTH_VERTEX_WORDS a written vertex, then twelve
     * words a triangle (its particles, its rest frame inverted), then the
     * vertices' triangle lists.
     */
    pack() {
        const P = this.count;
        const o = this.options;
        // adjacency, by particle
        const lists = Array.from({ length: P }, () => []);
        const put = (pairs, rest, compliance) => {
            for (let c = 0; c < rest.length; c++) {
                const a = pairs[c * 2];
                const b = pairs[c * 2 + 1];
                lists[a].push(b, rest[c], compliance);
                lists[b].push(a, rest[c], compliance);
            }
        };
        put(this.edges, this.edgeRest, o.stretch);
        put(this.bends, this.bendRest, o.bend);
        put(this.ties, this.tieRest, 0);
        let entries = 0;
        for (const l of lists)
            entries += l.length / 3;
        const adjacencyBase = P * CLOTH_PARTICLE_WORDS;
        const particles = new Uint32Array(adjacencyBase + entries * 3);
        const pf = new Float32Array(particles.buffer);
        // the vertex whose blend places each particle (a free one: its first written vertex)
        const place = new Uint32Array(this.repVertex);
        const seen = new Uint8Array(P);
        for (let i = 0; i < this.vertices.length; i++) {
            const p = this.particleOf[i];
            if (!seen[p]) {
                seen[p] = 1;
                place[p] = this.vertices[i];
            }
        }
        let at = adjacencyBase;
        for (let p = 0; p < P; p++) {
            const r = p * CLOTH_PARTICLE_WORDS;
            pf[r] = this.invMass[p];
            particles[r + 1] = Math.max(this.tetherAnchor[p], 0);
            pf[r + 2] = this.tetherReach[p] === Infinity ? 0 : this.tetherReach[p] * o.tether;
            particles[r + 3] = this.holdBone[p] < 0 ? 0xffffffff : this.holdBone[p];
            pf[r + 4] = this.holdAlpha[p];
            pf[r + 5] = this.restPlace[p * 3];
            pf[r + 6] = this.restPlace[p * 3 + 1];
            pf[r + 7] = this.restPlace[p * 3 + 2];
            particles[r + 8] = at;
            particles[r + 9] = lists[p].length / 3;
            const v = place[p];
            for (let k = 0; k < 4; k++)
                particles[r + 10 + k] = this.joints[v * 4 + k];
            particles[r + 14] = this.weights[v * 4] | (this.weights[v * 4 + 1] << 8) | (this.weights[v * 4 + 2] << 16) | (this.weights[v * 4 + 3] << 24);
            const l = lists[p];
            for (let c = 0; c < l.length; c += 3) {
                particles[at] = l[c];
                pf[at + 1] = l[c + 1];
                pf[at + 2] = l[c + 2];
                at += 3;
            }
        }
        const N = this.vertices.length;
        const T = this.tris.length / 3;
        const triangleBase = N * CLOTH_VERTEX_WORDS;
        const listBase = triangleBase + T * 12;
        const output = new Uint32Array(listBase + this.vertTris.length);
        const of = new Float32Array(output.buffer);
        for (let i = 0; i < N; i++) {
            const r = i * CLOTH_VERTEX_WORDS;
            const v = this.vertices[i];
            output[r] = v;
            output[r + 1] = this.particleOf[i];
            for (let k = 0; k < 4; k++)
                output[r + 2 + k] = this.joints[v * 4 + k];
            output[r + 6] = this.weights[v * 4] | (this.weights[v * 4 + 1] << 8) | (this.weights[v * 4 + 2] << 16) | (this.weights[v * 4 + 3] << 24);
            of[r + 7] = this.rest[v * VERTEX_STRIDE + 3];
            of[r + 8] = this.rest[v * VERTEX_STRIDE + 4];
            of[r + 9] = this.rest[v * VERTEX_STRIDE + 5];
            output[r + 10] = listBase + this.vertTriStart[i];
            output[r + 11] = this.vertTriStart[i + 1] - this.vertTriStart[i];
        }
        for (let t = 0; t < T; t++) {
            const r = triangleBase + t * 12;
            output[r] = this.tris[t * 3];
            output[r + 1] = this.tris[t * 3 + 1];
            output[r + 2] = this.tris[t * 3 + 2];
            for (let k = 0; k < 9; k++)
                of[r + 3 + k] = this.triRestInv[t * 9 + k];
        }
        output.set(this.vertTris, listBase);
        // eight floats a particle: position, velocity (the pin pass places them on the first frame)
        const state = new Float32Array(P * 8);
        for (let p = 0; p < P; p++)
            state.set(this.restPlace.subarray(p * 3, p * 3 + 3), p * 8);
        return { particles, adjacencyBase, output, triangleBase, listBase, state };
    }
    /** The collision bodies, as indices into the model's rigid body store. */
    get colliders() {
        return this.bodies;
    }
    get particleCount() {
        return this.count;
    }
    getStats() {
        let free = 0;
        for (let p = 0; p < this.count; p++)
            if (this.invMass[p] > 0)
                free++;
        return {
            particles: this.count,
            free,
            pinned: this.count - free,
            vertices: this.vertices.length,
            edges: this.edgeRest.length,
            bends: this.bendRest.length,
            ties: this.tieRest.length,
            colliders: this.bodies.length,
            unanchored: this.unanchored,
            runs: this.runs.length / 2,
            ms: this.lastMs,
        };
    }
    /** Forget the motion: the next step starts from the pose it is given. */
    reset() {
        this.started = false;
    }
    /**
     * One frame. `world` are the bones' world matrices (model space, as the
     * physics reads them) and `inverseBind` their inverse bind matrices; `store`
     * the model's rigid bodies after this frame's physics step. Fills `out`.
     */
    step(dt, world, inverseBind, store) {
        const t0 = performance.now();
        const o = this.options;
        this.storeShapes = store;
        const { x, prev, v, invMass, pinFrom, pinTo, skin } = this;
        const P = this.count;
        // This frame's skin matrices, for the bones in use.
        for (let i = 0; i < this.bones.length; i++) {
            const b = this.bones[i];
            mul4(world[b].values, 0, inverseBind, b * 16, skin, b * 16);
        }
        // Where the pinned particles are now.
        pinFrom.set(pinTo);
        for (let p = 0; p < P; p++)
            if (invMass[p] === 0)
                this.blend(this.repVertex[p], pinTo, p * 3);
        // And the collision bodies.
        this.bodyFrom.set(this.bodyTo);
        if (store) {
            for (let i = 0; i < this.bodies.length; i++) {
                const b = this.bodies[i];
                this.bodyTo.set(store.positions.subarray(b * 3, b * 3 + 3), i * 7);
                this.bodyTo.set(store.orientations.subarray(b * 4, b * 4 + 4), i * 7 + 3);
            }
        }
        if (!this.started) {
            // From rest on the current pose: every particle where its own blend puts it.
            const slotOf = new Int32Array(P).fill(-1);
            for (let i = 0; i < this.vertices.length; i++)
                if (slotOf[this.particleOf[i]] < 0)
                    slotOf[this.particleOf[i]] = this.vertices[i];
            for (let p = 0; p < P; p++) {
                if (invMass[p] === 0)
                    x.set(pinTo.subarray(p * 3, p * 3 + 3), p * 3);
                else
                    this.blend(slotOf[p] >= 0 ? slotOf[p] : this.repVertex[p], x, p * 3);
            }
            v.fill(0);
            pinFrom.set(pinTo);
            this.bodyFrom.set(this.bodyTo);
            this.started = true;
        }
        else if (dt > 0) {
            const steps = Math.max(1, Math.round(o.substeps));
            const h = Math.min(dt, 1 / 20) / steps;
            const keep = Math.pow(1 - Math.min(Math.max(o.damping, 0), 0.999), h);
            const [gx, gy, gz] = o.gravity;
            const stretchA = o.stretch / (h * h);
            const bendA = o.bend / (h * h);
            for (let s = 1; s <= steps; s++) {
                const f = s / steps;
                for (let p = 0; p < P; p++) {
                    const i = p * 3;
                    prev[i] = x[i];
                    prev[i + 1] = x[i + 1];
                    prev[i + 2] = x[i + 2];
                    if (invMass[p] === 0) {
                        x[i] = pinFrom[i] + (pinTo[i] - pinFrom[i]) * f;
                        x[i + 1] = pinFrom[i + 1] + (pinTo[i + 1] - pinFrom[i + 1]) * f;
                        x[i + 2] = pinFrom[i + 2] + (pinTo[i + 2] - pinFrom[i + 2]) * f;
                        continue;
                    }
                    v[i] = (v[i] + gx * h) * keep;
                    v[i + 1] = (v[i + 1] + gy * h) * keep;
                    v[i + 2] = (v[i + 2] + gz * h) * keep;
                    x[i] += v[i] * h;
                    x[i + 1] += v[i + 1] * h;
                    x[i + 2] += v[i + 2] * h;
                }
                this.solveDistance(this.edges, this.edgeRest, stretchA);
                this.solveDistance(this.bends, this.bendRest, bendA);
                this.solveDistance(this.ties, this.tieRest, 0);
                this.holdShape(h);
                this.solveTethers();
                this.collide(f);
                const ih = 1 / h;
                for (let p = 0; p < P; p++) {
                    if (invMass[p] === 0)
                        continue;
                    const i = p * 3;
                    v[i] = (x[i] - prev[i]) * ih;
                    v[i + 1] = (x[i + 1] - prev[i + 1]) * ih;
                    v[i + 2] = (x[i + 2] - prev[i + 2]) * ih;
                    // A particle that left the numbers (a collapsed pose) goes back to its anchor.
                    if (!(Math.abs(x[i]) < 1e6 && Math.abs(x[i + 1]) < 1e6 && Math.abs(x[i + 2]) < 1e6)) {
                        const a = this.tetherAnchor[p] * 3;
                        x[i] = x[a];
                        x[i + 1] = x[a + 1];
                        x[i + 2] = x[a + 2];
                        v[i] = v[i + 1] = v[i + 2] = 0;
                    }
                }
            }
        }
        this.write();
        this.lastMs = performance.now() - t0;
    }
    /** The vertex shaders' blend of a vertex's rest position. */
    blend(vertex, out, at) {
        const r = this.rest;
        const o = vertex * VERTEX_STRIDE;
        const px = r[o];
        const py = r[o + 1];
        const pz = r[o + 2];
        let sum = 0;
        for (let k = 0; k < 4; k++)
            sum += this.weights[vertex * 4 + k];
        let ox = 0;
        let oy = 0;
        let oz = 0;
        for (let k = 0; k < 4; k++) {
            const w = this.weights[vertex * 4 + k];
            if (w === 0)
                continue;
            const m = this.joints[vertex * 4 + k] * 16;
            const s = this.skin;
            const f = w / sum;
            ox += (s[m] * px + s[m + 4] * py + s[m + 8] * pz + s[m + 12]) * f;
            oy += (s[m + 1] * px + s[m + 5] * py + s[m + 9] * pz + s[m + 13]) * f;
            oz += (s[m + 2] * px + s[m + 6] * py + s[m + 10] * pz + s[m + 14]) * f;
        }
        out[at] = ox;
        out[at + 1] = oy;
        out[at + 2] = oz;
    }
    solveDistance(pairs, rest, alpha) {
        const { x, invMass } = this;
        for (let c = 0; c < rest.length; c++) {
            const a = pairs[c * 2];
            const b = pairs[c * 2 + 1];
            const wa = invMass[a];
            const wb = invMass[b];
            const w = wa + wb;
            if (w === 0)
                continue;
            const ia = a * 3;
            const ib = b * 3;
            const dx = x[ia] - x[ib];
            const dy = x[ia + 1] - x[ib + 1];
            const dz = x[ia + 2] - x[ib + 2];
            const l = Math.sqrt(dx * dx + dy * dy + dz * dz);
            if (l < 1e-9)
                continue;
            const k = (l - rest[c]) / (w + alpha) / l;
            x[ia] -= dx * k * wa;
            x[ia + 1] -= dy * k * wa;
            x[ia + 2] -= dz * k * wa;
            x[ib] += dx * k * wb;
            x[ib + 1] += dy * k * wb;
            x[ib + 2] += dz * k * wb;
        }
    }
    /** The spring back to the authored shape, as its bone carries it now. */
    holdShape(h) {
        const { x, holdBone, holdAlpha, restPlace, skin } = this;
        const ih2 = 1 / (h * h);
        for (let p = 0; p < this.count; p++) {
            const b = holdBone[p];
            if (b < 0)
                continue;
            const m = b * 16;
            const i = p * 3;
            const rx = restPlace[i];
            const ry = restPlace[i + 1];
            const rz = restPlace[i + 2];
            const k = 1 / (1 + holdAlpha[p] * ih2);
            x[i] += (skin[m] * rx + skin[m + 4] * ry + skin[m + 8] * rz + skin[m + 12] - x[i]) * k;
            x[i + 1] += (skin[m + 1] * rx + skin[m + 5] * ry + skin[m + 9] * rz + skin[m + 13] - x[i + 1]) * k;
            x[i + 2] += (skin[m + 2] * rx + skin[m + 6] * ry + skin[m + 10] * rz + skin[m + 14] - x[i + 2]) * k;
        }
    }
    solveTethers() {
        const { x, invMass, tetherAnchor, tetherReach } = this;
        const slack = this.options.tether;
        for (let p = 0; p < this.count; p++) {
            if (invMass[p] === 0)
                continue;
            const a = tetherAnchor[p] * 3;
            const i = p * 3;
            const dx = x[i] - x[a];
            const dy = x[i + 1] - x[a + 1];
            const dz = x[i + 2] - x[a + 2];
            const l = Math.sqrt(dx * dx + dy * dy + dz * dz);
            const max = tetherReach[p] * slack;
            if (l <= max || l < 1e-9)
                continue;
            const k = max / l;
            x[i] = x[a] + dx * k;
            x[i + 1] = x[a + 1] + dy * k;
            x[i + 2] = x[a + 2] + dz * k;
        }
    }
    /** Push every free particle out of the bodies, as they stand `f` of the way through the frame. */
    collide(f) {
        const { x, prev, invMass } = this;
        const o = this.options;
        const B = this.bodies.length;
        const store = this.storeShapes;
        if (o.floor) {
            for (let p = 0; p < this.count; p++) {
                if (invMass[p] > 0 && x[p * 3 + 1] < o.thickness)
                    x[p * 3 + 1] = o.thickness;
            }
        }
        if (!store || B === 0)
            return;
        for (let i = 0; i < B; i++) {
            const b = this.bodies[i];
            const a = i * 7;
            const A = this.bodyFrom;
            const Z = this.bodyTo;
            const cx = A[a] + (Z[a] - A[a]) * f;
            const cy = A[a + 1] + (Z[a + 1] - A[a + 1]) * f;
            const cz = A[a + 2] + (Z[a + 2] - A[a + 2]) * f;
            // orientation: the short way, renormalised
            let qx = Z[a + 3];
            let qy = Z[a + 4];
            let qz = Z[a + 5];
            let qw = Z[a + 6];
            if (A[a + 3] * qx + A[a + 4] * qy + A[a + 5] * qz + A[a + 6] * qw < 0) {
                qx = -qx;
                qy = -qy;
                qz = -qz;
                qw = -qw;
            }
            qx = A[a + 3] + (qx - A[a + 3]) * f;
            qy = A[a + 4] + (qy - A[a + 4]) * f;
            qz = A[a + 5] + (qz - A[a + 5]) * f;
            qw = A[a + 6] + (qw - A[a + 6]) * f;
            const ql = Math.hypot(qx, qy, qz, qw) || 1;
            qx /= ql;
            qy /= ql;
            qz /= ql;
            qw /= ql;
            // the body's axes
            const r00 = 1 - 2 * (qy * qy + qz * qz);
            const r01 = 2 * (qx * qy - qw * qz);
            const r02 = 2 * (qx * qz + qw * qy);
            const r10 = 2 * (qx * qy + qw * qz);
            const r11 = 1 - 2 * (qx * qx + qz * qz);
            const r12 = 2 * (qy * qz - qw * qx);
            const r20 = 2 * (qx * qz - qw * qy);
            const r21 = 2 * (qy * qz + qw * qx);
            const r22 = 1 - 2 * (qx * qx + qy * qy);
            const shape = store.shape[b];
            const sx = store.size[b * 3];
            const sy = store.size[b * 3 + 1];
            const sz = store.size[b * 3 + 2];
            // A sphere that holds the whole body: most particles stop here.
            const bound = (shape === RigidbodyShape.Sphere ? sx : shape === RigidbodyShape.Capsule ? sx + sy * 0.5 : Math.hypot(sx, sy, sz)) + o.thickness;
            const bound2 = bound * bound;
            for (let p = 0; p < this.count; p++) {
                if (invMass[p] === 0)
                    continue;
                const k = p * 3;
                const dx = x[k] - cx;
                const dy = x[k + 1] - cy;
                const dz = x[k + 2] - cz;
                if (dx * dx + dy * dy + dz * dz > bound2)
                    continue;
                // into the body's own frame
                const lx = r00 * dx + r10 * dy + r20 * dz;
                const ly = r01 * dx + r11 * dy + r21 * dz;
                const lz = r02 * dx + r12 * dy + r22 * dz;
                let nx = 0;
                let ny = 0;
                let nz = 0;
                let depth = 0;
                if (shape === RigidbodyShape.Box) {
                    const ex = sx + o.thickness;
                    const ey = sy + o.thickness;
                    const ez = sz + o.thickness;
                    const ax = ex - Math.abs(lx);
                    const ay = ey - Math.abs(ly);
                    const az = ez - Math.abs(lz);
                    if (ax <= 0 || ay <= 0 || az <= 0)
                        continue;
                    // out through the nearest face
                    if (ax <= ay && ax <= az) {
                        nx = lx < 0 ? -1 : 1;
                        depth = ax;
                    }
                    else if (ay <= az) {
                        ny = ly < 0 ? -1 : 1;
                        depth = ay;
                    }
                    else {
                        nz = lz < 0 ? -1 : 1;
                        depth = az;
                    }
                }
                else {
                    // a sphere, or a capsule along its own Y: the nearest point on the axis
                    const half = shape === RigidbodyShape.Capsule ? sy * 0.5 : 0;
                    const ty = ly < -half ? -half : ly > half ? half : ly;
                    const ex = lx;
                    const ey = ly - ty;
                    const ez = lz;
                    const d = Math.sqrt(ex * ex + ey * ey + ez * ez);
                    const r = sx + o.thickness;
                    if (d >= r)
                        continue;
                    if (d < 1e-9) {
                        nx = 1;
                    }
                    else {
                        nx = ex / d;
                        ny = ey / d;
                        nz = ez / d;
                    }
                    depth = r - d;
                }
                // back to the model's space, and out
                const wx = r00 * nx + r01 * ny + r02 * nz;
                const wy = r10 * nx + r11 * ny + r12 * nz;
                const wz = r20 * nx + r21 * ny + r22 * nz;
                x[k] += wx * depth;
                x[k + 1] += wy * depth;
                x[k + 2] += wz * depth;
                // friction: lose part of this step's slide along the surface
                if (o.friction > 0) {
                    const mx = x[k] - prev[k];
                    const my = x[k + 1] - prev[k + 1];
                    const mz = x[k + 2] - prev[k + 2];
                    const along = mx * wx + my * wy + mz * wz;
                    const fr = Math.min(o.friction, 1);
                    x[k] -= (mx - wx * along) * fr;
                    x[k + 1] -= (my - wy * along) * fr;
                    x[k + 2] -= (mz - wz * along) * fr;
                }
            }
        }
    }
    /** `out`: for every written vertex, the rest position and normal its own blend carries to the cloth. */
    write() {
        const { x, tris, triRestInv, triTurn, out, skin, rest } = this;
        // Each triangle's turn from rest to now.
        const now = new Float64Array(9);
        const T = tris.length / 3;
        for (let t = 0; t < T; t++) {
            triFrame(x, tris[t * 3], tris[t * 3 + 1], tris[t * 3 + 2], now);
            const r = t * 9;
            for (let i = 0; i < 3; i++) {
                for (let j = 0; j < 3; j++) {
                    triTurn[r + i * 3 + j] = now[i * 3] * triRestInv[r + j] + now[i * 3 + 1] * triRestInv[r + 3 + j] + now[i * 3 + 2] * triRestInv[r + 6 + j];
                }
            }
        }
        const L = new Float64Array(9);
        const Li = new Float64Array(9);
        for (let i = 0; i < this.vertices.length; i++) {
            const vtx = this.vertices[i];
            const ro = vtx * VERTEX_STRIDE;
            // the authored normal, turned by this vertex's own triangles
            const n0 = rest[ro + 3];
            const n1 = rest[ro + 4];
            const n2 = rest[ro + 5];
            let nx = 0;
            let ny = 0;
            let nz = 0;
            for (let s = this.vertTriStart[i]; s < this.vertTriStart[i + 1]; s++) {
                const r = this.vertTris[s] * 9;
                nx += triTurn[r] * n0 + triTurn[r + 1] * n1 + triTurn[r + 2] * n2;
                ny += triTurn[r + 3] * n0 + triTurn[r + 4] * n1 + triTurn[r + 5] * n2;
                nz += triTurn[r + 6] * n0 + triTurn[r + 7] * n1 + triTurn[r + 8] * n2;
            }
            const nl = Math.hypot(nx, ny, nz);
            if (nl > 1e-9) {
                nx /= nl;
                ny /= nl;
                nz /= nl;
            }
            else {
                nx = n0;
                ny = n1;
                nz = n2;
            }
            // the vertex's own blend, and its inverse
            let sum = 0;
            for (let k = 0; k < 4; k++)
                sum += this.weights[vtx * 4 + k];
            L.fill(0);
            let tx = 0;
            let ty = 0;
            let tz = 0;
            for (let k = 0; k < 4; k++) {
                const w = this.weights[vtx * 4 + k];
                if (w === 0)
                    continue;
                const m = this.joints[vtx * 4 + k] * 16;
                const f = w / sum;
                L[0] += skin[m] * f;
                L[1] += skin[m + 4] * f;
                L[2] += skin[m + 8] * f;
                L[3] += skin[m + 1] * f;
                L[4] += skin[m + 5] * f;
                L[5] += skin[m + 9] * f;
                L[6] += skin[m + 2] * f;
                L[7] += skin[m + 6] * f;
                L[8] += skin[m + 10] * f;
                tx += skin[m + 12] * f;
                ty += skin[m + 13] * f;
                tz += skin[m + 14] * f;
            }
            const p = this.particleOf[i] * 3;
            const oo = i * 6;
            if (!invert3(L, Li, 0)) {
                // No inverse (bones scaled to nothing): the vertex keeps its rest values.
                out[oo] = rest[ro];
                out[oo + 1] = rest[ro + 1];
                out[oo + 2] = rest[ro + 2];
                out[oo + 3] = n0;
                out[oo + 4] = n1;
                out[oo + 5] = n2;
                continue;
            }
            const qx = x[p] - tx;
            const qy = x[p + 1] - ty;
            const qz = x[p + 2] - tz;
            out[oo] = Li[0] * qx + Li[1] * qy + Li[2] * qz;
            out[oo + 1] = Li[3] * qx + Li[4] * qy + Li[5] * qz;
            out[oo + 2] = Li[6] * qx + Li[7] * qy + Li[8] * qz;
            out[oo + 3] = Li[0] * nx + Li[1] * ny + Li[2] * nz;
            out[oo + 4] = Li[3] * nx + Li[4] * ny + Li[5] * nz;
            out[oo + 5] = Li[6] * nx + Li[7] * ny + Li[8] * nz;
        }
    }
}
/** A triangle's frame, row-major with its columns the two edges and the unit normal. */
function triFrame(x, a, b, c, out) {
    const ax = x[a * 3];
    const ay = x[a * 3 + 1];
    const az = x[a * 3 + 2];
    const e1x = x[b * 3] - ax;
    const e1y = x[b * 3 + 1] - ay;
    const e1z = x[b * 3 + 2] - az;
    const e2x = x[c * 3] - ax;
    const e2y = x[c * 3 + 1] - ay;
    const e2z = x[c * 3 + 2] - az;
    let nx = e1y * e2z - e1z * e2y;
    let ny = e1z * e2x - e1x * e2z;
    let nz = e1x * e2y - e1y * e2x;
    const l = Math.hypot(nx, ny, nz) || 1;
    nx /= l;
    ny /= l;
    nz /= l;
    out[0] = e1x;
    out[1] = e2x;
    out[2] = nx;
    out[3] = e1y;
    out[4] = e2y;
    out[5] = ny;
    out[6] = e1z;
    out[7] = e2z;
    out[8] = nz;
}
/** Row-major 3x3 inverse into out[at..at+9); false (and the identity) when there is none. */
function invert3(m, out, at) {
    const a = m[0], b = m[1], c = m[2], d = m[3], e = m[4], f = m[5], g = m[6], h = m[7], i = m[8];
    const A = e * i - f * h;
    const B = f * g - d * i;
    const C = d * h - e * g;
    const det = a * A + b * B + c * C;
    if (!(Math.abs(det) > 1e-12)) {
        out[at] = out[at + 4] = out[at + 8] = 1;
        out[at + 1] = out[at + 2] = out[at + 3] = out[at + 5] = out[at + 6] = out[at + 7] = 0;
        return false;
    }
    const s = 1 / det;
    out[at] = A * s;
    out[at + 1] = (c * h - b * i) * s;
    out[at + 2] = (b * f - c * e) * s;
    out[at + 3] = B * s;
    out[at + 4] = (a * i - c * g) * s;
    out[at + 5] = (c * d - a * f) * s;
    out[at + 6] = C * s;
    out[at + 7] = (b * g - a * h) * s;
    out[at + 8] = (a * e - b * d) * s;
    return true;
}
/** Column-major 4x4 product a·b into out. */
function mul4(a, ao, b, bo, out, oo) {
    for (let c = 0; c < 4; c++) {
        const b0 = b[bo + c * 4];
        const b1 = b[bo + c * 4 + 1];
        const b2 = b[bo + c * 4 + 2];
        const b3 = b[bo + c * 4 + 3];
        out[oo + c * 4] = a[ao] * b0 + a[ao + 4] * b1 + a[ao + 8] * b2 + a[ao + 12] * b3;
        out[oo + c * 4 + 1] = a[ao + 1] * b0 + a[ao + 5] * b1 + a[ao + 9] * b2 + a[ao + 13] * b3;
        out[oo + c * 4 + 2] = a[ao + 2] * b0 + a[ao + 6] * b1 + a[ao + 10] * b2 + a[ao + 14] * b3;
        out[oo + c * 4 + 3] = a[ao + 3] * b0 + a[ao + 7] * b1 + a[ao + 11] * b2 + a[ao + 15] * b3;
    }
}

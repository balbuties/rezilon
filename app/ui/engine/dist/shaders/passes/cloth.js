// Cloth on the GPU: the solver of src/cloth.ts as three compute passes over the
// data ClothSolver.pack lays out. PROTOTYPE (Engine.setCloth).
//
//   pin   once a frame   where every particle's own bones put it now: the pinned
//                        ones' targets (last frame's kept, to move between), and
//                        on a reset every particle's place
//   step  N times        one XPBD substep, a particle an invocation. It predicts
//                        its own position and its neighbours' from the last
//                        substep's state, takes one Jacobi pass of its
//                        constraints over those predictions, then the pull to
//                        the authored shape, the tether to its anchor and the
//                        collision bodies; state ping-pongs between two buffers
//   out   once a frame   for every cloth vertex, the rest position and normal
//                        that the vertex shaders' own blend carries to the
//                        particle (L⁻¹·p), written into the vertex buffer
//
// Jacobi, not Gauss-Seidel: every particle moves at once, so the constraints
// are averaged and softer per pass than a serial solve, and the substep count
// makes up for it. The tether is what keeps a tall skirt from stretching.
export const CLOTH_STEP_SLOT_BYTES = 256;
const COMMON = /* wgsl */ `
// One slot a dispatch (a dynamic offset into one buffer).
struct Step {
  a: vec4f,   // substep seconds, how far through the frame this substep ends (0–1), velocity kept, Jacobi relaxation
  g: vec4f,   // gravity, thickness
  c: vec4u,   // particles, adjacency base, bodies, reset
  d: vec4f,   // friction, floor on, unused
};
const PW = 16u; // words a particle (ClothSolver.pack)

fn weightsOf(packed: u32) -> vec4f {
  let w = vec4f(f32(packed & 255u), f32((packed >> 8u) & 255u), f32((packed >> 16u) & 255u), f32(packed >> 24u));
  let s = w.x + w.y + w.z + w.w;
  return select(vec4f(1.0, 0.0, 0.0, 0.0), w / s, s > 0.0);
}
`;
export const CLOTH_PIN_WGSL = /* wgsl */ `
${COMMON}
@group(0) @binding(0) var<storage, read> stat: array<u32>;
@group(0) @binding(1) var<storage, read_write> pins: array<vec4f>;   // 2 a particle: from, to
@group(0) @binding(2) var<storage, read> skinMats: array<mat4x4f>;
@group(0) @binding(3) var<storage, read_write> state: array<vec4f>;  // 2 a particle: position, velocity
@group(1) @binding(0) var<uniform> S: Step;

@compute @workgroup_size(64)
fn cs(@builtin(global_invocation_id) gid: vec3u) {
  let p = gid.x;
  if (p >= S.c.x) { return; }
  let r = p * PW;
  let rest = vec4f(bitcast<f32>(stat[r + 5u]), bitcast<f32>(stat[r + 6u]), bitcast<f32>(stat[r + 7u]), 1.0);
  let w = weightsOf(stat[r + 14u]);
  let here = (skinMats[stat[r + 10u]] * rest).xyz * w.x + (skinMats[stat[r + 11u]] * rest).xyz * w.y
    + (skinMats[stat[r + 12u]] * rest).xyz * w.z + (skinMats[stat[r + 13u]] * rest).xyz * w.w;
  if (S.c.w != 0u) {
    pins[p * 2u] = vec4f(here, 0.0);
    state[p * 2u] = vec4f(here, 0.0);
    state[p * 2u + 1u] = vec4f(0.0);
  } else {
    pins[p * 2u] = pins[p * 2u + 1u];
  }
  pins[p * 2u + 1u] = vec4f(here, 0.0);
}
`;
export const CLOTH_STEP_WGSL = /* wgsl */ `
${COMMON}
@group(0) @binding(0) var<storage, read> stat: array<u32>;
@group(0) @binding(1) var<storage, read> pins: array<vec4f>;
@group(0) @binding(2) var<storage, read> skinMats: array<mat4x4f>;
@group(0) @binding(3) var<storage, read> sIn: array<vec4f>;
@group(0) @binding(4) var<storage, read_write> sOut: array<vec4f>;
// Five vec4 a body: (from position, shape), from orientation, (to position, -), to orientation, (size, -)
@group(0) @binding(5) var<storage, read> bodies: array<vec4f>;
@group(1) @binding(0) var<uniform> S: Step;

fn free(q: u32) -> bool { return bitcast<f32>(stat[q * PW]) > 0.0; }

// Where a particle will be at the end of this substep, before any constraint.
fn predicted(q: u32) -> vec3f {
  if (!free(q)) { return mix(pins[q * 2u].xyz, pins[q * 2u + 1u].xyz, S.a.y); }
  let h = S.a.x;
  return sIn[q * 2u].xyz + (sIn[q * 2u + 1u].xyz + S.g.xyz * h) * S.a.z * h;
}

fn turn(q: vec4f, v: vec3f) -> vec3f { return v + 2.0 * cross(q.xyz, cross(q.xyz, v) + q.w * v); }

@compute @workgroup_size(64)
fn cs(@builtin(global_invocation_id) gid: vec3u) {
  let p = gid.x;
  if (p >= S.c.x) { return; }
  let r = p * PW;
  let h = S.a.x;
  var x = predicted(p);
  if (!free(p)) {
    sOut[p * 2u] = vec4f(x, 0.0);
    sOut[p * 2u + 1u] = vec4f(0.0);
    return;
  }
  let was = sIn[p * 2u].xyz;

  // One Jacobi pass of this particle's constraints, over predictions.
  let start = stat[r + 8u];
  let n = stat[r + 9u];
  var push = vec3f(0.0);
  for (var i = 0u; i < n; i++) {
    let e = start + i * 3u;
    let q = stat[e];
    let d = x - predicted(q);
    let l = length(d);
    if (l < 1e-9) { continue; }
    let wq = select(0.0, 1.0, free(q));
    let alpha = bitcast<f32>(stat[e + 2u]) / (h * h);
    push -= d / l * ((l - bitcast<f32>(stat[e + 1u])) / (1.0 + wq + alpha));
  }
  if (n > 0u) { x += push * (S.a.w / f32(n)); }

  // The spring back to the authored shape, as its bone carries it now.
  let bone = stat[r + 3u];
  if (bone != 0xffffffffu) {
    let rest = vec4f(bitcast<f32>(stat[r + 5u]), bitcast<f32>(stat[r + 6u]), bitcast<f32>(stat[r + 7u]), 1.0);
    let alpha = bitcast<f32>(stat[r + 4u]) / (h * h);
    x += ((skinMats[bone] * rest).xyz - x) / (1.0 + alpha);
  }

  // The tether: no farther from its anchor than the mesh between them is long.
  let reach = bitcast<f32>(stat[r + 2u]);
  if (reach > 0.0) {
    let a = stat[r + 1u];
    let at = mix(pins[a * 2u].xyz, pins[a * 2u + 1u].xyz, S.a.y);
    let d = x - at;
    let l = length(d);
    if (l > reach) { x = at + d * (reach / l); }
  }

  // Out of the collision bodies, as they stand at the end of this substep.
  let thick = S.g.w;
  for (var b = 0u; b < S.c.z; b++) {
    let o = b * 5u;
    let b0 = bodies[o];
    let center = mix(b0.xyz, bodies[o + 2u].xyz, S.a.y);
    var qa = bodies[o + 1u];
    var qb = bodies[o + 3u];
    if (dot(qa, qb) < 0.0) { qb = -qb; }
    let q = normalize(mix(qa, qb, S.a.y));
    let size = bodies[o + 4u].xyz;
    let shape = u32(b0.w);
    // into the body's own frame
    let lp = turn(vec4f(-q.xyz, q.w), x - center);
    var nrm = vec3f(0.0);
    var depth = 0.0;
    if (shape == 1u) {
      let room = size + vec3f(thick) - abs(lp);
      if (room.x > 0.0 && room.y > 0.0 && room.z > 0.0) {
        // out through the nearest face
        if (room.x <= room.y && room.x <= room.z) { nrm = vec3f(sign(lp.x) + select(0.0, 1.0, lp.x == 0.0), 0.0, 0.0); depth = room.x; }
        else if (room.y <= room.z) { nrm = vec3f(0.0, sign(lp.y) + select(0.0, 1.0, lp.y == 0.0), 0.0); depth = room.y; }
        else { nrm = vec3f(0.0, 0.0, sign(lp.z) + select(0.0, 1.0, lp.z == 0.0)); depth = room.z; }
      }
    } else {
      // a sphere, or a capsule along its own Y: the nearest point on the axis
      let half = select(0.0, size.y * 0.5, shape == 2u);
      let e = vec3f(lp.x, lp.y - clamp(lp.y, -half, half), lp.z);
      let d = length(e);
      let rad = size.x + thick;
      if (d < rad) {
        nrm = select(vec3f(1.0, 0.0, 0.0), e / d, d > 1e-9);
        depth = rad - d;
      }
    }
    if (depth > 0.0) {
      let wn = turn(q, nrm);
      x += wn * depth;
      // friction: lose part of this substep's slide along the surface
      let moved = x - was;
      x -= (moved - wn * dot(moved, wn)) * S.d.x;
    }
  }
  if (S.d.y > 0.0) { x.y = max(x.y, thick); }

  var vel = (x - was) / h;
  // A particle that left the numbers goes back to where it was, at rest.
  if (!(abs(x.x) < 1e6 && abs(x.y) < 1e6 && abs(x.z) < 1e6)) {
    x = was;
    vel = vec3f(0.0);
  }
  sOut[p * 2u] = vec4f(x, 0.0);
  sOut[p * 2u + 1u] = vec4f(vel, 0.0);
}
`;
export const CLOTH_OUT_WGSL = /* wgsl */ `
${COMMON}
struct Out { vertices: u32, triangleBase: u32, pad1: u32, pad2: u32 };
const VW = 12u; // words a written vertex (ClothSolver.pack)

@group(0) @binding(0) var<storage, read> ostat: array<u32>;
@group(0) @binding(1) var<storage, read> state: array<vec4f>;
@group(0) @binding(2) var<storage, read> skinMats: array<mat4x4f>;
@group(0) @binding(3) var<storage, read_write> vtx: array<f32>;   // the model's vertex buffer, 8 floats a vertex
@group(0) @binding(4) var<uniform> U: Out;

fn fw(i: u32) -> f32 { return bitcast<f32>(ostat[i]); }
fn at(p: u32) -> vec3f { return state[p * 2u].xyz; }

@compute @workgroup_size(64)
fn cs(@builtin(global_invocation_id) gid: vec3u) {
  let i = gid.x;
  if (i >= U.vertices) { return; }
  let r = i * VW;
  let v = ostat[r];
  let N = vec3f(fw(r + 7u), fw(r + 8u), fw(r + 9u));

  // The authored normal, turned by each of this vertex's triangles from its
  // rest frame to where it is now.
  var n = vec3f(0.0);
  let list = ostat[r + 10u];
  let count = ostat[r + 11u];
  for (var k = 0u; k < count; k++) {
    let t = U.triangleBase + ostat[list + k] * 12u;
    let a = at(ostat[t]);
    let e1 = at(ostat[t + 1u]) - a;
    let e2 = at(ostat[t + 2u]) - a;
    let c = cross(e1, e2);
    let l = length(c);
    if (l < 1e-12) { continue; }
    // rest⁻¹ (row-major) applied to the authored normal, then this frame
    let u = vec3f(
      fw(t + 3u) * N.x + fw(t + 4u) * N.y + fw(t + 5u) * N.z,
      fw(t + 6u) * N.x + fw(t + 7u) * N.y + fw(t + 8u) * N.z,
      fw(t + 9u) * N.x + fw(t + 10u) * N.y + fw(t + 11u) * N.z);
    n += e1 * u.x + e2 * u.y + (c / l) * u.z;
  }
  let nl = length(n);
  n = select(N, n / nl, nl > 1e-9);

  // The vertex shaders' own blend of this vertex, and its inverse by cofactors.
  let w = weightsOf(ostat[r + 6u]);
  let m0 = skinMats[ostat[r + 2u]];
  let m1 = skinMats[ostat[r + 3u]];
  let m2 = skinMats[ostat[r + 4u]];
  let m3 = skinMats[ostat[r + 5u]];
  let L0 = m0[0].xyz * w.x + m1[0].xyz * w.y + m2[0].xyz * w.z + m3[0].xyz * w.w;
  let L1 = m0[1].xyz * w.x + m1[1].xyz * w.y + m2[1].xyz * w.z + m3[1].xyz * w.w;
  let L2 = m0[2].xyz * w.x + m1[2].xyz * w.y + m2[2].xyz * w.z + m3[2].xyz * w.w;
  let Lt = m0[3].xyz * w.x + m1[3].xyz * w.y + m2[3].xyz * w.z + m3[3].xyz * w.w;
  let k0 = cross(L1, L2);
  let k1 = cross(L2, L0);
  let k2 = cross(L0, L1);
  let det = dot(L0, k0);
  // No inverse (bones scaled to nothing): the vertex keeps what it has.
  if (!(abs(det) > 1e-9)) { return; }
  let q = at(ostat[r + 1u]) - Lt;
  let P = vec3f(dot(k0, q), dot(k1, q), dot(k2, q)) / det;
  let M = vec3f(dot(k0, n), dot(k1, n), dot(k2, n)) / det;
  let o = v * 8u;
  vtx[o] = P.x;
  vtx[o + 1u] = P.y;
  vtx[o + 2u] = P.z;
  vtx[o + 3u] = M.x;
  vtx[o + 4u] = M.y;
  vtx[o + 5u] = M.z;
}
`;

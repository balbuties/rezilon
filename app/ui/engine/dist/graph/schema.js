// ShaderGraph — a JSON-serializable graph of shading nodes, compiled to WGSL by compile.ts.
// Engine-space (LH, Y-up): porting a Blender graph converts coordinates at authoring
// time (Blender Normal Z → engine Y), the compiler never sees Blender conventions.
// See docs/graph-compiler-spec.md.
// A sanity bound, not a GPU one: a graph compiles to one fragment function and
// a longer one is only more WGSL. The game ports (X348's sea and water) run 60+.
export const MAX_NODES = 128;
export const MAX_PARAMS = 16;

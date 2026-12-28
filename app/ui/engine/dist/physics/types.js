export var RigidbodyShape;
(function (RigidbodyShape) {
    RigidbodyShape[RigidbodyShape["Sphere"] = 0] = "Sphere";
    RigidbodyShape[RigidbodyShape["Box"] = 1] = "Box";
    RigidbodyShape[RigidbodyShape["Capsule"] = 2] = "Capsule";
})(RigidbodyShape || (RigidbodyShape = {}));
// PMX physics mode: 0 = follow bone, 1 = physics, 2 = physics + bone-position
// alignment. Mode 2 is DYNAMIC — the loader maps it to Dynamic with
// `aligned: true` (bone gets rotation only, body position re-pins to the
// animated bone each frame). Mapping the raw byte 1:1 onto this enum froze
// mode-2 bodies (most modern cloth rigs, and every 胸_回転 breast body).
export var RigidbodyType;
(function (RigidbodyType) {
    RigidbodyType[RigidbodyType["Static"] = 0] = "Static";
    RigidbodyType[RigidbodyType["Dynamic"] = 1] = "Dynamic";
    // The loader no longer emits this — it maps mode 2 to Dynamic, which is the
    // fix above. The member stays because the physics step still names it when
    // asking "does this body follow its bone", and a host may set it directly.
    RigidbodyType[RigidbodyType["Kinematic"] = 2] = "Kinematic";
})(RigidbodyType || (RigidbodyType = {}));

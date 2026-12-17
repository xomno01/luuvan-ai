(() => {
  "use strict";

  /**
   * LuuVanLidar — 60 FPS GPU-accelerated WebGL2/WebGL1 3D LiDAR Point-Cloud Engine
   * with 3D Curl-Vortex Digital Dust Morphing, Sweeping Volumetric Scan Plane,
   * Interactive 3D Magnetic Voxel Crystallization, and Trailing 3D Perspective Cubes.
   *
   * Graceful high-DPI Canvas2D 3D fallback if WebGL context is unavailable.
   * Designed for Vantage spatial-engineering aesthetic.
   */

  const POINT_COUNT = 16384;
  const SWEEP_PERIOD = 6.5;       // seconds per volumetric scan sweep
  const CYCLE_HOLD_SEC = 9.0;     // seconds per model before auto-morph
  const MORPH_DURATION_SEC = 2.2; // seconds for 3D curl-vortex dust transition
  const TURNTABLE_SPEED = 0.085;  // rad/s (~74s per full revolution)
  const MAX_PARALLAX_YAW = (8 * Math.PI) / 180;
  const MAX_PARALLAX_PITCH = (6 * Math.PI) / 180;
  const MAX_CUBES = 34;
  const CUBE_LIFE_SEC = 0.85;
  const DUST_PER_CUBE = 8;

  const MODEL_META = [
    { key: "building", label: "Tòa nhà & Cần trục", code: "SITE-01 // TOWER CRANE", points: POINT_COUNT, centerY: 0.12, halfH: 1.32, halfW: 1.66 },
    { key: "car", label: "Siêu xe thể thao", code: "VEH-02 // AERO COUPE", points: POINT_COUNT, centerY: -0.14, halfH: 0.78, halfW: 1.56 },
    { key: "motorcycle", label: "Mô tô thể thao", code: "VEH-03 // SPORTBIKE", points: POINT_COUNT, centerY: -0.06, halfH: 0.84, halfW: 1.38 },
    { key: "robot", label: "Robot hình người", code: "MECH-04 // HUMANOID UNIT", points: POINT_COUNT, centerY: 0.14, halfH: 1.20, halfW: 0.92 },
    { key: "human", label: "Hình thể con người", code: "BIO-05 // HUMAN FIGURE", points: POINT_COUNT, centerY: 0.10, halfH: 1.14, halfW: 0.88 },
    { key: "rocket", label: "Tên lửa không gian", code: "AERO-06 // ORBITAL LAUNCH", points: POINT_COUNT, centerY: 0.16, halfH: 1.36, halfW: 1.44 },
    { key: "city", label: "Cầu & Đô thị", code: "URB-07 // SKYLINE BRIDGE", points: POINT_COUNT, centerY: 0.04, halfH: 1.28, halfW: 1.66 },
  ];

  const MODEL_KEYS = MODEL_META.map((m) => m.key);
  const MODEL_BY_KEY = Object.fromEntries(MODEL_META.map((m) => [m.key, m]));

  // Theme color palettes (RGB normalized 0..1)
  const THEMES = {
    dark: {
      colLo: [0.355, 0.445, 0.545],     // crisp shadow steel
      colMid: [0.720, 0.815, 0.885],    // boosted steel midtone (+30% ultrawide clarity)
      colHi: [0.970, 0.988, 1.000],     // ice-steel peak highlight
      colSweep: [0.988, 0.996, 1.000],  // crisp ice-white scan plane
      colLime: [0.835, 1.000, 0.310],   // high-luminance Vantage Electric Lime
      colCubeSteel: [0.765, 0.855, 0.935],
      colCubeHi: [0.980, 0.994, 1.000],
      isLight: 0.0,
    },
    light: {
      colLo: [0.220, 0.295, 0.385],     // deep crisp slate on bright paper
      colMid: [0.125, 0.190, 0.270],    // sharp dark steel midtone
      colHi: [0.050, 0.090, 0.145],     // rich architectural ink-steel peak
      colSweep: [0.045, 0.285, 0.585],  // sharp cobalt scan crest on light paper
      colLime: [0.290, 0.515, 0.000],   // crisp high-contrast olive-lime on light paper
      colCubeSteel: [0.115, 0.180, 0.265],
      colCubeHi: [0.045, 0.290, 0.585],
      isLight: 1.0,
    },
  };

  /* -------------------------------------------------------------------------- */
  /*  Deterministic PRNG & 3D Math Utilities                                    */
  /* -------------------------------------------------------------------------- */
  function createRng(seed) {
    let a = seed >>> 0;
    return function next() {
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function clamp(v, lo, hi) {
    return v < lo ? lo : v > hi ? hi : v;
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function smoothstep(e0, e1, x) {
    const t = clamp((x - e0) / (e1 - e0), 0, 1);
    return t * t * (3 - 2 * t);
  }

  function rotateVec3(x, y, z, rx, ry, rz) {
    let tx = x, ty = y, tz = z;
    if (rx) {
      const c = Math.cos(rx), s = Math.sin(rx);
      const ny = ty * c - tz * s;
      const nz = ty * s + tz * c;
      ty = ny; tz = nz;
    }
    if (ry) {
      const c = Math.cos(ry), s = Math.sin(ry);
      const nx = tx * c + tz * s;
      const nz = -tx * s + tz * c;
      tx = nx; tz = nz;
    }
    if (rz) {
      const c = Math.cos(rz), s = Math.sin(rz);
      const nx = tx * c - ty * s;
      const ny = tx * s + ty * c;
      tx = nx; ty = ny;
    }
    return [tx, ty, tz];
  }

  function mat4Perspective(out, fovY, aspect, near, far, shiftX = 0, shiftY = 0) {
    const f = 1.0 / Math.tan(fovY * 0.5);
    const nf = 1 / (near - far);
    out.fill(0);
    out[0] = f / Math.max(0.1, aspect);
    out[5] = f;
    out[8] = -shiftX;
    out[9] = -shiftY;
    out[10] = (far + near) * nf;
    out[11] = -1;
    out[14] = 2 * far * near * nf;
    return out;
  }

  function mat4LookAt(out, eye, target, up) {
    let zx = eye[0] - target[0];
    let zy = eye[1] - target[1];
    let zz = eye[2] - target[2];
    let len = Math.hypot(zx, zy, zz) || 1;
    zx /= len; zy /= len; zz /= len;

    let xx = up[1] * zz - up[2] * zy;
    let xy = up[2] * zx - up[0] * zz;
    let xz = up[0] * zy - up[1] * zx;
    len = Math.hypot(xx, xy, xz) || 1;
    xx /= len; xy /= len; xz /= len;

    const yx = zy * xz - zz * xy;
    const yy = zz * xx - zx * xz;
    const yz = zx * xy - zy * xx;

    out[0] = xx; out[1] = yx; out[2] = zx; out[3] = 0;
    out[4] = xy; out[5] = yy; out[6] = zy; out[7] = 0;
    out[8] = xz; out[9] = yz; out[10] = zz; out[11] = 0;
    out[12] = -(xx * eye[0] + xy * eye[1] + xz * eye[2]);
    out[13] = -(yx * eye[0] + yy * eye[1] + yz * eye[2]);
    out[14] = -(zx * eye[0] + zy * eye[1] + zz * eye[2]);
    out[15] = 1;
    return out;
  }

  function mat4RotateY(out, angle) {
    const c = Math.cos(angle), s = Math.sin(angle);
    out[0] = c; out[1] = 0; out[2] = -s; out[3] = 0;
    out[4] = 0; out[5] = 1; out[6] = 0; out[7] = 0;
    out[8] = s; out[9] = 0; out[10] = c; out[11] = 0;
    out[12] = 0; out[13] = 0; out[14] = 0; out[15] = 1;
    return out;
  }

  function mat4Multiply(out, a, b) {
    for (let c = 0; c < 4; c++) {
      const b0 = b[c * 4], b1 = b[c * 4 + 1], b2 = b[c * 4 + 2], b3 = b[c * 4 + 3];
      out[c * 4 + 0] = a[0] * b0 + a[4] * b1 + a[8] * b2 + a[12] * b3;
      out[c * 4 + 1] = a[1] * b0 + a[5] * b1 + a[9] * b2 + a[13] * b3;
      out[c * 4 + 2] = a[2] * b0 + a[6] * b1 + a[10] * b2 + a[14] * b3;
      out[c * 4 + 3] = a[3] * b0 + a[7] * b1 + a[11] * b2 + a[15] * b3;
    }
    return out;
  }

  function mat4Invert(out, m) {
    const m00 = m[0], m01 = m[1], m02 = m[2], m03 = m[3];
    const m10 = m[4], m11 = m[5], m12 = m[6], m13 = m[7];
    const m20 = m[8], m21 = m[9], m22 = m[10], m23 = m[11];
    const m30 = m[12], m31 = m[13], m32 = m[14], m33 = m[15];

    const b00 = m00 * m11 - m01 * m10;
    const b01 = m00 * m12 - m02 * m10;
    const b02 = m00 * m13 - m03 * m10;
    const b03 = m01 * m12 - m02 * m11;
    const b04 = m01 * m13 - m03 * m11;
    const b05 = m02 * m13 - m03 * m12;
    const b06 = m20 * m31 - m21 * m30;
    const b07 = m20 * m32 - m22 * m30;
    const b08 = m20 * m33 - m23 * m30;
    const b09 = m21 * m32 - m22 * m31;
    const b10 = m21 * m33 - m23 * m31;
    const b11 = m22 * m33 - m23 * m32;

    let det = b00 * b11 - b01 * b10 + b02 * b09 + b03 * b08 - b04 * b07 + b05 * b06;
    if (!det) return null;
    det = 1.0 / det;

    out[0] = (m11 * b11 - m12 * b10 + m13 * b09) * det;
    out[1] = (m02 * b10 - m01 * b11 - m03 * b09) * det;
    out[2] = (m31 * b05 - m32 * b04 + m33 * b03) * det;
    out[3] = (m22 * b04 - m21 * b05 - m23 * b03) * det;
    out[4] = (m12 * b08 - m10 * b11 - m13 * b07) * det;
    out[5] = (m00 * b11 - m02 * b08 + m03 * b07) * det;
    out[6] = (m32 * b02 - m30 * b05 - m33 * b01) * det;
    out[7] = (m20 * b05 - m22 * b02 + m23 * b01) * det;
    out[8] = (m10 * b10 - m11 * b08 + m13 * b06) * det;
    out[9] = (m01 * b08 - m00 * b10 - m03 * b06) * det;
    out[10] = (m30 * b04 - m31 * b02 + m33 * b00) * det;
    out[11] = (m21 * b02 - m20 * b04 - m23 * b00) * det;
    out[12] = (m11 * b07 - m10 * b09 - m12 * b06) * det;
    out[13] = (m00 * b09 - m01 * b07 + m02 * b06) * det;
    out[14] = (m31 * b01 - m30 * b03 - m32 * b00) * det;
    out[15] = (m20 * b03 - m21 * b01 + m22 * b00) * det;
    return out;
  }

  function unprojectNdc(invMat, ndcX, ndcY, ndcZ) {
    const x = invMat[0] * ndcX + invMat[4] * ndcY + invMat[8] * ndcZ + invMat[12];
    const y = invMat[1] * ndcX + invMat[5] * ndcY + invMat[9] * ndcZ + invMat[13];
    const z = invMat[2] * ndcX + invMat[6] * ndcY + invMat[10] * ndcZ + invMat[14];
    const w = invMat[3] * ndcX + invMat[7] * ndcY + invMat[11] * ndcZ + invMat[15] || 1;
    return [x / w, y / w, z / w];
  }

  function computeRayFromNdc(invMat, ndcX, ndcY) {
    const pNear = unprojectNdc(invMat, ndcX, ndcY, -1);
    const pFar = unprojectNdc(invMat, ndcX, ndcY, 1);
    let dx = pFar[0] - pNear[0];
    let dy = pFar[1] - pNear[1];
    let dz = pFar[2] - pNear[2];
    const len = Math.hypot(dx, dy, dz) || 1;
    return {
      origin: pNear,
      dir: [dx / len, dy / len, dz / len],
    };
  }

  /* -------------------------------------------------------------------------- */
  /*  Structured 3D Surface & Edge Point-Cloud Geometry Toolkit (16,384 pts)    */
  /* -------------------------------------------------------------------------- */
  class ModelBuilder {
    constructor(seed, totalPoints = POINT_COUNT) {
      this.rng = createRng(seed);
      this.totalPoints = totalPoints;
      this.ops = [];
      this.positions = new Float32Array(totalPoints * 3);
      this.groups = new Float32Array(totalPoints);
      this.weights = new Float32Array(totalPoints);
      this.cursor = 0;
    }

    push(x, y, z, grp, w) {
      if (this.cursor >= this.totalPoints) return;
      const i = this.cursor++;
      this.positions[i * 3] = x;
      this.positions[i * 3 + 1] = y;
      this.positions[i * 3 + 2] = z;
      this.groups[i] = grp;
      this.weights[i] = w;
    }

    schedule(weightVal, fn) {
      if (weightVal > 0) this.ops.push({ weight: weightVal, fn });
    }

    // Add single edge/line with crisp uniform density + micro-jitter
    line(p0, p1, pts, grp = 1, w = 1.0, jitter = 0.0022) {
      this.schedule(pts, (count) => {
        const rng = this.rng;
        for (let i = 0; i < count; i++) {
          const t = count === 1 ? 0.5 : (i + rng() * 0.65) / count;
          const jx = (rng() - 0.5) * jitter;
          const jy = (rng() - 0.5) * jitter;
          const jz = (rng() - 0.5) * jitter;
          this.push(
            p0[0] + (p1[0] - p0[0]) * t + jx,
            p0[1] + (p1[1] - p0[1]) * t + jy,
            p0[2] + (p1[2] - p0[2]) * t + jz,
            grp,
            w
          );
        }
      });
    }

    // Add polyline proportional to segment lengths
    polyline(points, closed, pts, grp = 1, w = 1.0, jitter = 0.0022) {
      if (points.length < 2) return;
      const segs = [];
      let totalLen = 0;
      const n = closed ? points.length : points.length - 1;
      for (let i = 0; i < n; i++) {
        const a = points[i];
        const b = points[(i + 1) % points.length];
        const l = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
        if (l > 1e-5) {
          segs.push({ a, b, l });
          totalLen += l;
        }
      }
      if (!totalLen) return;
      for (const s of segs) {
        this.line(s.a, s.b, Math.max(1, pts * (s.l / totalLen)), grp, w, jitter);
      }
    }

    // Oriented box with crisp architectural edges + optional outer face sampling
    box(cx, cy, cz, sx, sy, sz, rotY, pts, grp = 1, edgeRatio = 0.62, wEdge = 1.05, wFace = 0.72, jitter = 0.003) {
      const hx = sx * 0.5, hy = sy * 0.5, hz = sz * 0.5;
      const corners = [
        [-hx, -hy, -hz], [hx, -hy, -hz], [hx, -hy, hz], [-hx, -hy, hz],
        [-hx,  hy, -hz], [hx,  hy, -hz], [hx,  hy, hz], [-hx,  hy, hz],
      ].map(([x, y, z]) => {
        const r = rotateVec3(x, y, z, 0, rotY, 0);
        return [cx + r[0], cy + r[1], cz + r[2]];
      });

      const edgePairs = [
        [0, 1], [1, 2], [2, 3], [3, 0],
        [4, 5], [5, 6], [6, 7], [7, 4],
        [0, 4], [1, 5], [2, 6], [3, 7],
      ];
      const edgePts = pts * edgeRatio;
      const facePts = pts * (1 - edgeRatio);

      // Weight edges by length
      const lenSum = 4 * (sx + sy + sz) || 1;
      for (const [i0, i1] of edgePairs) {
        const a = corners[i0], b = corners[i1];
        const l = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
        this.line(a, b, Math.max(2, edgePts * (l / lenSum)), grp, wEdge, jitter * 0.7);
      }

      if (facePts > 0.5) {
        this.schedule(facePts, (count) => {
          const rng = this.rng;
          const aXY = sx * sy, aXZ = sx * sz, aYZ = sy * sz;
          const totalA = aXY + aXZ + aYZ || 1;
          for (let i = 0; i < count; i++) {
            const pick = rng() * totalA;
            const sign = rng() < 0.5 ? -1 : 1;
            let lx, ly, lz;
            if (pick < aXY) {
              lx = (rng() - 0.5) * sx;
              ly = (rng() - 0.5) * sy;
              lz = sign * hz;
            } else if (pick < aXY + aXZ) {
              lx = (rng() - 0.5) * sx;
              ly = sign * hy;
              lz = (rng() - 0.5) * sz;
            } else {
              lx = sign * hx;
              ly = (rng() - 0.5) * sy;
              lz = (rng() - 0.5) * sz;
            }
            const r = rotateVec3(lx, ly, lz, 0, rotY, 0);
            this.push(cx + r[0], cy + r[1], cz + r[2], grp, wFace);
          }
        });
      }
    }

    // Oriented wireframe-only box with optional floor slabs along Y
    tieredBox(cx, cy, cz, sx, sy, sz, rotY, floors, colsPerSide, pts, grp = 1) {
      this.box(cx, cy, cz, sx, sy, sz, rotY, pts * 0.34, grp, 0.75, 1.05, 0.65, 0.0025);
      const hx = sx * 0.5, hz = sz * 0.5;
      // Floor slab perimeter rings
      if (floors > 0) {
        const ringBudget = (pts * 0.42) / floors;
        for (let f = 1; f <= floors; f++) {
          const y = cy - sy * 0.5 + (sy * f) / (floors + 1);
          const rect = [
            [-hx, y, -hz], [hx, y, -hz], [hx, y, hz], [-hx, y, hz],
          ].map(([x, yy, z]) => {
            const r = rotateVec3(x, yy - cy, z, 0, rotY, 0);
            return [cx + r[0], cy + r[1], cz + r[2]];
          });
          this.polyline(rect, true, ringBudget, grp, 0.96, 0.002);
        }
      }
      // Vertical facade mullions
      if (colsPerSide > 0) {
        const colList = [];
        for (let c = 1; c < colsPerSide; c++) {
          const t = -0.5 + c / colsPerSide;
          colList.push([t * sx, -hz], [t * sx, hz], [-hx, t * sz], [hx, t * sz]);
        }
        const colBudget = (pts * 0.24) / Math.max(1, colList.length);
        for (const [lx, lz] of colList) {
          const r = rotateVec3(lx, 0, lz, 0, rotY, 0);
          this.line(
            [cx + r[0], cy - sy * 0.5, cz + r[2]],
            [cx + r[0], cy + sy * 0.5, cz + r[2]],
            colBudget,
            grp,
            0.88,
            0.002
          );
        }
      }
    }

    // Cylinder / frustum along p0 -> p1 with circular contour rings & longitudinal ribs
    cylinder(p0, p1, r0, r1, pts, grp = 1, opts = {}) {
      const rings = opts.rings ?? 5;
      const ribs = opts.ribs ?? 6;
      const cap0 = opts.cap0 ?? false;
      const cap1 = opts.cap1 ?? false;
      const w = opts.weight ?? 0.95;

      let tx = p1[0] - p0[0], ty = p1[1] - p0[1], tz = p1[2] - p0[2];
      const len = Math.hypot(tx, ty, tz) || 1;
      tx /= len; ty /= len; tz /= len;
      const ref = Math.abs(ty) < 0.9 ? [0, 1, 0] : [1, 0, 0];
      // u = normalize(cross(ref, t))
      let ux = ref[1] * tz - ref[2] * ty;
      let uy = ref[2] * tx - ref[0] * tz;
      let uz = ref[0] * ty - ref[1] * tx;
      const ul = Math.hypot(ux, uy, uz) || 1;
      ux /= ul; uy /= ul; uz /= ul;
      const vx = ty * uz - tz * uy;
      const vy = tz * ux - tx * uz;
      const vz = tx * uy - ty * ux;

      this.schedule(pts, (count) => {
        const rng = this.rng;
        const ringShare = Math.floor(count * 0.45);
        const ribShare = Math.floor(count * 0.25);
        const surfShare = count - ringShare - ribShare;

        for (let i = 0; i < ringShare; i++) {
          const ringIdx = rings > 1 ? i % rings : 0;
          const t = rings > 1 ? ringIdx / (rings - 1) : 0.5;
          const r = lerp(r0, r1, t);
          const a = ((Math.floor(i / rings) + rng() * 0.5) / Math.max(1, ringShare / rings)) * Math.PI * 2;
          const ca = Math.cos(a), sa = Math.sin(a);
          const cx = lerp(p0[0], p1[0], t);
          const cy = lerp(p0[1], p1[1], t);
          const cz = lerp(p0[2], p1[2], t);
          this.push(
            cx + (ux * ca + vx * sa) * r,
            cy + (uy * ca + vy * sa) * r,
            cz + (uz * ca + vz * sa) * r,
            grp,
            w
          );
        }

        for (let i = 0; i < ribShare; i++) {
          const ribIdx = ribs > 0 ? i % ribs : 0;
          const a = (ribIdx / Math.max(1, ribs)) * Math.PI * 2;
          const ca = Math.cos(a), sa = Math.sin(a);
          const t = rng();
          const r = lerp(r0, r1, t);
          const cx = lerp(p0[0], p1[0], t);
          const cy = lerp(p0[1], p1[1], t);
          const cz = lerp(p0[2], p1[2], t);
          this.push(
            cx + (ux * ca + vx * sa) * r,
            cy + (uy * ca + vy * sa) * r,
            cz + (uz * ca + vz * sa) * r,
            grp,
            w * 0.92
          );
        }

        for (let i = 0; i < surfShare; i++) {
          const capPick = (cap0 || cap1) ? rng() : 1.0;
          if (cap0 && capPick < 0.14) {
            const rad = r0 * Math.sqrt(rng());
            const a = rng() * Math.PI * 2;
            this.push(
              p0[0] + (ux * Math.cos(a) + vx * Math.sin(a)) * rad,
              p0[1] + (uy * Math.cos(a) + vy * Math.sin(a)) * rad,
              p0[2] + (uz * Math.cos(a) + vz * Math.sin(a)) * rad,
              grp,
              w * 0.78
            );
          } else if (cap1 && capPick >= 0.14 && capPick < 0.28) {
            const rad = r1 * Math.sqrt(rng());
            const a = rng() * Math.PI * 2;
            this.push(
              p1[0] + (ux * Math.cos(a) + vx * Math.sin(a)) * rad,
              p1[1] + (uy * Math.cos(a) + vy * Math.sin(a)) * rad,
              p1[2] + (uz * Math.cos(a) + vz * Math.sin(a)) * rad,
              grp,
              w * 0.78
            );
          } else {
            const t = rng();
            const r = lerp(r0, r1, t);
            const a = rng() * Math.PI * 2;
            const ca = Math.cos(a), sa = Math.sin(a);
            this.push(
              lerp(p0[0], p1[0], t) + (ux * ca + vx * sa) * r,
              lerp(p0[1], p1[1], t) + (uy * ca + vy * sa) * r,
              lerp(p0[2], p1[2], t) + (uz * ca + vz * sa) * r,
              grp,
              w * 0.78
            );
          }
        }
      });
    }

    // Torus or ring arc around X, Y, or Z axis
    torus(cx, cy, cz, majorR, minorR, axis, pts, grp = 1, w = 0.95, arcStart = 0, arcEnd = Math.PI * 2) {
      this.schedule(pts, (count) => {
        const rng = this.rng;
        for (let i = 0; i < count; i++) {
          const u = lerp(arcStart, arcEnd, (i + rng() * 0.5) / count);
          const v = (i % 8) * (Math.PI * 2 / 8) + (rng() - 0.5) * 0.4;
          const ringR = majorR + minorR * Math.cos(v);
          const off = minorR * Math.sin(v);
          const cu = Math.cos(u) * ringR, su = Math.sin(u) * ringR;
          if (axis === "z") {
            this.push(cx + cu, cy + su, cz + off, grp, w);
          } else if (axis === "x") {
            this.push(cx + off, cy + cu, cz + su, grp, w);
          } else {
            this.push(cx + cu, cy + off, cz + su, grp, w);
          }
        }
      });
    }

    // Multi-spoke automotive / sportbike wheel aligned along Z axis (axle along Z)
    wheel(cx, cy, cz, radius, width, spokes, pts, grp = 1, accentGrp = 2, leanX = 0) {
      const tireR = radius * 0.84;
      const minorR = radius * 0.16;
      const rimR = radius * 0.65;
      const halfW = width * 0.5;

      const emitLocal = (lx, ly, lz, g, w) => {
        const r = leanX ? rotateVec3(lx, ly, lz, leanX, 0, 0) : [lx, ly, lz];
        this.push(cx + r[0], cy + r[1], cz + r[2], g, w);
      };

      this.schedule(pts, (count) => {
        const rng = this.rng;
        const tireCnt = Math.floor(count * 0.48);
        const rimCnt = Math.floor(count * 0.24);
        const spokeCnt = Math.floor(count * 0.20);
        const calCnt = count - tireCnt - rimCnt - spokeCnt;

        for (let i = 0; i < tireCnt; i++) {
          const u = ((i + rng() * 0.5) / tireCnt) * Math.PI * 2;
          const v = rng() * Math.PI * 2;
          const r = tireR + minorR * Math.cos(v);
          const z = halfW * 0.72 * Math.sin(v);
          emitLocal(Math.cos(u) * r, Math.sin(u) * r, z, grp, 0.92);
        }

        for (let i = 0; i < rimCnt; i++) {
          const u = ((i + rng() * 0.4) / rimCnt) * Math.PI * 2;
          const side = i % 3 === 0 ? -halfW * 0.72 : i % 3 === 1 ? halfW * 0.72 : 0;
          const r = i % 3 === 2 ? rimR * 0.46 : rimR;
          emitLocal(Math.cos(u) * r, Math.sin(u) * r, side, grp, 1.05);
        }

        for (let i = 0; i < spokeCnt; i++) {
          const sp = i % spokes;
          const baseA = (sp / spokes) * Math.PI * 2;
          const split = (i % 2 === 0 ? -1 : 1) * 0.08;
          const t = rng();
          const r = lerp(rimR * 0.22, rimR * 0.98, t);
          const a = baseA + split * t;
          const z = (rng() < 0.5 ? -1 : 1) * halfW * 0.62;
          emitLocal(Math.cos(a) * r, Math.sin(a) * r, z, grp, 1.0);
        }

        // Brake caliper highlight
        for (let i = 0; i < calCnt; i++) {
          const u = lerp(0.25, 0.95, rng());
          const r = lerp(rimR * 0.36, rimR * 0.62, rng());
          const z = (rng() < 0.5 ? -1 : 1) * halfW * 0.42;
          emitLocal(Math.cos(u) * r, Math.sin(u) * r, z, accentGrp, 1.15);
        }
      });
    }

    // Ellipsoid shell with clean latitude/longitude contours + Fibonacci surface points
    ellipsoid(cx, cy, cz, rx, ry, rz, rotX, rotY, rotZ, pts, grp = 1, w = 0.9, opts = {}) {
      const latRings = opts.latRings ?? 6;
      const lonRibs = opts.lonRibs ?? 8;
      const yClampMin = opts.yClampMin ?? -1.0;
      const yClampMax = opts.yClampMax ?? 1.0;

      this.schedule(pts, (count) => {
        const rng = this.rng;
        const golden = Math.PI * (3 - Math.sqrt(5));
        const contourShare = Math.floor(count * 0.42);

        for (let i = 0; i < count; i++) {
          let nx, ny, nz, ptW = w;
          if (i < contourShare && latRings > 0) {
            if (i % 2 === 0) {
              // Latitude contour ring
              const ringIdx = (i >> 1) % latRings;
              const v = lerp(yClampMin * 0.88, yClampMax * 0.88, (ringIdx + 0.5) / latRings);
              const rad = Math.sqrt(Math.max(0, 1 - v * v));
              const theta = rng() * Math.PI * 2;
              nx = rad * Math.cos(theta);
              ny = v;
              nz = rad * Math.sin(theta);
              ptW = w * 1.05;
            } else {
              // Longitude meridian rib
              const ribIdx = (i >> 1) % lonRibs;
              const theta = (ribIdx / lonRibs) * Math.PI * 2;
              const v = lerp(yClampMin, yClampMax, rng());
              const rad = Math.sqrt(Math.max(0, 1 - v * v));
              nx = rad * Math.cos(theta);
              ny = v;
              nz = rad * Math.sin(theta);
              ptW = w * 1.02;
            }
          } else {
            const idx = i - contourShare;
            const span = Math.max(1, count - contourShare);
            const y = lerp(yClampMin, yClampMax, (idx + 0.5) / span);
            const rad = Math.sqrt(Math.max(0, 1 - y * y));
            const theta = golden * idx + rng() * 0.12;
            nx = rad * Math.cos(theta);
            ny = y;
            nz = rad * Math.sin(theta);
            ptW = w * 0.82;
          }
          const r = rotateVec3(nx * rx, ny * ry, nz * rz, rotX, rotY, rotZ);
          this.push(cx + r[0], cy + r[1], cz + r[2], grp, ptW);
        }
      });
    }

    // Parametric sculpted mesh (car/motorcycle panels) with crisp U/V contour ribs
    parametric(uRibs, vRibs, evalFn, pts, grp = 1, w = 0.92) {
      this.schedule(pts, (count) => {
        const rng = this.rng;
        const uShare = Math.floor(count * 0.36);
        const vShare = Math.floor(count * 0.32);
        const fillShare = count - uShare - vShare;

        for (let i = 0; i < uShare; i++) {
          const u = (i % uRibs) / Math.max(1, uRibs - 1);
          const v = rng();
          const p = evalFn(u, v);
          this.push(p[0], p[1], p[2], grp, w * 1.06);
        }
        for (let i = 0; i < vShare; i++) {
          const v = (i % vRibs) / Math.max(1, vRibs - 1);
          const u = rng();
          const p = evalFn(u, v);
          this.push(p[0], p[1], p[2], grp, w * 1.02);
        }
        for (let i = 0; i < fillShare; i++) {
          const p = evalFn(rng(), rng());
          this.push(p[0], p[1], p[2], grp, w * 0.76);
        }
      });
    }

    // 3D Lattice Truss (for crane mast, crane jib, counter-jib)
    latticeTruss(p0, p1, halfW, halfD, bays, pts, grp = 1, w = 1.08) {
      let tx = p1[0] - p0[0], ty = p1[1] - p0[1], tz = p1[2] - p0[2];
      const len = Math.hypot(tx, ty, tz) || 1;
      tx /= len; ty /= len; tz /= len;
      const ref = Math.abs(ty) < 0.9 ? [0, 1, 0] : [0, 0, 1];
      let rx = ref[1] * tz - ref[2] * ty;
      let ry = ref[2] * tx - ref[0] * tz;
      let rz = ref[0] * ty - ref[1] * tx;
      const rl = Math.hypot(rx, ry, rz) || 1;
      rx /= rl; ry /= rl; rz /= rl;
      const fx = ty * rz - tz * ry;
      const fy = tz * rx - tx * rz;
      const fz = tx * ry - ty * rx;

      const cornerAt = (t, sx, sz) => [
        lerp(p0[0], p1[0], t) + rx * sx * halfW + fx * sz * halfD,
        lerp(p0[1], p1[1], t) + ry * sx * halfW + fy * sz * halfD,
        lerp(p0[2], p1[2], t) + rz * sx * halfW + fz * sz * halfD,
      ];

      const signs = [[-1, -1], [1, -1], [1, 1], [-1, 1]];
      const chordBudget = pts * 0.36;
      const braceBudget = pts * 0.64;

      // 4 main corner chords
      for (const [sx, sz] of signs) {
        this.line(cornerAt(0, sx, sz), cornerAt(1, sx, sz), chordBudget * 0.25, grp, w, 0.0015);
      }

      // Bays: horizontal ring + diagonal cross struts
      const perBay = braceBudget / Math.max(1, bays);
      for (let b = 0; b < bays; b++) {
        const t0 = b / bays;
        const t1 = (b + 1) / bays;
        const ring = signs.map(([sx, sz]) => cornerAt(t1, sx, sz));
        this.polyline(ring, true, perBay * 0.38, grp, w * 0.94, 0.0015);
        // Diagonal bracing on all 4 sides
        for (let s = 0; s < 4; s++) {
          const cA = signs[s];
          const cB = signs[(s + 1) % 4];
          const flip = (b + s) % 2 === 0;
          const a = flip ? cornerAt(t0, cA[0], cA[1]) : cornerAt(t0, cB[0], cB[1]);
          const bPt = flip ? cornerAt(t1, cB[0], cB[1]) : cornerAt(t1, cA[0], cA[1]);
          this.line(a, bPt, (perBay * 0.62) / 4, grp, w * 0.92, 0.0015);
        }
      }
    }

    // Contoured LiDAR survey ground floor (concentric rings + dense topographic scan sweeps)
    terrain(cx, cz, radius, yBase, waveFn, pts, grp = 0, w = 0.68) {
      this.schedule(pts, (count) => {
        const rng = this.rng;
        const ringCnt = Math.floor(count * 0.44);
        const gridCnt = count - ringCnt;
        const rings = 20;
        for (let i = 0; i < ringCnt; i++) {
          const rIdx = i % rings;
          const r = radius * (0.10 + 0.90 * ((rIdx + 0.35) / rings));
          const a = ((Math.floor(i / rings) + rng() * 0.35) / Math.max(1, ringCnt / rings)) * Math.PI * 2;
          const x = cx + Math.cos(a) * r;
          const z = cz + Math.sin(a) * r;
          const y = yBase + waveFn(x, z);
          this.push(x, y, z, grp, w * 1.12);
        }
        const side = Math.max(16, Math.floor(Math.sqrt(gridCnt * 1.35)));
        for (let i = 0; i < gridCnt; i++) {
          const u = Math.pow(rng(), 0.78);
          const r = u * radius;
          const a = ((i % side) / side) * Math.PI * 2 + (rng() - 0.5) * 0.14;
          const x = cx + Math.cos(a) * r;
          const z = cz + Math.sin(a) * r;
          const y = yBase + waveFn(x, z);
          this.push(x, y, z, grp, w * (1.0 - 0.18 * u));
        }
      });
    }

    finalize() {
      const totalWeight = this.ops.reduce((acc, op) => acc + op.weight, 0) || 1;
      let allocated = 0;
      const counts = this.ops.map((op) => {
        const c = Math.max(1, Math.floor((op.weight / totalWeight) * this.totalPoints));
        allocated += c;
        return c;
      });

      // Adjust so exact sum === totalPoints
      let diff = this.totalPoints - allocated;
      let idx = 0;
      while (diff > 0 && counts.length > 0) {
        counts[idx % counts.length]++;
        diff--;
        idx++;
      }
      while (diff < 0 && counts.length > 0) {
        const k = idx % counts.length;
        if (counts[k] > 1) {
          counts[k]--;
          diff++;
        }
        idx++;
      }

      for (let i = 0; i < this.ops.length; i++) {
        this.ops[i].fn(counts[i]);
      }

      // Safety pad if rounding left any slack
      while (this.cursor < this.totalPoints) {
        const ref = Math.max(0, this.cursor - 1);
        this.push(
          this.positions[ref * 3],
          this.positions[ref * 3 + 1],
          this.positions[ref * 3 + 2],
          this.groups[ref],
          this.weights[ref]
        );
      }

      return {
        positions: this.positions,
        groups: this.groups,
        weights: this.weights,
      };
    }
  }

  /* -------------------------------------------------------------------------- */
  /*  5 Detailed Unmistakable Procedural 3D Models                              */
  /* -------------------------------------------------------------------------- */

  function buildBuildingModel() {
    const b = new ModelBuilder(104729, POINT_COUNT);
    const yGround = -0.82;
    const wave = (x, z) =>
      0.032 * Math.sin(x * 1.45 + 0.4) * Math.cos(z * 1.35) +
      0.018 * Math.cos((x + z) * 2.1);

    // 1. Contoured LiDAR terrain floor (Group 0)
    b.terrain(0.05, 0.05, 2.42, yGround, wave, 4200, 0, 0.72);

    // 2. Detected Lime Stockpile / Survey Mound on right (Group 2 — direct nod to vantage.jpg!)
    b.schedule(780, (count) => {
      const rng = b.rng;
      const mx = 1.18, mz = 0.62, mR = 0.44, mH = 0.24;
      for (let i = 0; i < count; i++) {
        const r = Math.sqrt(rng()) * mR;
        const a = rng() * Math.PI * 2;
        const x = mx + Math.cos(a) * r;
        const z = mz + Math.sin(a) * r;
        const u = 1 - (r / mR) * (r / mR);
        const y = yGround + wave(x, z) + mH * u * (0.9 + 0.1 * Math.sin(a * 3));
        b.push(x, y, z, 2, 1.18);
      }
    });

    // 3. Stepped Concrete Podium Deck / Level 1-3 Plaza (Group 1)
    const tx = -0.26, tz = 0.08;
    b.tieredBox(tx, yGround + 0.11, tz, 1.26, 0.22, 1.02, 0.08, 2, 7, 1650, 1);
    // Podium entry canopy & plaza parapet
    b.box(tx + 0.32, yGround + 0.24, tz + 0.32, 0.54, 0.04, 0.40, 0.08, 290, 1, 0.78);

    // 4. Main Skyscraper Tower Shaft (Group 1)
    const towerY0 = yGround + 0.22;
    const tier1H = 1.02;
    b.tieredBox(tx - 0.04, towerY0 + tier1H * 0.5, tz - 0.02, 0.66, tier1H, 0.66, 0.08, 9, 5, 3800, 1);
    // Interior elevator core column
    b.box(tx - 0.04, towerY0 + tier1H * 0.52, tz - 0.02, 0.23, tier1H * 1.04, 0.23, 0.08, 560, 1, 0.68);
    // Active survey floor highlight band (Group 2 Electric Lime)
    b.box(tx - 0.04, towerY0 + 0.60, tz - 0.02, 0.69, 0.030, 0.69, 0.08, 250, 2, 0.92, 1.25);

    // 5. Upper Setback Crown + Mechanical Penthouse + Spire (Group 1 + 2)
    const tier2H = 0.40;
    const tier2Y = towerY0 + tier1H + tier2H * 0.5;
    b.tieredBox(tx - 0.04, tier2Y, tz - 0.02, 0.46, tier2H, 0.46, 0.08, 3, 4, 1180, 1);
    const crownTop = towerY0 + tier1H + tier2H;
    b.box(tx - 0.04, crownTop + 0.08, tz - 0.02, 0.23, 0.16, 0.23, 0.08, 310, 1, 0.75);
    // Rooftop antenna spire
    b.cylinder([tx - 0.04, crownTop + 0.16, tz - 0.02], [tx - 0.04, crownTop + 0.54, tz - 0.02], 0.030, 0.006, 200, 1, { rings: 6, ribs: 4 });
    // Beacon tip (Group 2)
    b.ellipsoid(tx - 0.04, crownTop + 0.55, tz - 0.02, 0.024, 0.024, 0.024, 0, 0, 0, 60, 2, 1.3);

    // 6. Unmistakable Lattice Tower Crane (standing beside tower!)
    const cx = 0.58, cz = -0.24;
    const mastTop = 0.94;
    const jibY = mastTop;
    const apexY = mastTop + 0.30;
    // Crane concrete base pad
    b.box(cx, yGround + 0.05, cz, 0.32, 0.10, 0.32, -0.35, 220, 1, 0.75);
    // Vertical lattice mast
    b.latticeTruss([cx, yGround + 0.10, cz], [cx, mastTop, cz], 0.078, 0.078, 12, 1150, 1, 1.12);
    // Slewing collar + operator cab (with lime cab window)
    const jibAngle = -0.32;
    const jDir = [-Math.cos(jibAngle), 0, Math.sin(jibAngle)]; // pointing across toward building!
    b.cylinder([cx, mastTop - 0.06, cz], [cx, mastTop + 0.03, cz], 0.10, 0.10, 140, 1, { rings: 3, ribs: 6 });
    b.box(cx + 0.09, mastTop - 0.03, cz + 0.09, 0.12, 0.12, 0.11, jibAngle, 180, 2, 0.85, 1.2);
    // A-frame cathead apex tower
    const apexPt = [cx, apexY, cz];
    b.line([cx - 0.08, mastTop, cz - 0.08], apexPt, 70, 1, 1.12);
    b.line([cx + 0.08, mastTop, cz - 0.08], apexPt, 70, 1, 1.12);
    b.line([cx + 0.08, mastTop, cz + 0.08], apexPt, 70, 1, 1.12);
    b.line([cx - 0.08, mastTop, cz + 0.08], apexPt, 70, 1, 1.12);
    // Long horizontal lattice jib reaching over skyscraper
    const jibLen = 1.48;
    const jibTip = [cx + jDir[0] * jibLen, jibY + 0.03, cz + jDir[2] * jibLen];
    b.latticeTruss([cx, jibY, cz], jibTip, 0.062, 0.065, 14, 1150, 1, 1.12);
    // Counter-jib + stacked concrete counterweights
    const cLen = 0.56;
    const cTip = [cx - jDir[0] * cLen, jibY + 0.01, cz - jDir[2] * cLen];
    b.latticeTruss([cx, jibY, cz], cTip, 0.058, 0.052, 5, 360, 1, 1.05);
    b.box(cx - jDir[0] * 0.44, jibY - 0.06, cz - jDir[2] * 0.44, 0.18, 0.15, 0.14, -jibAngle, 220, 1, 0.72);
    // Angled tie cables from A-frame apex to jib & counter-jib
    const midJib = [cx + jDir[0] * (jibLen * 0.56), jibY + 0.05, cz + jDir[2] * (jibLen * 0.56)];
    const tipTie = [cx + jDir[0] * (jibLen * 0.94), jibY + 0.07, cz + jDir[2] * (jibLen * 0.94)];
    b.line(apexPt, midJib, 130, 1, 1.08);
    b.line(apexPt, tipTie, 160, 1, 1.08);
    b.line(apexPt, cTip, 110, 1, 1.08);
    // Trolley carriage, hanging cable & lime hook block
    const trolleyPt = [cx + jDir[0] * 0.84, jibY - 0.04, cz + jDir[2] * 0.84];
    const hookY = 0.34;
    b.box(trolleyPt[0], trolleyPt[1], trolleyPt[2], 0.11, 0.06, 0.11, -jibAngle, 90, 1, 0.85);
    b.line(trolleyPt, [trolleyPt[0], hookY, trolleyPt[2]], 150, 1, 1.05);
    b.box(trolleyPt[0], hookY - 0.04, trolleyPt[2], 0.08, 0.09, 0.08, -jibAngle, 130, 2, 0.88, 1.28);

    return b.finalize();
  }

  function buildCarModel() {
    const b = new ModelBuilder(208391, POINT_COUNT);
    const yGround = -0.56;

    // 1. Subtle circular LiDAR survey turntable ring (Group 0)
    b.terrain(0, 0, 2.08, yGround, (x, z) => 0.008 * Math.sin(x * 2 + z * 2), 1650, 0, 0.54);

    // 2. 4 Cylindrical 3D Spoked Wheels (Group 1 + Group 2 calipers)
    const wheelR = 0.255, wheelW = 0.18;
    const wy = yGround + wheelR;
    const wxF = 0.86, wxR = -0.88, wz = 0.57;
    b.wheel(wxF, wy, wz, wheelR, wheelW, 6, 1020, 1, 2);
    b.wheel(wxF, wy, -wz, wheelR, wheelW, 6, 1020, 1, 2);
    b.wheel(wxR, wy, wz, wheelR * 1.03, wheelW * 1.12, 6, 1060, 1, 2);
    b.wheel(wxR, wy, -wz, wheelR * 1.03, wheelW * 1.12, 6, 1060, 1, 2);

    // 3. Sculpted Supercar Body Shell (Parametric upper + side surfaces)
    // Length X in [-1.42 .. +1.42] (rear to nose), u=0 rear -> u=1 nose; v=-1 left -> v=+1 right
    const bodyEval = (u, v) => {
      const x = lerp(-1.42, 1.42, u);
      const side = Math.abs(v);
      // Width profile: tapers gracefully at nose & rear tail, bulges slightly over wheel arches
      let halfW = 0.61;
      if (u > 0.78) halfW = lerp(0.61, 0.44, Math.pow((u - 0.78) / 0.22, 1.3));
      else if (u < 0.14) halfW = lerp(0.50, 0.61, u / 0.14);
      // Subtle fender flare over front/rear axles
      const frontWheel = Math.exp(-Math.pow((x - wxF) / 0.28, 2));
      const rearWheel = Math.exp(-Math.pow((x - wxR) / 0.30, 2));
      halfW += 0.045 * (frontWheel + rearWheel);

      // Centerline height profile (fastback supercar silhouette!)
      let yCenter;
      if (u > 0.64) {
        // Low sculpted front hood sloping down to splitter nose
        const k = (u - 0.64) / 0.36;
        yCenter = lerp(0.06, -0.22, Math.pow(k, 1.15));
      } else if (u > 0.44) {
        // Sloped windshield rising to roof peak
        const k = (u - 0.44) / 0.20;
        yCenter = lerp(0.36, 0.06, Math.pow(k, 0.92));
      } else if (u > 0.25) {
        // Sleek cabin roof crown
        const k = (u - 0.25) / 0.19;
        yCenter = 0.36 + 0.025 * Math.sin(k * Math.PI);
      } else {
        // Fastback rear decklid slope
        const k = u / 0.25;
        yCenter = lerp(0.04, 0.36, Math.pow(k, 0.78));
      }

      // Cabin width narrowing gracefully near roof peak
      const roofFactor = clamp((yCenter - 0.06) / 0.32, 0, 1);
      const cabinNarrow = 1.0 - 0.30 * roofFactor * Math.pow(side, 0.65);
      // Cross-section rounding across side Z
      let y = yCenter - 0.10 * Math.pow(side, 1.8) - 0.09 * roofFactor * Math.pow(side, 2.2);
      // Fender humps above wheels
      y += 0.045 * (frontWheel + rearWheel) * smoothstep(0.45, 0.95, side);

      // Wheel arch cutout clearance so tires read cleanly!
      const archF = Math.hypot(x - wxF, Math.max(0, y - wy));
      const archR = Math.hypot(x - wxR, Math.max(0, y - wy));
      if (side > 0.72 && (archF < wheelR * 1.16 || archR < wheelR * 1.2)) {
        y = Math.max(y, wy + wheelR * 0.92);
      }

      return [x, y, v * halfW * cabinNarrow];
    };

    b.parametric(28, 18, bodyEval, 5150, 1, 0.98);

    // 4. Lower Rocker Skirts, Door Sides, Wheel Arch Flares & Front Splitter
    const skirtEval = (u, v) => {
      const x = lerp(-1.40, 1.40, u);
      const sideSign = v < 0.5 ? -1 : 1;
      const tVert = v < 0.5 ? v * 2 : (v - 0.5) * 2;
      const topPt = bodyEval(u, sideSign);
      let yBot = yGround + 0.11;
      if (u > 0.85) yBot = yGround + 0.08; // front splitter
      if (u < 0.10) yBot = yGround + 0.14; // rear diffuser
      // Carve clean semicircular wheel arch openings
      const dF = Math.abs(x - wxF), dR = Math.abs(x - wxR);
      if (dF < wheelR * 1.18) {
        const archY = wy + Math.sqrt(Math.max(0, (wheelR * 1.18) ** 2 - dF * dF));
        yBot = Math.max(yBot, archY);
      }
      if (dR < wheelR * 1.22) {
        const archY = wy + Math.sqrt(Math.max(0, (wheelR * 1.22) ** 2 - dR * dR));
        yBot = Math.max(yBot, archY);
      }
      const y = lerp(yBot, topPt[1], tVert);
      const z = topPt[2] * lerp(1.02, 1.0, tVert);
      return [x, y, z];
    };
    b.parametric(24, 10, skirtEval, 2000, 1, 0.92);

    // Crisp Windshield Frame, A/B/C Pillars, Side Windows & Hood Character Lines
    // Sampled directly via bodyEval(u, v) so every pillar sits 100% flush on the car shell!
    const winPtsL = [
      bodyEval(0.45, 0.68),
      bodyEval(0.64, 0.78),
      bodyEval(0.64, -0.78),
      bodyEval(0.45, -0.68),
    ];
    b.polyline(winPtsL, true, 320, 1, 1.12);
    // Side window outlines & roofline contours flush on shell
    for (const s of [-1, 1]) {
      b.polyline([
        bodyEval(0.60, s * 0.86),
        bodyEval(0.44, s * 0.72),
        bodyEval(0.24, s * 0.72),
        bodyEval(0.12, s * 0.86),
      ], true, 240, 1, 1.08);
      // Hood crease & beltline character lines
      b.polyline([bodyEval(0.64, s * 0.56), bodyEval(0.82, s * 0.52), bodyEval(0.96, s * 0.42)], false, 110, 1, 1.08);
      // Side mirrors
      const mPt = bodyEval(0.56, s * 0.98);
      b.box(mPt[0], mPt[1] + 0.03, mPt[2] + s * 0.06, 0.11, 0.05, 0.08, s * 0.25, 95, 1, 0.8);
      // Side skirt sharp line
      b.line([-0.58, yGround + 0.10, s * 0.60], [0.56, yGround + 0.10, s * 0.59], 110, 1, 1.05);
    }

    // 5. Front Splitter Lip & Rear Diffuser Fins (Group 1)
    b.polyline([
      [1.36, yGround + 0.07, -0.46],
      [1.46, yGround + 0.07, -0.34],
      [1.48, yGround + 0.07, 0.0],
      [1.46, yGround + 0.07, 0.34],
      [1.36, yGround + 0.07, 0.46],
    ], false, 200, 1, 1.12);
    for (let f = -2; f <= 2; f++) {
      b.line([-1.42, yGround + 0.10, f * 0.15], [-1.24, yGround + 0.08, f * 0.15], 50, 1, 1.05);
    }

    // 6. Elevated GT Rear Spoiler Wing (Group 1)
    b.box(-1.35, 0.27, 0.0, 0.24, 0.025, 1.14, 0, 560, 1, 0.72, 1.12);
    for (const s of [-1, 1]) {
      b.box(-1.35, 0.25, s * 0.58, 0.28, 0.12, 0.02, 0, 120, 1, 0.8); // wing endplates
      b.line([-1.28, 0.08, s * 0.22], [-1.34, 0.26, s * 0.22], 70, 1, 1.08); // swan-neck upright
    }

    // 7. Lime Accent Headlights, DRL Blades & Rear Wrap-Around Lightbar (Group 2)
    for (const s of [-1, 1]) {
      // Sharp swept LED DRL headlight blade
      b.polyline([
        [1.22, -0.14, s * 0.46],
        [1.38, -0.20, s * 0.38],
        [1.30, -0.18, s * 0.27],
        [1.18, -0.13, s * 0.38],
      ], true, 220, 2, 1.25);
      // Side intake lime slash
      b.line([-0.38, -0.05, s * 0.61], [-0.46, 0.06, s * 0.59], 70, 2, 1.18);
    }
    // Rear full-width LED tail light bar + twin exhaust rings
    b.polyline([
      [-1.36, 0.02, -0.49],
      [-1.41, 0.02, 0.0],
      [-1.36, 0.02, 0.49],
    ], false, 240, 2, 1.25);
    b.polyline([
      [-1.37, -0.02, -0.46],
      [-1.41, -0.02, 0.0],
      [-1.37, -0.02, 0.46],
    ], false, 180, 2, 1.22);

    return b.finalize();
  }

  function buildMotorcycleModel() {
    const b = new ModelBuilder(309547, POINT_COUNT);
    const yGround = -0.62;
    const S = 1.16; // scale sportbike heroically to fill frame like car & building

    // 1. Subtle LiDAR Turntable Base (Group 0)
    b.terrain(0, 0, 2.02, yGround, (x, z) => 0.006 * Math.cos(x * 2.2) * Math.sin(z * 2.2), 1450, 0, 0.58);

    // Subtle sportbike lean angle (~5 deg) for unmistakable 3D stance
    const lean = 0.085;
    const tilt = (x, y, z) => {
      const sx = x * S, sy = (y - (-0.58)) * S + yGround, sz = z * S;
      const r = rotateVec3(sx, sy - yGround, sz, lean, 0, 0);
      return [r[0], yGround + r[1], r[2]];
    };

    // 2. Front & Rear Inline Spoked Sport Wheels (Group 1 + Group 2 brake calipers)
    const rRear = 0.31, rFront = 0.30;
    const rearAxle = tilt(-0.80, -0.58 + rRear, 0);
    const frontAxle = tilt(0.84, -0.58 + rFront, 0);
    b.wheel(rearAxle[0], rearAxle[1], rearAxle[2], rRear * S, 0.19 * S, 5, 2050, 1, 2, lean);
    b.wheel(frontAxle[0], frontAxle[1], frontAxle[2], rFront * S, 0.13 * S, 5, 1950, 1, 2, lean);
    // Twin front brake discs
    for (const s of [-1, 1]) {
      const dPos = tilt(0.84, -0.58 + rFront, s * 0.075);
      b.torus(dPos[0], dPos[1], dPos[2], 0.16 * S, 0.025 * S, "z", 180, 1, 1.0);
    }

    // 3. Angled Telescopic Front Fork, Triple Clamps & Clip-on Handlebars
    const steerTop = tilt(0.46, 0.36, 0);
    const steerBot = tilt(0.56, 0.14, 0);
    for (const s of [-1, 1]) {
      const fTop = tilt(0.46, 0.36, s * 0.085);
      const fBot = tilt(0.84, -0.58 + rFront, s * 0.085);
      b.cylinder(fTop, fBot, 0.028 * S, 0.022 * S, 340, 1, { rings: 9, ribs: 4 });
      // Handlebars + grips + levers
      const barIn = tilt(0.45, 0.36, s * 0.09);
      const barOut = tilt(0.36, 0.32, s * 0.30);
      b.cylinder(barIn, barOut, 0.018 * S, 0.018 * S, 170, 1, { rings: 5, ribs: 4 });
      // Bar-end mirrors
      b.ellipsoid(barOut[0] + 0.05, barOut[1] + 0.09, barOut[2] + s * 0.03, 0.048, 0.028, 0.018, 0, s * 0.3, 0, 85, 1, 0.96);
    }
    b.cylinder(tilt(0.46, 0.36, -0.095), tilt(0.46, 0.36, 0.095), 0.035, 0.035, 110, 1, { rings: 4, ribs: 4 });
    b.cylinder(tilt(0.56, 0.14, -0.095), tilt(0.56, 0.14, 0.095), 0.035, 0.035, 110, 1, { rings: 4, ribs: 4 });
    // Front fender hugging front wheel
    b.parametric(10, 6, (u, v) => {
      const ang = lerp(0.55, 2.15, u);
      const rad = rFront + 0.035;
      return tilt(0.84 + Math.cos(ang) * rad, -0.58 + rFront + Math.sin(ang) * rad, (v - 0.5) * 0.14);
    }, 340, 1, 0.96);

    // 4. Aggressive Sculpted Front Fairing, Side Fairing, Windscreen & Lime LED Headlight Visor
    b.parametric(16, 14, (u, v) => {
      const sv = (v - 0.5) * 2;
      const x = lerp(0.24, 0.94, u);
      const yTop = lerp(0.38, 0.08, Math.pow(u, 1.35));
      const yBot = lerp(-0.26, 0.02, Math.pow(u, 0.85));
      const y = lerp(yBot, yTop, 1 - Math.abs(sv) * 0.48);
      const halfW = lerp(0.18, 0.055, u) * (1 - 0.22 * Math.pow(u, 2));
      return tilt(x, y, sv * halfW);
    }, 1500, 1, 0.98);
    // Windscreen bubble
    b.parametric(10, 8, (u, v) => {
      const sv = (v - 0.5) * 2;
      const x = lerp(0.42, 0.72, u);
      const y = lerp(0.54, 0.22, u) - 0.05 * sv * sv;
      const z = sv * lerp(0.11, 0.15, u);
      return tilt(x, y, z);
    }, 340, 1, 1.05);
    // Lime headlight V-visor & intake accents (Group 2)
    for (const s of [-1, 1]) {
      b.polyline([
        tilt(0.92, 0.10, s * 0.02),
        tilt(0.82, 0.15, s * 0.10),
        tilt(0.74, 0.10, s * 0.12),
      ], false, 160, 2, 1.25);
    }

    // 5. Sculpted Ergonomic Fuel Tank (Group 1)
    b.parametric(14, 12, (u, v) => {
      const a = (v - 0.5) * Math.PI * 1.45;
      const x = lerp(-0.02, 0.46, u);
      const hump = Math.sin(Math.pow(u, 0.75) * Math.PI);
      const rY = 0.09 + 0.10 * hump;
      const rZ = 0.12 + 0.08 * Math.sin(u * Math.PI);
      const cy = lerp(0.14, 0.24, u) + 0.04 * hump;
      return tilt(x, cy + Math.cos(a) * rY, Math.sin(a) * rZ);
    }, 1250, 1, 1.0);

    // 6. Tubular Trellis Frame, Rounded Crankcase, V-Twin Cylinders & Belly Pan
    const frameNodes = [
      tilt(0.46, 0.34, 0), tilt(0.12, 0.18, 0), tilt(-0.18, 0.08, 0), tilt(-0.22, -0.22, 0), tilt(0.28, -0.18, 0),
    ];
    for (const s of [-1, 1]) {
      const off = (p) => [p[0], p[1], p[2] + s * 0.12 * S];
      b.line(off(frameNodes[0]), off(frameNodes[1]), 95, 1, 1.08);
      b.line(off(frameNodes[1]), off(frameNodes[2]), 95, 1, 1.08);
      b.line(off(frameNodes[1]), off(frameNodes[3]), 95, 1, 1.08);
      b.line(off(frameNodes[0]), off(frameNodes[4]), 95, 1, 1.08);
      b.line(off(frameNodes[3]), off(frameNodes[4]), 95, 1, 1.08);
    }
    // Rounded engine crankcase & clutch cover + V-twin cylinders + aerodynamic belly pan
    const engCenter = tilt(0.06, -0.16, 0);
    b.ellipsoid(engCenter[0], engCenter[1], engCenter[2], 0.22 * S, 0.15 * S, 0.14 * S, lean, 0, 0, 560, 1, 0.92, { latRings: 5, lonRibs: 6 });
    b.cylinder(tilt(0.04, -0.18, -0.14), tilt(0.04, -0.18, 0.14), 0.10 * S, 0.10 * S, 240, 1, { rings: 5, ribs: 6, cap0: true, cap1: true });
    b.cylinder(tilt(0.12, -0.06, 0), tilt(0.25, 0.14, 0), 0.09 * S, 0.09 * S, 260, 1, { rings: 6, ribs: 6 });
    b.cylinder(tilt(0.00, -0.06, 0), tilt(-0.11, 0.13, 0), 0.09 * S, 0.09 * S, 260, 1, { rings: 6, ribs: 6 });
    // Sculpted belly pan cowl under engine
    b.parametric(10, 8, (u, v) => {
      const sv = (v - 0.5) * 2;
      const x = lerp(-0.22, 0.44, u);
      const y = lerp(-0.34, -0.22, Math.abs(sv)) - 0.03 * Math.sin(u * Math.PI);
      const z = sv * 0.14 * Math.sin(0.2 + u * 2.4);
      return tilt(x, y, z);
    }, 340, 1, 0.98);

    // 7. Rear Swingarm, Coil Monoshock, Rider Saddle & Raised Sport Tail Cowl
    for (const s of [-1, 1]) {
      b.cylinder(tilt(-0.20, -0.22, s * 0.10), tilt(-0.80, -0.58 + rRear, s * 0.115), 0.032 * S, 0.026 * S, 230, 1, { rings: 7, ribs: 4 });
    }
    b.cylinder(tilt(-0.46, -0.14, 0), tilt(-0.22, 0.08, 0), 0.036 * S, 0.036 * S, 150, 2, { rings: 9, ribs: 3 });
    b.parametric(14, 8, (u, v) => {
      const sv = (v - 0.5) * 2;
      const x = lerp(-0.92, 0.02, u);
      const y = u > 0.55
        ? lerp(0.13, 0.11, (u - 0.55) / 0.45)
        : lerp(0.36, 0.13, u / 0.55);
      const halfW = lerp(0.05, 0.15, Math.sin(u * Math.PI * 0.85));
      return tilt(x, y - 0.035 * sv * sv, sv * halfW);
    }, 1050, 1, 0.98);
    b.polyline([tilt(-0.92, 0.35, -0.06), tilt(-0.95, 0.37, 0), tilt(-0.92, 0.35, 0.06)], false, 150, 2, 1.25);

    // 8. Twin Swept Exhaust Headers & Upswept Mufflers
    for (const s of [-1, 1]) {
      b.polyline([
        tilt(0.32, -0.02, s * 0.10),
        tilt(0.36, -0.34, s * 0.12),
        tilt(-0.14, -0.36, s * 0.14),
        tilt(-0.42, -0.26, s * 0.17),
      ], false, 240, 1, 1.04);
      b.cylinder(tilt(-0.42, -0.26, s * 0.17), tilt(-0.84, -0.05, s * 0.19), 0.052 * S, 0.064 * S, 340, 1, { rings: 8, ribs: 6, cap1: true });
    }

    return b.finalize();
  }

  function buildRobotModel() {
    const b = new ModelBuilder(412883, POINT_COUNT);
    const yGround = -0.88;

    // 1. Calibration Pedestal Survey Ring (Group 0)
    b.terrain(0, 0, 1.65, yGround, () => 0, 1450, 0, 0.55);
    b.torus(0, yGround + 0.005, 0, 0.72, 0.014, "y", 260, 0, 0.85);

    // 2. Faceted Armored Head + Neck + Lime Optical Visor (Group 1 + 2)
    b.cylinder([0, 0.74, 0], [0, 0.88, 0], 0.075, 0.065, 220, 1, { rings: 4, ribs: 6 }); // neck
    b.ellipsoid(0, 1.00, 0.01, 0.115, 0.132, 0.128, 0, 0, 0, 620, 1, 0.98, { latRings: 6, lonRibs: 8 }); // faceted mech cranium
    b.box(0, 1.02, 0.02, 0.19, 0.18, 0.19, 0, 220, 1, 0.75); // chamfered cheek armor
    b.box(0, 1.13, -0.01, 0.11, 0.04, 0.16, 0, 140, 1, 0.75); // crest ridge
    // Ear sensor pods & antenna
    for (const s of [-1, 1]) {
      b.cylinder([s * 0.11, 1.01, 0], [s * 0.14, 1.01, 0], 0.05, 0.04, 110, 1, { rings: 3, ribs: 6 });
    }
    b.line([0.13, 1.04, -0.02], [0.15, 1.24, -0.04], 65, 2, 1.2);
    // Glowing Electric Lime Optical Visor (Group 2)
    b.box(0, 1.01, 0.122, 0.18, 0.048, 0.026, 0, 320, 2, 0.65, 1.28);

    // 3. Armored Thorax, Back Thruster Pack & Chest Core Reactor (Group 1 + 2)
    b.cylinder([0, 0.38, 0.02], [0, 0.75, 0.02], 0.18, 0.25, 920, 1, { rings: 7, ribs: 10 }); // tapered torso chassis
    b.box(0, 0.58, 0.02, 0.44, 0.34, 0.28, 0, 720, 1, 0.66); // angular outer chest armor
    b.box(0, 0.60, 0.16, 0.36, 0.24, 0.07, 0, 440, 1, 0.68); // angled breastplate
    b.box(0, 0.58, -0.19, 0.32, 0.32, 0.13, 0, 480, 1, 0.65); // backpack unit
    // Chest Core Reactor (Group 2 Electric Lime!)
    b.torus(0, 0.59, 0.20, 0.075, 0.016, "z", 260, 2, 1.3);
    b.ellipsoid(0, 0.59, 0.205, 0.045, 0.045, 0.025, 0, 0, 0, 140, 2, 1.3);

    // 4. Segmented Waist, Hydraulic Pistons & Armored Pelvis
    b.cylinder([0, 0.18, 0], [0, 0.38, 0], 0.145, 0.165, 560, 1, { rings: 6, ribs: 8 });
    for (const s of [-1, 1]) {
      b.line([s * 0.16, 0.38, 0.08], [s * 0.13, 0.16, 0.08], 75, 1, 1.05);
      b.line([s * 0.16, 0.38, -0.08], [s * 0.13, 0.16, -0.08], 75, 1, 1.05);
    }
    b.box(0, 0.10, 0, 0.40, 0.15, 0.24, 0, 620, 1, 0.68);

    // 5. Sculpted Shoulder Pauldrons & Articulated Arms (left & right heroic stance)
    for (const s of [-1, 1]) {
      b.ellipsoid(s * 0.33, 0.68, 0, 0.088, 0.088, 0.088, 0, 0, 0, 220, 1, 0.96);
      b.ellipsoid(s * 0.38, 0.74, 0, 0.125, 0.088, 0.135, 0, 0, s * -0.28, 440, 1, 1.0, { latRings: 5, lonRibs: 6, yClampMin: -0.2 });
      // Upper arm
      const elbow = [s * 0.44, 0.38, 0.04];
      b.cylinder([s * 0.36, 0.64, 0], elbow, 0.078, 0.068, 420, 1, { rings: 6, ribs: 6 });
      // Elbow joint
      b.ellipsoid(elbow[0], elbow[1], elbow[2], 0.068, 0.068, 0.068, 0, 0, 0, 150, 1, 0.98);
      // Forearm gauntlet (angled slightly forward & inward in ready stance)
      const wrist = [s * 0.40, 0.12, 0.17];
      b.cylinder(elbow, wrist, 0.072, 0.060, 440, 1, { rings: 6, ribs: 6 });
      b.box((elbow[0] + wrist[0]) * 0.5 + s * 0.03, (elbow[1] + wrist[1]) * 0.5, (elbow[2] + wrist[2]) * 0.5, 0.09, 0.22, 0.11, 0, 260, 1, 0.7);
      // Wrist lime sensor ring (Group 2)
      b.torus(wrist[0], wrist[1], wrist[2], 0.065, 0.01, "y", 95, 2, 1.22);
      // Articulated mech hand/fist
      b.box(wrist[0], wrist[1] - 0.07, wrist[2] + 0.03, 0.085, 0.11, 0.095, 0, 220, 1, 0.72);
    }

    // 6. Thighs, Hex Knee Guards, Sculpted Greaves & Heavy Articulated Boots
    for (const s of [-1, 1]) {
      const hip = [s * 0.19, 0.04, 0.01];
      const knee = [s * 0.22, -0.34, 0.05];
      const ankle = [s * 0.24, -0.74, -0.01];
      // Thigh armor
      b.cylinder(hip, knee, 0.115, 0.095, 620, 1, { rings: 7, ribs: 8 });
      b.box((hip[0] + knee[0]) * 0.5, (hip[1] + knee[1]) * 0.5, 0.03, 0.17, 0.30, 0.19, 0, 420, 1, 0.65);
      // Knee guard + lime sensor dot
      b.box(knee[0], knee[1], knee[2] + 0.08, 0.13, 0.13, 0.08, 0, 240, 1, 0.72);
      b.ellipsoid(knee[0], knee[1], knee[2] + 0.125, 0.025, 0.025, 0.015, 0, 0, 0, 65, 2, 1.25);
      // Lower shin / greave + rear calf piston
      b.cylinder(knee, ankle, 0.105, 0.082, 640, 1, { rings: 8, ribs: 8 });
      b.line([knee[0], knee[1] - 0.04, -0.09], [ankle[0], ankle[1] + 0.04, -0.09], 80, 1, 1.05);
      // Heavy articulated mech boot planted at yGround
      b.box(ankle[0], yGround + 0.065, ankle[2] + 0.06, 0.17, 0.13, 0.30, s * 0.08, 540, 1, 0.68);
      b.box(ankle[0], yGround + 0.025, ankle[2] + 0.07, 0.19, 0.05, 0.33, s * 0.08, 220, 1, 0.8);
    }

    return b.finalize();
  }

  function buildHumanModel() {
    const b = new ModelBuilder(524287, POINT_COUNT);
    const yGround = -0.88;

    // 1. Subtle Terrain Survey Base Ring (Group 0)
    b.terrain(0, 0, 1.58, yGround, (x, z) => 0.01 * Math.sin(x * 1.8) * Math.cos(z * 1.8), 1400, 0, 0.52);
    b.torus(0, yGround + 0.004, 0, 0.62, 0.010, "y", 220, 0, 0.82);

    // 2. Sculpted Cranium, Face Profile, Jawline & Neck (Group 1)
    // Slight natural turn/tilt
    b.ellipsoid(0, 1.02, -0.01, 0.102, 0.122, 0.118, 0.05, 0, 0, 740, 1, 0.96, { latRings: 7, lonRibs: 8 }); // cranium
    b.ellipsoid(0, 0.94, 0.032, 0.074, 0.075, 0.082, 0.12, 0, 0, 420, 1, 0.96, { latRings: 5, lonRibs: 6, yClampMax: 0.4 }); // jaw/chin
    // Nose bridge & brow contour line for clear human profile
    b.polyline([[0, 1.04, 0.108], [0, 0.99, 0.128], [0, 0.95, 0.112], [0, 0.89, 0.105]], false, 95, 1, 1.12);
    b.cylinder([0, 0.77, -0.01], [0, 0.89, 0.005], 0.062, 0.054, 290, 1, { rings: 5, ribs: 6 }); // neck

    // 3. Clavicle, Shoulders, Ribcage / Torso & Pelvis (Group 1 + 2 biometric spine/sternum)
    // Sculpted anatomical torso parametric surface (y from 0.16 waist/hip to 0.77 shoulders)
    b.parametric(18, 16, (u, v) => {
      const y = lerp(0.14, 0.77, u);
      const ang = v * Math.PI * 2;
      // Width curve: pelvis -> narrower waist -> broad ribcage/shoulders
      let rx = 0.155;
      if (u < 0.32) rx = lerp(0.168, 0.142, u / 0.32);
      else if (u < 0.82) rx = lerp(0.142, 0.215, (u - 0.32) / 0.50);
      else rx = lerp(0.215, 0.145, (u - 0.82) / 0.18);
      // Depth curve: pectoral chest & shoulder blades
      let rz = 0.105;
      if (u > 0.45 && u < 0.85) rz = lerp(0.105, 0.132, Math.sin(((u - 0.45) / 0.40) * Math.PI));
      const zShift = u > 0.5 ? 0.015 * Math.sin(((u - 0.5) / 0.5) * Math.PI) : 0;
      return [Math.cos(ang) * rx, y, Math.sin(ang) * rz + zShift];
    }, 3150, 1, 0.96);

    // Clavicle line & pelvis contour
    b.polyline([[-0.22, 0.73, 0.02], [0, 0.75, 0.06], [0.22, 0.73, 0.02]], false, 140, 1, 1.08);
    b.ellipsoid(0, 0.15, 0, 0.172, 0.105, 0.118, 0, 0, 0, 620, 1, 0.88, { latRings: 4, lonRibs: 6 });

    // Subtle Lime Biometric Heart/Sternum & Spine Markers flush on anatomy (Group 2)
    b.ellipsoid(0.035, 0.57, 0.128, 0.036, 0.036, 0.016, 0, 0, 0, 140, 2, 1.28);
    b.polyline([[0, 0.73, -0.105], [0, 0.52, -0.115], [0, 0.30, -0.098]], false, 150, 2, 1.22);

    // 4. Natural Striding / Contrapposto Arms, Elbows, Forearms & Connected Sculpted Hands
    const armConfigs = [
      { s: -1, sh: [-0.23, 0.71, 0.01], el: [-0.30, 0.39, -0.05], wr: [-0.32, 0.12, 0.04], ha: [-0.31, 0.03, 0.06] },
      { s:  1, sh: [ 0.23, 0.71, 0.01], el: [ 0.29, 0.39,  0.07], wr: [ 0.31, 0.13, 0.19], ha: [ 0.30, 0.04, 0.22] },
    ];
    for (const a of armConfigs) {
      b.ellipsoid(a.sh[0], a.sh[1], a.sh[2], 0.068, 0.065, 0.065, 0, 0, 0, 220, 1, 0.95);
      b.cylinder(a.sh, a.el, 0.058, 0.046, 540, 1, { rings: 7, ribs: 6 });
      b.ellipsoid(a.el[0], a.el[1], a.el[2], 0.042, 0.042, 0.042, 0, 0, 0, 60, 2, 1.22);
      b.cylinder(a.el, a.wr, 0.047, 0.034, 520, 1, { rings: 7, ribs: 6 });
      b.ellipsoid(a.ha[0], a.ha[1], a.ha[2], 0.025, 0.075, 0.042, -0.15, 0, 0.08 * a.s, 230, 1, 0.94, { latRings: 5, lonRibs: 6 });
    }

    // 5. Proportioned Striding Legs (left forward, right back), Knees, Calves & Sculpted Feet
    const legConfigs = [
      { hip: [-0.105, 0.08, 0.02], knee: [-0.115, -0.36, 0.13], calfMid: [-0.115, -0.54, 0.10], ankle: [-0.115, -0.78, 0.11] },
      { hip: [ 0.105, 0.08, -0.02], knee: [ 0.115, -0.36, -0.06], calfMid: [ 0.115, -0.54, -0.13], ankle: [ 0.115, -0.78, -0.15] },
    ];
    for (const l of legConfigs) {
      b.cylinder(l.hip, l.knee, 0.095, 0.064, 920, 1, { rings: 9, ribs: 8 });
      b.ellipsoid(l.knee[0], l.knee[1], l.knee[2], 0.058, 0.056, 0.058, 0, 0, 0, 140, 1, 0.96);
      b.ellipsoid(l.knee[0], l.knee[1], l.knee[2] + 0.055, 0.020, 0.020, 0.015, 0, 0, 0, 55, 2, 1.25);
      b.cylinder(l.knee, l.calfMid, 0.062, 0.064, 480, 1, { rings: 5, ribs: 6 });
      b.cylinder(l.calfMid, l.ankle, 0.062, 0.040, 480, 1, { rings: 6, ribs: 6 });
      // Sculpted anatomical foot planted cleanly at yGround
      b.ellipsoid(l.ankle[0], yGround + 0.042, l.ankle[2] + 0.06, 0.046, 0.042, 0.125, 0.08, 0, 0, 380, 1, 0.94, { latRings: 5, lonRibs: 6, yClampMin: -0.65 });
      b.ellipsoid(l.ankle[0], yGround + 0.030, l.ankle[2] + 0.14, 0.042, 0.028, 0.055, 0, 0, 0, 110, 1, 0.92);
    }

    return b.finalize();
  }

  function buildRocketModel() {
    const b = new ModelBuilder(615431, POINT_COUNT);
    const yGround = -0.94;
    const wave = (x, z) =>
      0.016 * Math.sin(x * 1.6) * Math.cos(z * 1.6) +
      0.009 * Math.cos((x - z) * 2.3);

    // 1. Contoured LiDAR Launch Complex Terrain (Group 0)
    b.terrain(0.05, 0.0, 2.24, yGround, wave, 1950, 0, 0.58);

    // 2. Stepped Concrete Launchpad Deck & Flame Trench Ring (Group 1)
    const rx = -0.24, rz = 0.08;
    b.tieredBox(0.08, yGround + 0.11, -0.02, 1.56, 0.22, 1.06, -0.10, 2, 6, 1280, 1);
    // Launch mount ring pedestal + 4 hold-down clamp arms
    b.cylinder([rx, yGround + 0.22, rz], [rx, yGround + 0.35, rz], 0.31, 0.27, 340, 1, { rings: 4, ribs: 8 });
    for (let k = 0; k < 4; k++) {
      const a = (k / 4) * Math.PI * 2 + 0.38;
      const ca = Math.cos(a), sa = Math.sin(a);
      b.line([rx + ca * 0.30, yGround + 0.33, rz + sa * 0.30], [rx + ca * 0.17, yGround + 0.45, rz + sa * 0.17], 55, 1, 1.12);
      b.line([rx + ca * 0.28, yGround + 0.24, rz + sa * 0.28], [rx + ca * 0.30, yGround + 0.35, rz + sa * 0.30], 45, 1, 1.08);
    }

    // 3. 3 Engine Bells + Electric-Lime Thruster Plume Cone (Group 1 + Group 2)
    const yS1Bot = -0.42;
    const yBellBot = -0.53;
    for (let k = 0; k < 3; k++) {
      const a = (k / 3) * Math.PI * 2 + 0.35;
      const nx = rx + Math.cos(a) * 0.078;
      const nz = rz + Math.sin(a) * 0.078;
      b.cylinder([nx, yS1Bot + 0.02, nz], [nx, yBellBot, nz], 0.032, 0.058, 175, 1, { rings: 5, ribs: 6 });
      b.torus(nx, yBellBot, nz, 0.058, 0.008, "y", 55, 2, 1.24);
    }
    // Expanding supersonic Electric-Lime exhaust plume cone + hot Mach shock core
    b.cylinder([rx, yBellBot - 0.01, rz], [rx, yGround + 0.06, rz], 0.125, 0.225, 520, 2, { rings: 8, ribs: 10, weight: 1.26 });
    b.cylinder([rx, yBellBot - 0.02, rz], [rx, yGround + 0.12, rz], 0.078, 0.018, 280, 2, { rings: 6, ribs: 6, weight: 1.32 });

    // 4. 3-Stage Vertical Rocket Fuselage + 4 Lattice Grid Fins + Tapered Nose Fairing
    // Stage 1: Heavy Booster Core (y = -0.42 .. +0.36)
    const yS1Top = 0.36;
    b.cylinder([rx, yS1Bot, rz], [rx, yS1Top, rz], 0.155, 0.155, 1920, 1, { rings: 12, ribs: 12, cap0: true });
    // Vertical LOX/avionics raceways & 4 folded booster aero-ribs
    for (let k = 0; k < 2; k++) {
      const a = k * Math.PI + 0.4;
      b.line(
        [rx + Math.cos(a) * 0.168, yS1Bot + 0.04, rz + Math.sin(a) * 0.168],
        [rx + Math.cos(a) * 0.168, 0.84, rz + Math.sin(a) * 0.168],
        110, 1, 1.12
      );
    }
    for (let k = 0; k < 4; k++) {
      const a = (k / 4) * Math.PI * 2 + 0.785;
      const ca = Math.cos(a), sa = Math.sin(a);
      b.polyline([
        [rx + ca * 0.155, yS1Bot + 0.02, rz + sa * 0.155],
        [rx + ca * 0.235, yS1Bot + 0.01, rz + sa * 0.235],
        [rx + ca * 0.220, yS1Bot + 0.22, rz + sa * 0.220],
        [rx + ca * 0.155, yS1Bot + 0.32, rz + sa * 0.155],
      ], false, 95, 1, 1.08);
    }

    // 4 Deployed Waffle Lattice Grid Fins near top of Stage 1
    const yFin = 0.29;
    for (let k = 0; k < 4; k++) {
      const a = (k / 4) * Math.PI * 2 + 0.38;
      const ca = Math.cos(a), sa = Math.sin(a);
      const tx = -sa, tz = ca; // tangent across fin width
      const hw = 0.056;
      const rIn = 0.156, rOut = 0.345;
      const p00 = [rx + ca * rIn - tx * hw, yFin, rz + sa * rIn - tz * hw];
      const p01 = [rx + ca * rIn + tx * hw, yFin, rz + sa * rIn + tz * hw];
      const p11 = [rx + ca * rOut + tx * hw, yFin + 0.015, rz + sa * rOut + tz * hw];
      const p10 = [rx + ca * rOut - tx * hw, yFin + 0.015, rz + sa * rOut - tz * hw];
      b.polyline([p00, p01, p11, p10], true, 105, 1, 1.14);
      // Waffle crosshatch bars inside grid fin
      for (const f of [0.28, 0.52, 0.76]) {
        const yF = lerp(yFin, yFin + 0.015, f);
        const rF = lerp(rIn, rOut, f);
        b.line([rx + ca * rF - tx * hw, yF, rz + sa * rF - tz * hw], [rx + ca * rF + tx * hw, yF, rz + sa * rF + tz * hw], 24, 1, 1.06);
      }
      for (const s of [-0.5, 0.0, 0.5]) {
        b.line(
          [rx + ca * rIn + tx * hw * s, yFin, rz + sa * rIn + tz * hw * s],
          [rx + ca * rOut + tx * hw * s, yFin + 0.015, rz + sa * rOut + tz * hw * s],
          24, 1, 1.06
        );
      }
      // Subtle lime tip highlight on grid fin outer rim
      b.line(p10, p11, 32, 2, 1.24);
    }

    // Interstage Separator Ring (Group 2 Electric Lime)
    const yS2Bot = 0.42;
    b.cylinder([rx, yS1Top, rz], [rx, yS2Bot, rz], 0.158, 0.158, 280, 2, { rings: 3, ribs: 12, weight: 1.25 });

    // Stage 2: Orbital Tank Section (y = 0.42 .. 0.86)
    const yS2Top = 0.86;
    b.cylinder([rx, yS2Bot, rz], [rx, yS2Top, rz], 0.148, 0.142, 1220, 1, { rings: 8, ribs: 10 });
    b.torus(rx, yS2Top, rz, 0.145, 0.011, "y", 145, 2, 1.25);

    // Stage 3: Payload Adapter & Tapered Ogive Nose Fairing (y = 0.86 .. 1.48)
    const yFair0 = 1.04;
    b.cylinder([rx, yS2Top, rz], [rx, yFair0, rz], 0.142, 0.132, 540, 1, { rings: 5, ribs: 10 });
    b.parametric(14, 12, (u, v) => {
      const y = lerp(yFair0, 1.40, u);
      const rad = 0.132 * Math.pow(Math.max(0, 1 - u), 0.64);
      const a = v * Math.PI * 2;
      return [rx + Math.cos(a) * rad, y, rz + Math.sin(a) * rad];
    }, 1050, 1, 1.02);
    // Launch Escape Spire & Lime Nose Beacon
    b.cylinder([rx, 1.38, rz], [rx, 1.49, rz], 0.018, 0.005, 110, 1, { rings: 4, ribs: 4 });
    b.ellipsoid(rx, 1.50, rz, 0.022, 0.022, 0.022, 0, 0, 0, 65, 2, 1.30);

    // 5. Detailed Lattice Launch Umbilical Tower beside Rocket
    const tx = 0.44, tz = -0.14;
    const tBase = yGround + 0.22;
    const tTop = 1.24;
    b.box(tx, tBase + 0.06, tz, 0.34, 0.12, 0.34, -0.10, 240, 1, 0.78);
    b.latticeTruss([tx, tBase + 0.12, tz], [tx, tTop, tz], 0.115, 0.115, 14, 1950, 1, 1.12);
    // Internal vertical core elevator + 3 steel service platforms
    b.box(tx, (tBase + 0.12 + tTop) * 0.5, tz, 0.075, tTop - tBase - 0.12, 0.075, -0.10, 340, 1, 0.72);
    for (const py of [0.02, 0.48, 0.94]) {
      b.box(tx - 0.04, py, tz + 0.02, 0.30, 0.032, 0.30, -0.10, 180, 1, 0.80);
    }

    // 2 Articulated Umbilical Swing Arms connecting tower -> rocket
    const dirX = rx - tx, dirZ = rz - tz;
    const dLen = Math.hypot(dirX, dirZ) || 1;
    const ux = dirX / dLen, uz = dirZ / dLen;
    for (const armY of [0.39, 0.93]) {
      const a0 = [tx + ux * 0.12, armY, tz + uz * 0.12];
      const a1 = [rx - ux * 0.16, armY, rz - uz * 0.16];
      b.latticeTruss(a0, a1, 0.032, 0.032, 5, 290, 1, 1.08);
      b.box(a1[0], a1[1], a1[2], 0.065, 0.075, 0.095, -0.30, 95, 2, 0.85, 1.24);
    }

    // Tower Roof Hammerhead Crane Arm & Lightning Arrestor Spire
    const craneTip = [tx + ux * 0.46, tTop + 0.04, tz + uz * 0.46];
    b.latticeTruss([tx - ux * 0.18, tTop + 0.03, tz - uz * 0.18], craneTip, 0.040, 0.040, 6, 320, 1, 1.08);
    b.line([tx, tTop + 0.18, tz], craneTip, 75, 1, 1.08);
    b.line(craneTip, [craneTip[0], tTop - 0.18, craneTip[2]], 55, 1, 1.05);
    b.cylinder([tx, tTop, tz], [tx, tTop + 0.28, tz], 0.025, 0.006, 110, 1, { rings: 4, ribs: 4 });
    b.ellipsoid(tx, tTop + 0.29, tz, 0.020, 0.020, 0.020, 0, 0, 0, 55, 2, 1.28);

    return b.finalize();
  }

  function buildCityModel() {
    const b = new ModelBuilder(731849, POINT_COUNT);
    const yGround = -0.86;
    const wave = (x, z) =>
      0.014 * Math.sin(x * 1.4 + 0.5) * Math.cos(z * 1.6) +
      0.008 * Math.cos((x + z) * 2.2);

    // 1. River Channel & Urban Survey Ground Plane (Group 0)
    b.terrain(0, 0, 2.22, yGround, wave, 1800, 0, 0.56);
    for (const s of [-1, 1]) {
      b.line([-1.65, yGround + 0.01, s * 0.36], [1.65, yGround + 0.01, s * 0.36], 110, 0, 0.72);
    }

    // 2. Dual-Pylon Suspension Bridge (Span along X in [-1.42 .. +1.42])
    const deckSpan = 1.42;
    const deckY = (x) => -0.22 + 0.065 * (1 - Math.pow(x / deckSpan, 2));
    const pylonX = 0.66;
    const yTowerTop = 0.76;

    // Bridge Roadway Deck Surface & Side Truss Girders
    b.parametric(26, 8, (u, v) => {
      const x = lerp(-deckSpan, deckSpan, u);
      const z = (v - 0.5) * 0.42;
      return [x, deckY(x), z];
    }, 1680, 1, 0.98);

    // Lower girder chords, deck side rails & underside cross-bracing
    for (const s of [-1, 1]) {
      const zSide = s * 0.21;
      const topRail = [];
      const botChord = [];
      for (let i = 0; i <= 20; i++) {
        const x = lerp(-deckSpan, deckSpan, i / 20);
        const y = deckY(x);
        topRail.push([x, y + 0.045, zSide]);
        botChord.push([x, y - 0.065, zSide]);
        if (i < 20) {
          const xNext = lerp(-deckSpan, deckSpan, (i + 1) / 20);
          const yNext = deckY(xNext);
          b.line([x, y - 0.065, zSide], [xNext, yNext + 0.005, zSide], 16, 1, 1.02);
        }
      }
      b.polyline(topRail, false, 240, 1, 1.12);
      b.polyline(botChord, false, 220, 1, 1.08);
    }
    // Electric-Lime centerline & deck edge telemetry lines (Group 2)
    const centerLine = [];
    for (let i = 0; i <= 22; i++) {
      const x = lerp(-deckSpan, deckSpan, i / 22);
      centerLine.push([x, deckY(x) + 0.008, 0]);
    }
    b.polyline(centerLine, false, 320, 2, 1.26);

    // Approach abutment piers at ends
    for (const sx of [-1, 1]) {
      b.box(sx * 1.32, (yGround + deckY(sx * 1.32)) * 0.5, 0, 0.18, deckY(sx * 1.32) - yGround, 0.44, 0, 220, 1, 0.78);
    }

    // 3. Dual Tapered Portal Bridge Pylons (x = -0.66 and +0.66)
    for (const sx of [-1, 1]) {
      const px = sx * pylonX;
      // Submerged concrete pier base caisson
      b.box(px, yGround + 0.06, 0, 0.24, 0.14, 0.62, 0, 240, 1, 0.76);
      // Twin tapered tower legs (z = +-0.23 at base -> +-0.19 at top)
      for (const sz of [-1, 1]) {
        const pBot = [px, yGround + 0.12, sz * 0.23];
        const pTop = [px, yTowerTop, sz * 0.19];
        b.latticeTruss(pBot, pTop, 0.048, 0.045, 9, 440, 1, 1.12);
      }
      // 3 horizontal portal cross-beams + upper X-brace
      b.box(px, -0.36, 0, 0.11, 0.075, 0.44, 0, 130, 1, 0.82);
      b.box(px, 0.24, 0, 0.10, 0.075, 0.40, 0, 130, 1, 0.82);
      b.box(px, yTowerTop - 0.04, 0, 0.11, 0.085, 0.40, 0, 150, 1, 0.84);
      b.line([px, 0.28, -0.19], [px, yTowerTop - 0.08, 0.19], 55, 1, 1.06);
      b.line([px, 0.28, 0.19], [px, yTowerTop - 0.08, -0.19], 55, 1, 1.06);
      // Pylon tip lime aviation beacons
      for (const sz of [-1, 1]) {
        b.ellipsoid(px, yTowerTop + 0.04, sz * 0.19, 0.022, 0.022, 0.022, 0, 0, 0, 48, 2, 1.30);
      }
    }

    // 4. Crisp Parabolic Main Suspension Cables + Vertical Suspenders
    const mainSpanPts = 22;
    const backSpanPts = 10;
    const yCableMain = (x) => lerp(deckY(0) + 0.08, yTowerTop - 0.02, Math.pow(Math.abs(x) / pylonX, 2));
    for (const sz of [-1, 1]) {
      const zCab = sz * 0.195;
      // Main parabolic catenary between pylons
      const mainPts = [];
      for (let i = 0; i <= mainSpanPts; i++) {
        const x = lerp(-pylonX, pylonX, i / mainSpanPts);
        mainPts.push([x, yCableMain(x), zCab]);
      }
      b.polyline(mainPts, false, 420, 1, 1.18);

      // Vertical suspender cables across main span
      for (let i = 1; i < 12; i++) {
        const x = lerp(-pylonX, pylonX, i / 12);
        b.line([x, yCableMain(x), zCab], [x, deckY(x) + 0.04, zCab], 38, 1, 1.06);
      }

      // Left & right back-stay cables + suspenders down to deck ends
      for (const sx of [-1, 1]) {
        const backPts = [];
        for (let i = 0; i <= backSpanPts; i++) {
          const t = i / backSpanPts;
          const x = lerp(sx * pylonX, sx * deckSpan, t);
          const y = lerp(yTowerTop - 0.02, deckY(sx * deckSpan) + 0.02, Math.pow(t, 0.80));
          backPts.push([x, y, zCab]);
        }
        b.polyline(backPts, false, 230, 1, 1.16);
        for (let i = 1; i < 5; i++) {
          const t = i / 5;
          const x = lerp(sx * pylonX, sx * deckSpan, t);
          const yTop = lerp(yTowerTop - 0.02, deckY(sx * deckSpan) + 0.02, Math.pow(t, 0.80));
          b.line([x, yTop, zCab], [x, deckY(x) + 0.04, zCab], 32, 1, 1.04);
        }
      }
    }

    // 5. Twin Stepped Skyscrapers Flanking Bridge + Urban Skyline Context + Lime Beacons
    // Left Hero Stepped Skyscraper (x = -1.04, z = -0.58)
    const lx = -1.04, lz = -0.58;
    b.tieredBox(lx, yGround + 0.12, lz, 0.56, 0.24, 0.48, 0.12, 2, 4, 720, 1);
    b.tieredBox(lx, yGround + 0.24 + 0.50, lz, 0.42, 1.00, 0.40, 0.12, 9, 4, 1850, 1);
    b.tieredBox(lx, yGround + 1.24 + 0.21, lz, 0.29, 0.42, 0.29, 0.12, 4, 3, 760, 1);
    b.box(lx, yGround + 1.66 + 0.08, lz, 0.17, 0.16, 0.17, 0.12, 210, 1, 0.78);
    // Lime facade collar + rooftop antenna beacon
    b.box(lx, yGround + 1.24, lz, 0.44, 0.028, 0.42, 0.12, 160, 2, 0.90, 1.26);
    b.cylinder([lx, yGround + 1.82, lz], [lx, yGround + 2.10, lz], 0.022, 0.005, 110, 1, { rings: 4, ribs: 4 });
    b.ellipsoid(lx, yGround + 2.11, lz, 0.026, 0.026, 0.026, 0, 0, 0, 75, 2, 1.34);

    // Right Hero Stepped Skyscraper (x = +1.04, z = +0.54)
    const rrx = 1.04, rrz = 0.54;
    b.tieredBox(rrx, yGround + 0.11, rrz, 0.50, 0.22, 0.46, -0.14, 2, 4, 620, 1);
    b.tieredBox(rrx, yGround + 0.22 + 0.42, rrz, 0.38, 0.84, 0.38, -0.14, 7, 4, 1520, 1);
    b.tieredBox(rrx, yGround + 1.06 + 0.18, rrz, 0.26, 0.36, 0.26, -0.14, 3, 3, 620, 1);
    b.box(rrx, yGround + 1.42 + 0.06, rrz, 0.15, 0.12, 0.15, -0.14, 170, 1, 0.78);
    b.box(rrx, yGround + 1.06, rrz, 0.40, 0.026, 0.40, -0.14, 145, 2, 0.90, 1.26);
    b.cylinder([rrx, yGround + 1.54, rrz], [rrx, yGround + 1.78, rrz], 0.020, 0.005, 95, 1, { rings: 4, ribs: 4 });
    b.ellipsoid(rrx, yGround + 1.79, rrz, 0.026, 0.026, 0.026, 0, 0, 0, 75, 2, 1.34);

    // Supporting Skyline Mid-Rise Towers for 3D Depth Balance
    b.tieredBox(1.16, yGround + 0.32, -0.48, 0.34, 0.64, 0.32, 0.08, 5, 3, 720, 1);
    b.tieredBox(-1.14, yGround + 0.28, 0.46, 0.32, 0.56, 0.30, -0.10, 4, 3, 620, 1);

    return b.finalize();
  }

  function generateAllModels() {
    return {
      building: buildBuildingModel(),
      car: buildCarModel(),
      motorcycle: buildMotorcycleModel(),
      robot: buildRobotModel(),
      human: buildHumanModel(),
      rocket: buildRocketModel(),
      city: buildCityModel(),
    };
  }

  /* -------------------------------------------------------------------------- */
  /*  GLSL Shaders (WebGL1 / WebGL2 compatible)                                 */
  /* -------------------------------------------------------------------------- */
  const CLOUD_VERT = `
    precision highp float;

    attribute vec3 aPosFrom;
    attribute float aGroupFrom;
    attribute float aWeightFrom;
    attribute vec3 aPosTo;
    attribute float aGroupTo;
    attribute float aWeightTo;
    attribute vec3 aSeed;

    uniform mat4 uModel;
    uniform mat4 uView;
    uniform mat4 uProj;
    uniform float uTime;
    uniform float uMorph;
    uniform float uDpr;
    uniform float uPointSize;
    uniform float uPointScale;
    uniform float uCamDist;
    uniform vec3 uRayOrigin;
    uniform vec3 uRayDir;
    uniform float uCursorActive;

    varying float vGroupFrom;
    varying float vGroupTo;
    varying float vMorphT;
    varying float vBurst;
    varying float vVoxelHit;
    varying float vViewZ;
    varying vec3 vModelPos;
    varying float vSeed;

    void main() {
      float t = clamp(uMorph, 0.0, 1.0);
      float stagger = aSeed.x * 0.18;
      float localT = clamp((t - stagger) / (1.0 - 0.18), 0.0, 1.0);
      float easeT = localT * localT * (3.0 - 2.0 * localT);

      vec3 pos = mix(aPosFrom, aPosTo, easeT);
      float weight = mix(aWeightFrom, aWeightTo, easeT);

      // 3D Curl-Vortex digital dust dispersion + magnetic re-assembly
      float burst = sin(localT * 3.14159265);
      burst = pow(max(0.0, burst), 1.12);

      if (burst > 0.001) {
        float rXZ = length(pos.xz);
        float swirl = burst * (1.85 + 1.35 * aSeed.y) / (0.45 + rXZ);
        float cs = cos(swirl);
        float sn = sin(swirl);
        pos.xz = vec2(pos.x * cs - pos.z * sn, pos.x * sn + pos.z * cs);

        vec3 curl = vec3(
          sin(pos.y * 3.5 + uTime * 2.4 + aSeed.y * 6.2831),
          cos(pos.x * 3.2 - uTime * 2.0 + aSeed.z * 6.2831) + 0.35 * (aSeed.y - 0.5),
          sin(pos.z * 3.6 + uTime * 2.2 + aSeed.x * 6.2831)
        );
        vec3 radial = normalize(pos + vec3(0.001, 0.08, 0.001)) * (0.34 + 0.52 * aSeed.z);
        pos += (curl * 0.42 + radial * 0.58) * burst * 0.64;
      }

      // Effect A: 3D Magnetic Voxel Crystallization around cursor ray in model space
      float voxelHit = 0.0;
      if (uCursorActive > 0.005) {
        vec3 rel = pos - uRayOrigin;
        float along = dot(rel, uRayDir);
        vec3 closest = uRayOrigin + uRayDir * along;
        float dRay = length(pos - closest);
        float voxelRadius = 0.54;
        voxelHit = smoothstep(voxelRadius, 0.05, dRay) * uCursorActive;
        if (voxelHit > 0.002) {
          float grid = 0.075;
          vec3 snapped = floor(pos / grid + 0.5) * grid;
          // Lift crystallized voxel cluster subtly forward toward camera
          vec3 lifted = snapped - uRayDir * 0.125;
          pos = mix(pos, lifted, voxelHit * 0.90);
        }
      }

      vec4 worldPos = uModel * vec4(pos, 1.0);
      vec4 viewPos = uView * worldPos;
      gl_Position = uProj * viewPos;

      float distAtten = clamp(uCamDist / max(1.6, -viewPos.z), 0.78, 1.42);
      float sizeBoost = 1.0 + 0.36 * voxelHit + 0.28 * burst;
      gl_PointSize = clamp(mix(1.42, 2.65, weight) * uPointSize * uPointScale * distAtten * sizeBoost, 1.25 * uDpr, 9.0 * uDpr);

      vGroupFrom = aGroupFrom;
      vGroupTo = aGroupTo;
      vMorphT = easeT;
      vBurst = burst;
      vVoxelHit = voxelHit;
      vViewZ = viewPos.z;
      vModelPos = pos;
      vSeed = aSeed.x;
    }
  `;

  const CLOUD_FRAG = `
    precision highp float;

    uniform vec3 uColLo;
    uniform vec3 uColMid;
    uniform vec3 uColHi;
    uniform vec3 uColSweep;
    uniform vec3 uColLime;
    uniform float uSweepPos;
    uniform float uOpacityScale;
    uniform float uTime;
    uniform float uIsLight;
    uniform float uCamDist;

    varying float vGroupFrom;
    varying float vGroupTo;
    varying float vMorphT;
    varying float vBurst;
    varying float vVoxelHit;
    varying float vViewZ;
    varying vec3 vModelPos;
    varying float vSeed;

    void main() {
      vec2 uv = gl_PointCoord - vec2(0.5);
      float r = length(uv);
      if (r > 0.5) discard;

      // Crisp optical circular disk with boosted core presence
      float disk = 1.0 - smoothstep(0.32, 0.50, r);
      if (disk < 0.05) discard;

      // Height-mapped steel gradient
      float h = clamp((vModelPos.y + 0.90) / 2.35, 0.0, 1.0);
      vec3 baseCol = h < 0.5
        ? mix(uColLo, uColMid, h * 2.0)
        : mix(uColMid, uColHi, (h - 0.5) * 2.0);

      // Semantic group: 0=terrain, 1=structure, 2=highlight/lime
      float g = mix(vGroupFrom, vGroupTo, vMorphT);
      float isTerrain = 1.0 - smoothstep(0.0, 0.65, g);
      float isLime = smoothstep(1.35, 2.0, g);

      // Soft perimeter fade on ground terrain so cloud dissolves smoothly into paper
      float radial = length(vModelPos.xz);
      float groundFade = mix(1.0, 1.0 - smoothstep(1.62, 2.48, radial), isTerrain);
      if (groundFade < 0.02) discard;

      // Depth attenuation relative to adaptive camera distance
      float depthFade = clamp((uCamDist + 2.2 - (-vViewZ)) / 3.4, 0.58, 1.0);

      // Volumetric sweeping scan plane
      float scanCoord = dot(vModelPos.xyz, normalize(vec3(0.80, 0.22, 0.56)));
      float dPlane = abs(scanCoord - uSweepPos);
      float crest = exp(-dPlane * dPlane * 26.0);
      float wake = smoothstep(0.48, 0.0, max(0.0, uSweepPos - scanCoord)) * step(scanCoord, uSweepPos) * 0.42;
      float sweepHit = clamp(crest + wake, 0.0, 1.0);

      // Terrain sits quieter than foreground architecture unless hit by sweep
      vec3 col = mix(baseCol, baseCol * (uIsLight > 0.5 ? 0.90 : 0.84), isTerrain * (1.0 - sweepHit));
      col = mix(col, min(vec3(1.0), col * 1.12), (1.0 - isTerrain) * (1.0 - uIsLight));
      col = mix(col, col * 0.86, (1.0 - isTerrain) * uIsLight);
      col = mix(col, uColSweep, sweepHit * (1.0 - isLime * 0.45) * 0.94);
      col = mix(col, uColLime, isLime * (0.90 + 0.10 * sweepHit));

      // Digital dust swirl energy shimmer during transition
      float dustFlash = vBurst * smoothstep(0.65, 0.98, fract(vSeed * 7.3 + uTime * 0.8));
      col = mix(col, mix(uColSweep, uColLime, 0.55), dustFlash * 0.55);

      // Voxel crystallization flash (Electric Lime / Ice White)
      if (vVoxelHit > 0.01) {
        float pulse = 0.5 + 0.5 * sin(vSeed * 18.0 + uTime * 7.0);
        vec3 voxCol = mix(uColLime, uColSweep, pulse * 0.38);
        col = mix(col, voxCol, clamp(vVoxelHit * 1.15, 0.0, 1.0));
      }

      float alpha = disk * groundFade * depthFade * uOpacityScale;
      alpha *= mix(0.76, 1.0, 1.0 - isTerrain);
      alpha *= (uIsLight > 0.5 ? 1.32 : 1.28);
      alpha = clamp(alpha + (sweepHit * 0.30 + vVoxelHit * 0.28 + isLime * 0.14) * groundFade, 0.0, 1.0);

      // Premultiplied alpha output
      gl_FragColor = vec4(col * alpha, alpha);
    }
  `;

  const CUBE_VERT = `
    precision highp float;

    attribute vec3 aPos;
    attribute vec4 aColor;
    attribute float aPtSize;

    uniform mat4 uView;
    uniform mat4 uProj;
    uniform float uDpr;

    varying vec4 vColor;

    void main() {
      gl_Position = uProj * uView * vec4(aPos, 1.0);
      gl_PointSize = aPtSize * uDpr;
      vColor = aColor;
    }
  `;

  const CUBE_FRAG = `
    precision highp float;

    varying vec4 vColor;
    uniform float uAsPoint;

    void main() {
      float alpha = vColor.a;
      if (uAsPoint > 0.5) {
        float r = length(gl_PointCoord - vec2(0.5));
        if (r > 0.5) discard;
        alpha *= (1.0 - smoothstep(0.24, 0.50, r));
      }
      if (alpha < 0.02) discard;
      gl_FragColor = vec4(vColor.rgb * alpha, alpha);
    }
  `;

  function compileShader(gl, type, src) {
    const sh = gl.createShader(type);
    if (!sh) return null;
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      gl.deleteShader(sh);
      return null;
    }
    return sh;
  }

  function createProgram(gl, vsSrc, fsSrc) {
    const vs = compileShader(gl, gl.VERTEX_SHADER, vsSrc);
    const fs = compileShader(gl, gl.FRAGMENT_SHADER, fsSrc);
    if (!vs || !fs) return null;
    const prog = gl.createProgram();
    if (!prog) return null;
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      gl.deleteProgram(prog);
      return null;
    }
    return prog;
  }

  /* -------------------------------------------------------------------------- */
  /*  Cube Geometry Helpers (Effect B: Wireframe / Corner-Ticked Cubes + Dust)  */
  /* -------------------------------------------------------------------------- */
  const CUBE_VERTS = [
    [-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
    [-1, -1,  1], [1, -1,  1], [1, 1,  1], [-1, 1,  1],
  ];
  const CUBE_EDGES = [
    [0, 1], [1, 2], [2, 3], [3, 0],
    [4, 5], [5, 6], [6, 7], [7, 4],
    [0, 4], [1, 5], [2, 6], [3, 7],
  ];

  /* -------------------------------------------------------------------------- */
  /*  Singleton Engine Controller                                               */
  /* -------------------------------------------------------------------------- */
  const reducedMotionQuery = typeof window !== "undefined" && window.matchMedia
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : { matches: false, addEventListener: null, removeEventListener: null };

  let modelsCache = null;
  let seedsCache = null;

  function ensureSeeds() {
    if (seedsCache) return seedsCache;
    const rng = createRng(991733);
    const arr = new Float32Array(POINT_COUNT * 3);
    for (let i = 0; i < POINT_COUNT * 3; i++) {
      arr[i] = rng();
    }
    seedsCache = arr;
    return arr;
  }

  function ensureModels() {
    if (!modelsCache) {
      modelsCache = generateAllModels();
    }
    return modelsCache;
  }

  const state = {
    initialized: false,
    canvas: null,
    backend: "none",
    gl: null,
    ctx2d: null,
    width: 1,
    height: 1,
    dpr: 1,

    activeModel: "building",
    targetModel: "building",
    selection: "auto",
    autoCycle: true,
    densityMode: "hero", // "hero" | "ambient" | "lock"
    activityMode: "idle",
    theme: "dark",
    reducedMotion: Boolean(reducedMotionQuery.matches),

    morphProgress: 1.0,
    morphing: false,
    cycleTimer: 0.0,
    simTime: 1.6, // start with sweep cleanly visible on first static frame too

    yawAngle: 0.58,
    camDist: 5.25,
    slotW: 800,
    slotH: 600,
    pointerNdcX: 0,
    pointerNdcY: 0,
    smoothNdcX: 0,
    smoothNdcY: 0,
    cursorActive: 0,
    targetCursorActive: 0,
    lastSpawnClientX: null,
    lastSpawnClientY: null,
    pointerPausedByPanel: false,

    cubes: [],
    cubeRng: createRng(774123),

    listeners: new Set(),
    rafId: 0,
    lastFrameMs: 0,

    // GL resources
    cloudProg: null,
    cubeProg: null,
    bufFromPos: null,
    bufFromGrp: null,
    bufFromWgt: null,
    bufToPos: null,
    bufToGrp: null,
    bufToWgt: null,
    bufSeed: null,
    bufCubeLines: null,
    bufCubePts: null,
    cubeLineData: new Float32Array(MAX_CUBES * 48 * 7), // up to 24 segments * 2 verts * 7 floats (x,y,z,r,g,b,a)
    cubePtData: new Float32Array(MAX_CUBES * (8 + DUST_PER_CUBE) * 8), // x,y,z,r,g,b,a,size
    cloudLocs: null,
    cubeLocs: null,

    // Reusable matrices
    mModel: new Float32Array(16),
    mView: new Float32Array(16),
    mProj: new Float32Array(16),
    mVP: new Float32Array(16),
    mMVP: new Float32Array(16),
    mInvVP: new Float32Array(16),
    mInvMVP: new Float32Array(16),

    // Bound DOM handlers
    resizeObserver: null,
    onPointerMoveBound: null,
    onPointerLeaveBound: null,
    onResizeBound: null,
    onVisChangeBound: null,
    onReducedMotionBound: null,
    onContextLostBound: null,
    onContextRestoredBound: null,
  };

  function emitModelChange() {
    const snap = getState();
    for (const cb of state.listeners) {
      try {
        cb(snap);
      } catch {
        // isolate subscriber errors
      }
    }
  }

  function getState() {
    const meta = MODEL_BY_KEY[state.targetModel] || MODEL_META[0];
    return {
      initialized: state.initialized,
      backend: state.backend,
      activeModel: state.activeModel,
      targetModel: state.targetModel,
      selection: state.autoCycle ? "auto" : state.targetModel,
      modelLabel: meta.label,
      modelCode: meta.code,
      pointCount: POINT_COUNT,
      autoCycle: state.autoCycle,
      densityMode: state.densityMode,
      theme: state.theme,
      morphProgress: state.morphing ? Number(state.morphProgress.toFixed(3)) : 1,
      activeCubes: state.cubes.length,
      reducedMotion: state.reducedMotion,
      models: MODEL_META.map((m) => ({ ...m })),
    };
  }

  function uploadModelToSlot(slot, modelKey) {
    if (!state.gl) return;
    const gl = state.gl;
    const m = ensureModels()[modelKey] || ensureModels().building;
    if (slot === "from") {
      gl.bindBuffer(gl.ARRAY_BUFFER, state.bufFromPos);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, m.positions);
      gl.bindBuffer(gl.ARRAY_BUFFER, state.bufFromGrp);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, m.groups);
      gl.bindBuffer(gl.ARRAY_BUFFER, state.bufFromWgt);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, m.weights);
    } else {
      gl.bindBuffer(gl.ARRAY_BUFFER, state.bufToPos);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, m.positions);
      gl.bindBuffer(gl.ARRAY_BUFFER, state.bufToGrp);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, m.groups);
      gl.bindBuffer(gl.ARRAY_BUFFER, state.bufToWgt);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, m.weights);
    }
  }

  function initWebGL(canvas) {
    const opts = {
      alpha: true,
      antialias: true,
      depth: true,
      powerPreference: "high-performance",
      preserveDrawingBuffer: true,
    };
    let gl = canvas.getContext("webgl2", opts);
    let backend = "webgl2";
    if (!gl) {
      gl = canvas.getContext("webgl", opts) || canvas.getContext("experimental-webgl", opts);
      backend = "webgl";
    }
    if (!gl) return false;

    const cloudProg = createProgram(gl, CLOUD_VERT, CLOUD_FRAG);
    const cubeProg = createProgram(gl, CUBE_VERT, CUBE_FRAG);
    if (!cloudProg || !cubeProg) {
      if (cloudProg) gl.deleteProgram(cloudProg);
      if (cubeProg) gl.deleteProgram(cubeProg);
      return false;
    }

    const createBuf = (sizeOrData, usage) => {
      const buf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buf);
      gl.bufferData(gl.ARRAY_BUFFER, sizeOrData, usage);
      return buf;
    };

    const seeds = ensureSeeds();
    const models = ensureModels();
    const initial = models[state.activeModel] || models.building;

    state.gl = gl;
    state.backend = backend;
    state.cloudProg = cloudProg;
    state.cubeProg = cubeProg;

    state.bufFromPos = createBuf(new Float32Array(initial.positions), gl.DYNAMIC_DRAW);
    state.bufFromGrp = createBuf(new Float32Array(initial.groups), gl.DYNAMIC_DRAW);
    state.bufFromWgt = createBuf(new Float32Array(initial.weights), gl.DYNAMIC_DRAW);
    state.bufToPos = createBuf(new Float32Array(initial.positions), gl.DYNAMIC_DRAW);
    state.bufToGrp = createBuf(new Float32Array(initial.groups), gl.DYNAMIC_DRAW);
    state.bufToWgt = createBuf(new Float32Array(initial.weights), gl.DYNAMIC_DRAW);
    state.bufSeed = createBuf(seeds, gl.STATIC_DRAW);

    state.bufCubeLines = createBuf(state.cubeLineData.byteLength, gl.DYNAMIC_DRAW);
    state.bufCubePts = createBuf(state.cubePtData.byteLength, gl.DYNAMIC_DRAW);

    state.cloudLocs = {
      aPosFrom: gl.getAttribLocation(cloudProg, "aPosFrom"),
      aGroupFrom: gl.getAttribLocation(cloudProg, "aGroupFrom"),
      aWeightFrom: gl.getAttribLocation(cloudProg, "aWeightFrom"),
      aPosTo: gl.getAttribLocation(cloudProg, "aPosTo"),
      aGroupTo: gl.getAttribLocation(cloudProg, "aGroupTo"),
      aWeightTo: gl.getAttribLocation(cloudProg, "aWeightTo"),
      aSeed: gl.getAttribLocation(cloudProg, "aSeed"),

      uModel: gl.getUniformLocation(cloudProg, "uModel"),
      uView: gl.getUniformLocation(cloudProg, "uView"),
      uProj: gl.getUniformLocation(cloudProg, "uProj"),
      uTime: gl.getUniformLocation(cloudProg, "uTime"),
      uMorph: gl.getUniformLocation(cloudProg, "uMorph"),
      uDpr: gl.getUniformLocation(cloudProg, "uDpr"),
      uPointSize: gl.getUniformLocation(cloudProg, "uPointSize"),
      uPointScale: gl.getUniformLocation(cloudProg, "uPointScale"),
      uCamDist: gl.getUniformLocation(cloudProg, "uCamDist"),
      uRayOrigin: gl.getUniformLocation(cloudProg, "uRayOrigin"),
      uRayDir: gl.getUniformLocation(cloudProg, "uRayDir"),
      uCursorActive: gl.getUniformLocation(cloudProg, "uCursorActive"),

      uColLo: gl.getUniformLocation(cloudProg, "uColLo"),
      uColMid: gl.getUniformLocation(cloudProg, "uColMid"),
      uColHi: gl.getUniformLocation(cloudProg, "uColHi"),
      uColSweep: gl.getUniformLocation(cloudProg, "uColSweep"),
      uColLime: gl.getUniformLocation(cloudProg, "uColLime"),
      uSweepPos: gl.getUniformLocation(cloudProg, "uSweepPos"),
      uOpacityScale: gl.getUniformLocation(cloudProg, "uOpacityScale"),
      uIsLight: gl.getUniformLocation(cloudProg, "uIsLight"),
    };

    state.cubeLocs = {
      aPos: gl.getAttribLocation(cubeProg, "aPos"),
      aColor: gl.getAttribLocation(cubeProg, "aColor"),
      aPtSize: gl.getAttribLocation(cubeProg, "aPtSize"),
      uView: gl.getUniformLocation(cubeProg, "uView"),
      uProj: gl.getUniformLocation(cubeProg, "uProj"),
      uDpr: gl.getUniformLocation(cubeProg, "uDpr"),
      uAsPoint: gl.getUniformLocation(cubeProg, "uAsPoint"),
    };

    return true;
  }

  function initCanvas2D(canvas) {
    const ctx = canvas.getContext("2d");
    if (!ctx) return false;
    state.ctx2d = ctx;
    state.backend = "canvas2d";
    return true;
  }

  function resizeCanvas() {
    if (!state.canvas) return;
    const rect = state.canvas.getBoundingClientRect();
    const cssW = Math.max(1, Math.round(rect.width || window.innerWidth || 1280));
    const cssH = Math.max(1, Math.round(rect.height || window.innerHeight || 720));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const pxW = Math.max(1, Math.round(cssW * dpr));
    const pxH = Math.max(1, Math.round(cssH * dpr));

    if (state.canvas.width !== pxW || state.canvas.height !== pxH) {
      state.canvas.width = pxW;
      state.canvas.height = pxH;
    }
    state.width = cssW;
    state.height = cssH;
    state.dpr = dpr;
    if (state.gl) {
      state.gl.viewport(0, 0, pxW, pxH);
    }
  }

  function updateMatrices() {
    const aspect = state.width / Math.max(1, state.height);
    const narrowFactor = aspect < 0.85 ? 1.18 : aspect < 1.15 ? 1.07 : 1.0;
    const fovY = (38 * Math.PI) / 180;
    const tanHalfY = Math.tan(fovY * 0.5);

    // Smoothly interpolate active -> target model bounding metrics for camera framing
    const mFromMeta = MODEL_BY_KEY[state.activeModel] || MODEL_META[0];
    const mToMeta = MODEL_BY_KEY[state.targetModel] || MODEL_META[0];
    const mT = state.morphing ? smoothstep(0, 1, state.morphProgress) : 1.0;
    const centerY = lerp(mFromMeta.centerY, mToMeta.centerY, mT);
    const halfH = lerp(mFromMeta.halfH, mToMeta.halfH, mT);
    const halfW = lerp(mFromMeta.halfW, mToMeta.halfW, mT);

    // Measure #lidarStageSlot (hero 2-col/stacked slot) or fall back to stage/gap bounds
    let shiftX = 0;
    let shiftY = 0;
    let stageWidthFrac = 1.0;
    let gapHeightFrac = 0.84;
    let usedStageSlot = false;
    let slotW = state.width;
    let slotH = state.height * 0.84;

    if (state.width > 0 && state.height > 0) {
      if (state.densityMode === "hero") {
        const slotEl = document.getElementById("lidarStageSlot");
        const slotRect = slotEl ? slotEl.getBoundingClientRect() : null;
        if (slotRect && slotRect.width > 120 && slotRect.height > 120) {
          const cRect = state.canvas ? state.canvas.getBoundingClientRect() : null;
          const cLeft = cRect ? cRect.left : 0;
          const cTop = cRect ? cRect.top : 0;
          let usableTop = slotRect.top;
          let usableBot = slotRect.bottom;
          const hudTop = slotEl.querySelector(".lidar-hud-top");
          if (hudTop) {
            const hr = hudTop.getBoundingClientRect();
            if (hr.height > 4 && hr.top >= slotRect.top - 2 && hr.bottom < slotRect.top + slotRect.height * 0.35) {
              usableTop = Math.max(usableTop, hr.bottom + 6);
            }
          }
          if (usableBot - usableTop < 100) {
            usableTop = slotRect.top;
            usableBot = slotRect.bottom;
          }
          const usableH = usableBot - usableTop;
          const slotCenterX = slotRect.left + slotRect.width * 0.5 - cLeft;
          const slotCenterY = usableTop + usableH * 0.5 - cTop;
          shiftX = clamp((slotCenterX / state.width) * 2 - 1, -0.92, 0.92);
          shiftY = clamp(1 - (slotCenterY / state.height) * 2, -0.92, 0.92);
          stageWidthFrac = clamp(slotRect.width / state.width, 0.16, 0.98);
          gapHeightFrac = clamp(usableH / state.height, 0.12, 0.98);
          slotW = slotRect.width;
          slotH = usableH;
          usedStageSlot = true;
        }
      }

      if (!usedStageSlot && state.densityMode !== "lock") {
        const stage = document.getElementById("workspaceStage");
        if (stage) {
          const sr = stage.getBoundingClientRect();
          if (sr.width > 80) {
            shiftX = clamp(((sr.left + sr.width * 0.5) / state.width) * 2 - 1, -0.35, 0.35);
            stageWidthFrac = clamp(sr.width / state.width, 0.35, 1.0);
            slotW = sr.width;
          }
        }

        if (state.densityMode === "hero") {
          const heroEl = document.getElementById("emptyHero");
          const dockEl = document.getElementById("composerDock");
          if (heroEl && !heroEl.hidden && dockEl) {
            const hr = heroEl.getBoundingClientRect();
            const dr = dockEl.getBoundingClientRect();
            if (hr.height > 20 && dr.height > 20 && dr.top > hr.bottom + 80) {
              const pad = state.height < 740 ? 8 : 14;
              const gapTop = hr.bottom + pad;
              const gapBot = dr.top - pad;
              const gapH = Math.max(100, gapBot - gapTop);
              const gapCenterY = (gapTop + gapBot) * 0.5;
              shiftY = clamp(1.0 - (gapCenterY / state.height) * 2.0, -0.45, 0.45);
              gapHeightFrac = clamp(gapH / state.height, 0.22, 0.86);
              slotH = gapH;
            }
          }
        } else if (state.densityMode === "ambient") {
          const dockEl = document.getElementById("composerDock");
          const topMargin = 62;
          const botMargin = dockEl ? Math.max(topMargin + 120, dockEl.getBoundingClientRect().top - 12) : state.height;
          const gapCenterY = (topMargin + botMargin) * 0.5;
          shiftY = clamp(1.0 - (gapCenterY / state.height) * 2.0, -0.35, 0.35);
          gapHeightFrac = clamp((botMargin - topMargin) / state.height, 0.35, 0.88);
          slotH = Math.max(120, botMargin - topMargin);
        }
      }
    }

    state.slotW = Math.max(120, slotW);
    state.slotH = Math.max(120, slotH);

    let baseDist;
    if (usedStageSlot) {
      const targetFill = 0.84;
      const depthPad = halfW * 0.14;
      const fitVertDist = halfH / (tanHalfY * gapHeightFrac * targetFill) + depthPad;
      const fitHorizDist = halfW / (tanHalfY * aspect * stageWidthFrac * targetFill) + depthPad;
      baseDist = clamp(Math.max(4.0, fitVertDist, fitHorizDist), 4.0, 32.0);
    } else {
      const fitVertDist = halfH / (tanHalfY * gapHeightFrac * 0.90);
      const fitHorizDist = halfW / (tanHalfY * aspect * stageWidthFrac * 0.88);
      baseDist = clamp(Math.max(5.25 * narrowFactor, fitVertDist, fitHorizDist), 5.25, 24.0);
    }
    state.camDist = baseDist;

    const baseYaw = 0.16; // camera slightly offset; turntable handles full model orbit
    const basePitch = 0.34;
    const camYaw = baseYaw + state.smoothNdcX * MAX_PARALLAX_YAW;
    const camPitch = clamp(basePitch - state.smoothNdcY * MAX_PARALLAX_PITCH, 0.10, 0.72);

    const cosP = Math.cos(camPitch);
    const eye = [
      Math.sin(camYaw) * cosP * baseDist,
      Math.sin(camPitch) * baseDist + centerY,
      Math.cos(camYaw) * cosP * baseDist,
    ];

    mat4Perspective(state.mProj, fovY, aspect, 0.2, 70.0, shiftX, shiftY);
    mat4LookAt(state.mView, eye, [0, centerY, 0], [0, 1, 0]);
    mat4RotateY(state.mModel, state.yawAngle);

    mat4Multiply(state.mVP, state.mProj, state.mView);
    mat4Multiply(state.mMVP, state.mVP, state.mModel);
    mat4Invert(state.mInvVP, state.mVP);
    mat4Invert(state.mInvMVP, state.mMVP);
  }

  /* -------------------------------------------------------------------------- */
  /*  Effect B: Trailing 3D Perspective Cubes Spawning & Updating               */
  /* -------------------------------------------------------------------------- */
  function spawnCursorCube(ndcX, ndcY, vxNdc, vyNdc) {
    if (!state.mInvVP) return;
    const ray = computeRayFromNdc(state.mInvVP, ndcX, ndcY);
    const rng = state.cubeRng;
    // Place cube cleanly along pointer ray at adaptive focal depth
    const distScale = (state.camDist || 5.25) / 5.25;
    const depth = (3.85 + (rng() - 0.5) * 1.10) * distScale;
    const pos = [
      ray.origin[0] + ray.dir[0] * depth,
      ray.origin[1] + ray.dir[1] * depth,
      ray.origin[2] + ray.dir[2] * depth,
    ];

    const speed = Math.hypot(vxNdc, vyNdc);
    const scaleBoost = clamp(0.88 + speed * 2.5, 0.88, 1.36);
    const size = (0.042 + rng() * 0.038) * scaleBoost * distScale;

    // 3D velocity drifting subtly along cursor motion + gentle buoyant scatter
    const vel = [
      vxNdc * 0.75 + (rng() - 0.5) * 0.16,
      vyNdc * 0.75 + 0.10 + (rng() - 0.5) * 0.14,
      (rng() - 0.5) * 0.24,
    ];

    const dustOffsets = [];
    for (let i = 0; i < DUST_PER_CUBE; i++) {
      const c = CUBE_VERTS[i % 8];
      dustOffsets.push({
        x: c[0] * size,
        y: c[1] * size,
        z: c[2] * size,
        vx: (c[0] * 0.28 + (rng() - 0.5) * 0.42),
        vy: (c[1] * 0.28 + 0.16 + (rng() - 0.5) * 0.38),
        vz: (c[2] * 0.28 + (rng() - 0.5) * 0.42),
      });
    }

    if (state.cubes.length >= MAX_CUBES) {
      state.cubes.shift();
    }

    state.cubes.push({
      pos,
      vel,
      rot: [rng() * Math.PI * 2, rng() * Math.PI * 2, rng() * Math.PI * 2],
      rotVel: [
        (rng() - 0.5) * 4.4,
        (rng() - 0.5) * 4.8,
        (rng() - 0.5) * 4.2,
      ],
      size,
      age: 0,
      life: CUBE_LIFE_SEC,
      isLime: rng() < 0.38,
      ticked: rng() < 0.55, // alternate full 12-edge wireframe cubes & corner-ticked 3D brackets
      dust: dustOffsets,
    });
  }

  function updateCubes(dt) {
    for (let i = state.cubes.length - 1; i >= 0; i--) {
      const c = state.cubes[i];
      c.age += dt;
      if (c.age >= c.life) {
        state.cubes.splice(i, 1);
        continue;
      }
      c.pos[0] += c.vel[0] * dt;
      c.pos[1] += c.vel[1] * dt;
      c.pos[2] += c.vel[2] * dt;
      c.vel[0] *= Math.exp(-dt * 2.2);
      c.vel[1] *= Math.exp(-dt * 2.2);
      c.vel[2] *= Math.exp(-dt * 2.2);

      c.rot[0] += c.rotVel[0] * dt;
      c.rot[1] += c.rotVel[1] * dt;
      c.rot[2] += c.rotVel[2] * dt;
    }
  }

  /* -------------------------------------------------------------------------- */
  /*  WebGL Render Path                                                         */
  /* -------------------------------------------------------------------------- */
  function getSweepPos(t) {
    // 6.5s cycle: smooth ease-in-out sweep across [-2.25, +2.25] with brief crisp pause
    const phase = (t % SWEEP_PERIOD) / SWEEP_PERIOD;
    const active = clamp(phase / 0.86, 0, 1);
    const eased = active * active * (3 - 2 * active);
    return lerp(-2.25, 2.25, eased);
  }

  function getDensityMetrics() {
    if (state.densityMode === "ambient") {
      return { opacity: 0.34, pointScale: 0.88 };
    }
    if (state.densityMode === "lock") {
      return { opacity: 0.92, pointScale: 0.96 };
    }
    return { opacity: 1.0, pointScale: 1.0 };
  }

  function getSlotPointScale() {
    const slotH = state.slotH || state.height || 460;
    return clamp(Math.sqrt(slotH / 460), 0.98, 1.95);
  }

  function bindAttr(gl, loc, buf, size) {
    if (loc < 0) return;
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 0, 0);
  }

  function renderWebGL() {
    const gl = state.gl;
    if (!gl || gl.isContextLost()) return;

    updateMatrices();
    const pal = THEMES[state.theme] || THEMES.dark;
    const density = getDensityMetrics();
    const ray = computeRayFromNdc(state.mInvMVP, state.smoothNdcX, state.smoothNdcY);
    const sweepPos = state.reducedMotion ? 0.05 : getSweepPos(state.simTime);

    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

    // 1. Render 16,384-point LiDAR Cloud
    gl.enable(gl.DEPTH_TEST);
    gl.depthMask(true);
    gl.useProgram(state.cloudProg);
    const cl = state.cloudLocs;

    bindAttr(gl, cl.aPosFrom, state.bufFromPos, 3);
    bindAttr(gl, cl.aGroupFrom, state.bufFromGrp, 1);
    bindAttr(gl, cl.aWeightFrom, state.bufFromWgt, 1);
    bindAttr(gl, cl.aPosTo, state.bufToPos, 3);
    bindAttr(gl, cl.aGroupTo, state.bufToGrp, 1);
    bindAttr(gl, cl.aWeightTo, state.bufToWgt, 1);
    bindAttr(gl, cl.aSeed, state.bufSeed, 3);

    gl.uniformMatrix4fv(cl.uModel, false, state.mModel);
    gl.uniformMatrix4fv(cl.uView, false, state.mView);
    gl.uniformMatrix4fv(cl.uProj, false, state.mProj);
    gl.uniform1f(cl.uTime, state.simTime);
    gl.uniform1f(cl.uMorph, state.morphProgress);
    gl.uniform1f(cl.uDpr, state.dpr);
    gl.uniform1f(cl.uPointSize, getSlotPointScale() * state.dpr);
    gl.uniform1f(cl.uPointScale, density.pointScale);
    gl.uniform1f(cl.uCamDist, state.camDist);
    gl.uniform3f(cl.uRayOrigin, ray.origin[0], ray.origin[1], ray.origin[2]);
    gl.uniform3f(cl.uRayDir, ray.dir[0], ray.dir[1], ray.dir[2]);
    gl.uniform1f(cl.uCursorActive, state.cursorActive);

    gl.uniform3fv(cl.uColLo, pal.colLo);
    gl.uniform3fv(cl.uColMid, pal.colMid);
    gl.uniform3fv(cl.uColHi, pal.colHi);
    gl.uniform3fv(cl.uColSweep, pal.colSweep);
    gl.uniform3fv(cl.uColLime, pal.colLime);
    gl.uniform1f(cl.uSweepPos, sweepPos);
    gl.uniform1f(cl.uOpacityScale, density.opacity);
    gl.uniform1f(cl.uIsLight, pal.isLight);

    gl.drawArrays(gl.POINTS, 0, POINT_COUNT);

    // 2. Render Effect B: Trailing 3D Perspective Wireframe Cubes & Dissolving Dust
    if (state.cubes.length > 0) {
      let lineFloatIdx = 0;
      let ptFloatIdx = 0;
      const lineArr = state.cubeLineData;
      const ptArr = state.cubePtData;

      const rotVerts = new Array(8);
      const pushLineV = (p, col, a) => {
        lineArr[lineFloatIdx++] = p[0];
        lineArr[lineFloatIdx++] = p[1];
        lineArr[lineFloatIdx++] = p[2];
        lineArr[lineFloatIdx++] = col[0];
        lineArr[lineFloatIdx++] = col[1];
        lineArr[lineFloatIdx++] = col[2];
        lineArr[lineFloatIdx++] = a;
      };
      const pushPtV = (x, y, z, col, a, sz) => {
        ptArr[ptFloatIdx++] = x;
        ptArr[ptFloatIdx++] = y;
        ptArr[ptFloatIdx++] = z;
        ptArr[ptFloatIdx++] = col[0];
        ptArr[ptFloatIdx++] = col[1];
        ptArr[ptFloatIdx++] = col[2];
        ptArr[ptFloatIdx++] = a;
        ptArr[ptFloatIdx++] = sz;
      };

      const cubeAlphaScale = state.densityMode === "ambient" ? 0.72 : 1.0;
      const cubePtScale = lerp(1.0, getSlotPointScale(), 0.65);

      for (let i = 0; i < state.cubes.length; i++) {
        const c = state.cubes[i];
        const t = clamp(c.age / c.life, 0, 1);
        const fadeIn = smoothstep(0.0, 0.08, t);
        const wireFade = 1.0 - smoothstep(0.45, 0.94, t);
        const wireAlpha = clamp(fadeIn * wireFade * 1.0 * cubeAlphaScale, 0, 1);
        const scale = c.size * lerp(0.78, 1.08, Math.sin(Math.min(1, t * 2) * Math.PI * 0.5)) * lerp(1.0, 0.58, smoothstep(0.50, 1.0, t));
        const col = c.isLime ? pal.colLime : pal.colCubeSteel;
        const hiCol = c.isLime ? pal.colLime : pal.colCubeHi;

        for (let v = 0; v < 8; v++) {
          const cv = CUBE_VERTS[v];
          const rv = rotateVec3(cv[0] * scale, cv[1] * scale, cv[2] * scale, c.rot[0], c.rot[1], c.rot[2]);
          rotVerts[v] = [c.pos[0] + rv[0], c.pos[1] + rv[1], c.pos[2] + rv[2]];
        }

        if (wireAlpha > 0.02) {
          if (c.ticked) {
            // Corner-ticked 3D bounding cube (3 orthogonal ticks per corner)
            const tickLen = 0.44;
            for (let v = 0; v < 8; v++) {
              const cv = CUBE_VERTS[v];
              const pA = rotVerts[v];
              for (let ax = 0; ax < 3; ax++) {
                const tv = [cv[0], cv[1], cv[2]];
                tv[ax] = cv[ax] * (1 - tickLen * 2);
                const rT = rotateVec3(tv[0] * scale, tv[1] * scale, tv[2] * scale, c.rot[0], c.rot[1], c.rot[2]);
                const pB = [c.pos[0] + rT[0], c.pos[1] + rT[1], c.pos[2] + rT[2]];
                pushLineV(pA, col, wireAlpha);
                pushLineV(pB, col, wireAlpha);
              }
            }
          } else {
            for (let e = 0; e < 12; e++) {
              const [i0, i1] = CUBE_EDGES[e];
              pushLineV(rotVerts[i0], col, wireAlpha);
              pushLineV(rotVerts[i1], col, wireAlpha);
            }
          }
        }

        // 8 crisp corner vertices
        const cornerAlpha = fadeIn * (1.0 - smoothstep(0.48, 0.97, t)) * cubeAlphaScale;
        if (cornerAlpha > 0.02) {
          for (let v = 0; v < 8; v++) {
            const p = rotVerts[v];
            pushPtV(p[0], p[1], p[2], hiCol, cornerAlpha, 2.75 * cubePtScale);
          }
        }

        // Dissolving digital dust particles detaching from the cube over 0.85s
        const dustT = clamp((t - 0.28) / 0.72, 0, 1);
        if (dustT > 0) {
          const dustAlpha = (1.0 - smoothstep(0.25, 1.0, dustT)) * smoothstep(0.0, 0.18, dustT) * 1.0 * cubeAlphaScale;
          if (dustAlpha > 0.02) {
            for (let d = 0; d < c.dust.length; d++) {
              const dp = c.dust[d];
              const rd = rotateVec3(dp.x, dp.y, dp.z, c.rot[0], c.rot[1], c.rot[2]);
              const dx = c.pos[0] + rd[0] + dp.vx * dustT * 0.48;
              const dy = c.pos[1] + rd[1] + dp.vy * dustT * 0.48;
              const dz = c.pos[2] + rd[2] + dp.vz * dustT * 0.48;
              pushPtV(dx, dy, dz, hiCol, dustAlpha, lerp(2.45, 1.30, dustT) * cubePtScale);
            }
          }
        }
      }

      const lineVertCount = lineFloatIdx / 7;
      const ptVertCount = ptFloatIdx / 8;

      gl.depthMask(false);
      gl.useProgram(state.cubeProg);
      const cbl = state.cubeLocs;
      gl.uniformMatrix4fv(cbl.uView, false, state.mView);
      gl.uniformMatrix4fv(cbl.uProj, false, state.mProj);
      gl.uniform1f(cbl.uDpr, state.dpr);

      if (lineVertCount > 0) {
        gl.bindBuffer(gl.ARRAY_BUFFER, state.bufCubeLines);
        gl.bufferSubData(gl.ARRAY_BUFFER, 0, lineArr.subarray(0, lineFloatIdx));
        if (cbl.aPos >= 0) {
          gl.enableVertexAttribArray(cbl.aPos);
          gl.vertexAttribPointer(cbl.aPos, 3, gl.FLOAT, false, 28, 0);
        }
        if (cbl.aColor >= 0) {
          gl.enableVertexAttribArray(cbl.aColor);
          gl.vertexAttribPointer(cbl.aColor, 4, gl.FLOAT, false, 28, 12);
        }
        if (cbl.aPtSize >= 0) {
          gl.disableVertexAttribArray(cbl.aPtSize);
          gl.vertexAttrib1f(cbl.aPtSize, 1.0);
        }
        gl.uniform1f(cbl.uAsPoint, 0.0);
        gl.drawArrays(gl.LINES, 0, lineVertCount);
      }

      if (ptVertCount > 0) {
        gl.bindBuffer(gl.ARRAY_BUFFER, state.bufCubePts);
        gl.bufferSubData(gl.ARRAY_BUFFER, 0, ptArr.subarray(0, ptFloatIdx));
        if (cbl.aPos >= 0) {
          gl.enableVertexAttribArray(cbl.aPos);
          gl.vertexAttribPointer(cbl.aPos, 3, gl.FLOAT, false, 32, 0);
        }
        if (cbl.aColor >= 0) {
          gl.enableVertexAttribArray(cbl.aColor);
          gl.vertexAttribPointer(cbl.aColor, 4, gl.FLOAT, false, 32, 12);
        }
        if (cbl.aPtSize >= 0) {
          gl.enableVertexAttribArray(cbl.aPtSize);
          gl.vertexAttribPointer(cbl.aPtSize, 1, gl.FLOAT, false, 32, 28);
        }
        gl.uniform1f(cbl.uAsPoint, 1.0);
        gl.drawArrays(gl.POINTS, 0, ptVertCount);
      }
      gl.depthMask(true);
    }
  }

  /* -------------------------------------------------------------------------- */
  /*  High-DPI Canvas2D 3D Fallback Render Path                                 */
  /* -------------------------------------------------------------------------- */
  function rgbCss(c, alpha) {
    return `rgba(${Math.round(c[0] * 255)},${Math.round(c[1] * 255)},${Math.round(c[2] * 255)},${alpha.toFixed(3)})`;
  }

  function renderCanvas2D() {
    const ctx = state.ctx2d;
    if (!ctx) return;

    updateMatrices();
    const models = ensureModels();
    const seeds = ensureSeeds();
    const mFrom = models[state.activeModel] || models.building;
    const mTo = models[state.targetModel] || models.building;
    const pal = THEMES[state.theme] || THEMES.dark;
    const density = getDensityMetrics();
    const sweepPos = state.reducedMotion ? 0.05 : getSweepPos(state.simTime);
    const ray = computeRayFromNdc(state.mInvMVP, state.smoothNdcX, state.smoothNdcY);

    const w = state.width * state.dpr;
    const h = state.height * state.dpr;
    ctx.clearRect(0, 0, w, h);

    const m = state.mMVP;
    const halfW = w * 0.5;
    const halfH = h * 0.5;
    const tMorph = clamp(state.morphProgress, 0, 1);
    const slotPtScale = getSlotPointScale();

    for (let i = 0; i < POINT_COUNT; i++) {
      const s0 = seeds[i * 3];
      const s1 = seeds[i * 3 + 1];
      const s2 = seeds[i * 3 + 2];
      const localT = clamp((tMorph - s0 * 0.18) / 0.82, 0, 1);
      const easeT = localT * localT * (3 - 2 * localT);
      const idx3 = i * 3;

      let px = lerp(mFrom.positions[idx3], mTo.positions[idx3], easeT);
      let py = lerp(mFrom.positions[idx3 + 1], mTo.positions[idx3 + 1], easeT);
      let pz = lerp(mFrom.positions[idx3 + 2], mTo.positions[idx3 + 2], easeT);

      const burst = Math.pow(Math.max(0, Math.sin(localT * Math.PI)), 1.12);
      if (burst > 0.002) {
        const rXZ = Math.hypot(px, pz);
        const sw = burst * (1.85 + 1.35 * s1) / (0.45 + rXZ);
        const cs = Math.cos(sw), sn = Math.sin(sw);
        const nx = px * cs - pz * sn;
        const nz = px * sn + pz * cs;
        px = nx; pz = nz;
        const rLen = Math.hypot(px, py + 0.08, pz) || 1;
        const rad = 0.34 + 0.52 * s2;
        px += ((Math.sin(py * 3.5 + state.simTime * 2.4 + s1 * 6.28) * 0.42) + (px / rLen) * rad * 0.58) * burst * 0.64;
        py += ((Math.cos(px * 3.2 - state.simTime * 2.0 + s2 * 6.28) * 0.42) + ((py + 0.08) / rLen) * rad * 0.58) * burst * 0.64;
        pz += ((Math.sin(pz * 3.6 + state.simTime * 2.2 + s0 * 6.28) * 0.42) + (pz / rLen) * rad * 0.58) * burst * 0.64;
      }

      let voxelHit = 0;
      if (state.cursorActive > 0.01) {
        const rx = px - ray.origin[0], ry = py - ray.origin[1], rz = pz - ray.origin[2];
        const along = rx * ray.dir[0] + ry * ray.dir[1] + rz * ray.dir[2];
        const dRay = Math.hypot(rx - ray.dir[0] * along, ry - ray.dir[1] * along, rz - ray.dir[2] * along);
        voxelHit = smoothstep(0.46, 0.05, dRay) * state.cursorActive;
        if (voxelHit > 0.005) {
          const grid = 0.085;
          px = lerp(px, Math.round(px / grid) * grid - ray.dir[0] * 0.115, voxelHit * 0.88);
          py = lerp(py, Math.round(py / grid) * grid - ray.dir[1] * 0.115, voxelHit * 0.88);
          pz = lerp(pz, Math.round(pz / grid) * grid - ray.dir[2] * 0.115, voxelHit * 0.88);
        }
      }

      const cw = m[3] * px + m[7] * py + m[11] * pz + m[15];
      if (cw <= 0.1) continue;
      const sx = ((m[0] * px + m[4] * py + m[8] * pz + m[12]) / cw + 1) * halfW;
      const sy = (1 - (m[1] * px + m[5] * py + m[9] * pz + m[13]) / cw) * halfH;
      if (sx < -4 || sx > w + 4 || sy < -4 || sy > h + 4) continue;

      const g = lerp(mFrom.groups[i], mTo.groups[i], easeT);
      const isTerrain = 1 - smoothstep(0, 0.65, g);
      const isLime = smoothstep(1.35, 2.0, g);
      const groundFade = lerp(1, 1 - smoothstep(1.32, 2.38, Math.hypot(px, pz)), isTerrain);
      if (groundFade < 0.04) continue;

      const scanCoord = px * 0.78 + py * 0.21 + pz * 0.55;
      const dPlane = Math.abs(scanCoord - sweepPos);
      const sweepHit = clamp(Math.exp(-dPlane * dPlane * 34), 0, 1);

      const hNorm = clamp((py + 0.90) / 2.35, 0, 1);
      let col = hNorm < 0.5
        ? [lerp(pal.colLo[0], pal.colMid[0], hNorm * 2), lerp(pal.colLo[1], pal.colMid[1], hNorm * 2), lerp(pal.colLo[2], pal.colMid[2], hNorm * 2)]
        : [lerp(pal.colMid[0], pal.colHi[0], (hNorm - 0.5) * 2), lerp(pal.colMid[1], pal.colHi[1], (hNorm - 0.5) * 2), lerp(pal.colMid[2], pal.colHi[2], (hNorm - 0.5) * 2)];
      if (sweepHit > 0.02) {
        col = [lerp(col[0], pal.colSweep[0], sweepHit * 0.85), lerp(col[1], pal.colSweep[1], sweepHit * 0.85), lerp(col[2], pal.colSweep[2], sweepHit * 0.85)];
      }
      if (isLime > 0.05 || voxelHit > 0.05) {
        const lk = Math.max(isLime * 0.9, voxelHit);
        col = [lerp(col[0], pal.colLime[0], lk), lerp(col[1], pal.colLime[1], lk), lerp(col[2], pal.colLime[2], lk)];
      }

      const alpha = clamp(groundFade * density.opacity * lerp(0.64, 1.0, 1 - isTerrain) * 1.18 + sweepHit * 0.25 + voxelHit * 0.25, 0, 1);
      const ptSz = lerp(1.38, 2.35, lerp(mFrom.weights[i], mTo.weights[i], easeT)) * state.dpr * slotPtScale * density.pointScale;
      ctx.fillStyle = rgbCss(col, alpha);
      ctx.fillRect(sx - ptSz * 0.5, sy - ptSz * 0.5, ptSz, ptSz);
    }

    // 2D fallback rendering for Effect B cubes
    if (state.cubes.length > 0) {
      const vp = state.mVP;
      const projPt = (p) => {
        const cw = vp[3] * p[0] + vp[7] * p[1] + vp[11] * p[2] + vp[15];
        if (cw <= 0.1) return null;
        return [
          ((vp[0] * p[0] + vp[4] * p[1] + vp[8] * p[2] + vp[12]) / cw + 1) * halfW,
          (1 - (vp[1] * p[0] + vp[5] * p[1] + vp[9] * p[2] + vp[13]) / cw) * halfH,
        ];
      };

      ctx.lineWidth = Math.max(1, 1.15 * state.dpr);
      for (const c of state.cubes) {
        const t = clamp(c.age / c.life, 0, 1);
        const alpha = smoothstep(0, 0.08, t) * (1 - smoothstep(0.38, 0.9, t));
        if (alpha < 0.02) continue;
        const scale = c.size * lerp(1.0, 0.55, smoothstep(0.48, 1.0, t));
        const col = c.isLime ? pal.colLime : pal.colCubeSteel;
        ctx.strokeStyle = rgbCss(col, alpha * 0.9);
        const pts2d = CUBE_VERTS.map((cv) => {
          const rv = rotateVec3(cv[0] * scale, cv[1] * scale, cv[2] * scale, c.rot[0], c.rot[1], c.rot[2]);
          return projPt([c.pos[0] + rv[0], c.pos[1] + rv[1], c.pos[2] + rv[2]]);
        });
        ctx.beginPath();
        for (const [i0, i1] of CUBE_EDGES) {
          const a = pts2d[i0], b = pts2d[i1];
          if (a && b) {
            ctx.moveTo(a[0], a[1]);
            ctx.lineTo(b[0], b[1]);
          }
        }
        ctx.stroke();
      }
    }
  }

  function renderFrame() {
    if (!state.initialized) return;
    resizeCanvas();
    if (state.backend === "webgl2" || state.backend === "webgl") {
      renderWebGL();
    } else if (state.backend === "canvas2d") {
      renderCanvas2D();
    }
  }

  /* -------------------------------------------------------------------------- */
  /*  Animation Loop, Cycling & Event Wiring                                    */
  /* -------------------------------------------------------------------------- */
  function startMorphTo(nextKey) {
    if (!MODEL_BY_KEY[nextKey]) return;
    if (state.reducedMotion) {
      state.activeModel = nextKey;
      state.targetModel = nextKey;
      state.morphProgress = 1.0;
      state.morphing = false;
      uploadModelToSlot("from", nextKey);
      uploadModelToSlot("to", nextKey);
      emitModelChange();
      renderFrame();
      return;
    }

    if (state.targetModel === nextKey && !state.morphing) {
      return;
    }

    // Snapshot current settled model as `from`, upload `nextKey` to `to`
    const settledFrom = state.morphing ? state.targetModel : state.activeModel;
    state.activeModel = settledFrom;
    state.targetModel = nextKey;
    state.morphProgress = 0.0;
    state.morphing = true;
    state.cycleTimer = 0.0;

    uploadModelToSlot("from", settledFrom);
    uploadModelToSlot("to", nextKey);
    emitModelChange();
  }

  function tick(nowMs) {
    if (!state.initialized || state.reducedMotion || document.hidden) {
      state.rafId = 0;
      return;
    }

    const dt = state.lastFrameMs ? clamp((nowMs - state.lastFrameMs) / 1000, 0.001, 0.05) : 0.016;
    state.lastFrameMs = nowMs;
    state.simTime += dt;

    // Turntable orbit
    state.yawAngle = (state.yawAngle + TURNTABLE_SPEED * dt) % (Math.PI * 2);

    // Damped spring parallax & cursor activation
    const damp = 1 - Math.exp(-dt * 7.5);
    state.smoothNdcX += (state.pointerNdcX - state.smoothNdcX) * damp;
    state.smoothNdcY += (state.pointerNdcY - state.smoothNdcY) * damp;

    const effCursor = state.pointerPausedByPanel ? 0 : state.targetCursorActive;
    state.cursorActive += (effCursor - state.cursorActive) * (1 - Math.exp(-dt * 8.0));

    // Slowly decay cursor influence if pointer hasn't moved recently? Keep subtle voxel lock while hovering!
    updateCubes(dt);

    // Morph transition (2.2s)
    if (state.morphing) {
      state.morphProgress += dt / MORPH_DURATION_SEC;
      if (state.morphProgress >= 1.0) {
        state.morphProgress = 1.0;
        state.morphing = false;
        state.activeModel = state.targetModel;
        uploadModelToSlot("from", state.targetModel);
        emitModelChange();
      }
    } else if (state.autoCycle) {
      state.cycleTimer += dt;
      if (state.cycleTimer >= CYCLE_HOLD_SEC) {
        const curIdx = MODEL_KEYS.indexOf(state.targetModel);
        const nextKey = MODEL_KEYS[(curIdx + 1) % MODEL_KEYS.length];
        startMorphTo(nextKey);
      }
    }

    renderFrame();
    state.rafId = window.requestAnimationFrame(tick);
  }

  function ensureLoop() {
    if (!state.initialized) return;
    if (state.reducedMotion || document.hidden) {
      if (state.rafId) {
        window.cancelAnimationFrame(state.rafId);
        state.rafId = 0;
      }
      renderFrame();
      return;
    }
    if (!state.rafId) {
      state.lastFrameMs = 0;
      state.rafId = window.requestAnimationFrame(tick);
    }
  }

  function isPointerInQuietPanel(e) {
    if (state.densityMode !== "ambient") return false;
    const tgt = e.target;
    if (tgt && typeof tgt.closest === "function" && tgt.closest("#studioDock, .composer-box")) {
      return true;
    }
    const dock = document.getElementById("studioDock");
    if (dock && !dock.hidden) {
      const r = dock.getBoundingClientRect();
      if (r.width > 0 && e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) {
        return true;
      }
    }
    const comp = document.querySelector(".composer-box");
    if (comp) {
      const r = comp.getBoundingClientRect();
      if (r.width > 0 && e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) {
        return true;
      }
    }
    return false;
  }

  function handlePointerMove(e) {
    if (!state.initialized || !state.canvas) return;
    const rect = state.canvas.getBoundingClientRect();
    const w = rect.width || window.innerWidth || 1;
    const h = rect.height || window.innerHeight || 1;
    const ndcX = clamp(((e.clientX - rect.left) / w) * 2 - 1, -1, 1);
    const ndcY = clamp(1 - ((e.clientY - rect.top) / h) * 2, -1, 1);

    const prevNdcX = state.pointerNdcX;
    const prevNdcY = state.pointerNdcY;
    state.pointerNdcX = ndcX;
    state.pointerNdcY = ndcY;

    const paused = isPointerInQuietPanel(e);
    state.pointerPausedByPanel = paused;
    state.targetCursorActive = paused ? 0.0 : 1.0;

    if (paused || state.reducedMotion) {
      state.lastSpawnClientX = e.clientX;
      state.lastSpawnClientY = e.clientY;
      return;
    }

    if (state.lastSpawnClientX === null) {
      state.lastSpawnClientX = e.clientX;
      state.lastSpawnClientY = e.clientY;
      updateMatrices();
      spawnCursorCube(ndcX, ndcY, 0, 0);
      return;
    }

    const dx = e.clientX - state.lastSpawnClientX;
    const dy = e.clientY - state.lastSpawnClientY;
    const distPx = Math.hypot(dx, dy);

    if (distPx >= 15) {
      updateMatrices();
      const vxNdc = ndcX - prevNdcX;
      const vyNdc = ndcY - prevNdcY;
      const steps = Math.min(2, Math.floor(distPx / 42) + 1);
      for (let s = 1; s <= steps; s++) {
        const f = s / steps;
        const sx = lerp(prevNdcX, ndcX, f);
        const sy = lerp(prevNdcY, ndcY, f);
        spawnCursorCube(sx, sy, vxNdc * 4.0, vyNdc * 4.0);
      }
      state.lastSpawnClientX = e.clientX;
      state.lastSpawnClientY = e.clientY;
    }
  }

  function handlePointerLeave() {
    state.targetCursorActive = 0.0;
    state.pointerNdcX = 0.0;
    state.pointerNdcY = 0.0;
    state.lastSpawnClientX = null;
    state.lastSpawnClientY = null;
  }

  /* -------------------------------------------------------------------------- */
  /*  Public API (`window.LuuVanLidar`)                                         */
  /* -------------------------------------------------------------------------- */
  function init(canvasEl, opts = {}) {
    const el = typeof canvasEl === "string"
      ? document.querySelector(canvasEl)
      : (canvasEl || document.getElementById("vantageCanvas"));

    if (!el || typeof el.getContext !== "function") {
      return getState();
    }

    if (state.initialized && state.canvas === el) {
      if (opts.theme) setTheme(opts.theme);
      if (opts.densityMode) setDensityMode(opts.densityMode);
      if (typeof opts.autoCycle === "boolean") setAutoCycle(opts.autoCycle);
      if (opts.model) setModel(opts.model);
      if (typeof opts.onModelChange === "function") onModelChange(opts.onModelChange);
      return getState();
    }

    if (state.initialized) {
      destroy();
    }

    state.canvas = el;
    if (opts.theme !== undefined) {
      state.theme = opts.theme === "light" ? "light" : "dark";
    }
    if (opts.densityMode === "hero" || opts.densityMode === "ambient" || opts.densityMode === "lock") {
      state.densityMode = opts.densityMode;
    }
    state.reducedMotion = Boolean(reducedMotionQuery.matches);

    if (opts.model === "auto") {
      state.autoCycle = true;
    } else if (opts.model && MODEL_BY_KEY[opts.model]) {
      state.activeModel = opts.model;
      state.targetModel = opts.model;
      state.autoCycle = opts.autoCycle !== undefined ? Boolean(opts.autoCycle) : true;
    } else if (opts.autoCycle !== undefined) {
      state.autoCycle = Boolean(opts.autoCycle);
    }

    state.simTime = 2.6;
    state.morphProgress = 1.0;
    state.morphing = false;
    state.cycleTimer = 0.0;
    state.cubes = [];

    if (typeof opts.onModelChange === "function") {
      state.listeners.add(opts.onModelChange);
    }

    resizeCanvas();
    if (!initWebGL(el)) {
      initCanvas2D(el);
    }

    state.onPointerMoveBound = handlePointerMove;
    state.onPointerLeaveBound = handlePointerLeave;
    state.onResizeBound = () => {
      resizeCanvas();
      renderFrame();
    };
    state.onVisChangeBound = () => {
      if (!document.hidden) ensureLoop();
    };
    state.onReducedMotionBound = (ev) => {
      state.reducedMotion = Boolean(ev.matches);
      if (state.reducedMotion && state.morphing) {
        state.morphProgress = 1.0;
        state.morphing = false;
        state.activeModel = state.targetModel;
        uploadModelToSlot("from", state.targetModel);
      }
      ensureLoop();
    };
    state.onContextLostBound = (ev) => {
      ev.preventDefault();
      if (state.rafId) {
        window.cancelAnimationFrame(state.rafId);
        state.rafId = 0;
      }
    };
    state.onContextRestoredBound = () => {
      if (state.canvas && initWebGL(state.canvas)) {
        uploadModelToSlot("from", state.activeModel);
        uploadModelToSlot("to", state.targetModel);
        ensureLoop();
      }
    };

    window.addEventListener("pointermove", state.onPointerMoveBound, { passive: true });
    document.addEventListener("pointerleave", state.onPointerLeaveBound, { passive: true });
    window.addEventListener("resize", state.onResizeBound, { passive: true });
    document.addEventListener("visibilitychange", state.onVisChangeBound);
    el.addEventListener("webglcontextlost", state.onContextLostBound);
    el.addEventListener("webglcontextrestored", state.onContextRestoredBound);

    if (reducedMotionQuery && typeof reducedMotionQuery.addEventListener === "function") {
      reducedMotionQuery.addEventListener("change", state.onReducedMotionBound);
    }
    if (typeof ResizeObserver === "function") {
      state.resizeObserver = new ResizeObserver(state.onResizeBound);
      state.resizeObserver.observe(el);
    }

    state.initialized = true;
    emitModelChange();
    ensureLoop();
    return getState();
  }

  function setModel(key) {
    if (key === "auto") {
      state.autoCycle = true;
      state.cycleTimer = 0.0;
      emitModelChange();
      if (state.initialized) ensureLoop();
      return getState();
    }
    if (!MODEL_BY_KEY[key]) return getState();
    state.autoCycle = false;
    state.cycleTimer = 0.0;
    if (!state.initialized) {
      state.activeModel = key;
      state.targetModel = key;
      emitModelChange();
      return getState();
    }
    if (state.targetModel === key && !state.morphing) {
      emitModelChange();
      return getState();
    }
    startMorphTo(key);
    ensureLoop();
    return getState();
  }

  function setAutoCycle(enabled) {
    state.autoCycle = Boolean(enabled);
    if (state.autoCycle) state.cycleTimer = 0.0;
    emitModelChange();
    if (state.initialized) ensureLoop();
    return getState();
  }

  function setDensityMode(mode) {
    if (mode !== "hero" && mode !== "ambient" && mode !== "lock") return getState();
    state.densityMode = mode;
    if (mode !== "ambient") {
      state.pointerPausedByPanel = false;
    }
    if (state.initialized && state.reducedMotion) {
      renderFrame();
    }
    return getState();
  }

  function setTheme(theme) {
    state.theme = theme === "light" ? "light" : "dark";
    if (state.initialized && state.reducedMotion) {
      renderFrame();
    }
    return getState();
  }

  function onModelChange(cb) {
    if (typeof cb !== "function") return () => {};
    state.listeners.add(cb);
    if (state.initialized) {
      try {
        cb(getState());
      } catch {
        // ignore subscriber errors
      }
    }
    return () => state.listeners.delete(cb);
  }

  function destroy() {
    if (state.rafId) {
      window.cancelAnimationFrame(state.rafId);
      state.rafId = 0;
    }
    if (state.resizeObserver) {
      state.resizeObserver.disconnect();
      state.resizeObserver = null;
    }
    if (state.onPointerMoveBound) window.removeEventListener("pointermove", state.onPointerMoveBound);
    if (state.onPointerLeaveBound) document.removeEventListener("pointerleave", state.onPointerLeaveBound);
    if (state.onResizeBound) window.removeEventListener("resize", state.onResizeBound);
    if (state.onVisChangeBound) document.removeEventListener("visibilitychange", state.onVisChangeBound);
    if (reducedMotionQuery && state.onReducedMotionBound && typeof reducedMotionQuery.removeEventListener === "function") {
      reducedMotionQuery.removeEventListener("change", state.onReducedMotionBound);
    }
    if (state.canvas) {
      if (state.onContextLostBound) state.canvas.removeEventListener("webglcontextlost", state.onContextLostBound);
      if (state.onContextRestoredBound) state.canvas.removeEventListener("webglcontextrestored", state.onContextRestoredBound);
    }

    if (state.gl) {
      const gl = state.gl;
      const bufs = [
        state.bufFromPos, state.bufFromGrp, state.bufFromWgt,
        state.bufToPos, state.bufToGrp, state.bufToWgt,
        state.bufSeed, state.bufCubeLines, state.bufCubePts,
      ];
      for (const buf of bufs) {
        if (buf) gl.deleteBuffer(buf);
      }
      if (state.cloudProg) gl.deleteProgram(state.cloudProg);
      if (state.cubeProg) gl.deleteProgram(state.cubeProg);
    }

    state.gl = null;
    state.ctx2d = null;
    state.canvas = null;
    state.initialized = false;
    state.backend = "none";
    state.cubes = [];
  }

  window.LuuVanLidar = {
    MODELS: MODEL_META.map((m) => ({ ...m })),
    init,
    setModel,
    setAutoCycle,
    setDensityMode,
    setTheme,
    onModelChange,
    getState,
    destroy,
  };
})();

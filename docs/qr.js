// Minimal ISO/IEC 18004 Byte-mode QR Code encoder (ECC Level L, Versions 1..10).
((root) => {
  const EXP = new Uint8Array(512);
  const LOG = new Uint8Array(256);
  for (let i = 0, x = 1; i < 255; i++) {
    EXP[i] = x;
    LOG[x] = i;
    x = (x << 1) ^ (x & 0x80 ? 0x11d : 0);
  }
  for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];

  const mul = (a, b) => (a && b ? EXP[LOG[a] + LOG[b]] : 0);
  const polyMul = (p, q) => {
    const out = new Uint8Array(p.length + q.length - 1);
    for (let i = 0; i < p.length; i++)
      for (let j = 0; j < q.length; j++) out[i + j] ^= mul(p[i], q[j]);
    return out;
  };
  const rsGen = (n) => {
    let g = new Uint8Array([1]);
    for (let i = 0; i < n; i++) g = polyMul(g, new Uint8Array([1, EXP[i]]));
    return g;
  };
  const rsRem = (data, n) => {
    const g = rsGen(n);
    const r = new Uint8Array(data.length + n);
    r.set(data);
    for (let i = 0; i < data.length; i++) {
      const f = r[i];
      if (f) for (let j = 0; j < g.length; j++) r[i + j] ^= mul(g[j], f);
    }
    return r.slice(data.length);
  };

  // [version]: [totalDataCodewords, ecPerBlock, [[blockCount, dataPerBlock], ...], alignmentCenters]
  const SPEC = [
    null,
    [19, 7, [[1, 19]], []],
    [34, 10, [[1, 34]], [6, 18]],
    [55, 15, [[1, 55]], [6, 22]],
    [80, 20, [[1, 80]], [6, 26]],
    [108, 26, [[1, 108]], [6, 30]],
    [136, 18, [[2, 68]], [6, 34]],
    [156, 20, [[2, 78]], [6, 22, 38]],
    [194, 24, [[2, 97]], [6, 24, 42]],
    [232, 30, [[2, 116]], [6, 26, 46]],
    [274, 18, [[2, 68], [2, 69]], [6, 28, 50]],
  ];

  // Precomputed 15-bit format info for ECC level L (01) and masks 0..7.
  const FORMAT_L = [0x77c4, 0x72f3, 0x7daa, 0x789d, 0x662f, 0x6318, 0x6c41, 0x6976];
  const VERSION_INFO = { 7: 0x07c94, 8: 0x085bc, 9: 0x09a99, 10: 0x0a4d3 };

  function encode(text) {
    const bytes = new TextEncoder().encode(text);
    let ver = 0;
    for (let v = 1; v < SPEC.length; v++) {
      const hdrBits = 4 + (v >= 10 ? 16 : 8);
      if (Math.ceil((hdrBits + bytes.length * 8) / 8) <= SPEC[v][0]) {
        ver = v;
        break;
      }
    }
    if (!ver) return null;
    const [totalData, ecLen, groups, align] = SPEC[ver];
    const bits = [];
    const pushBits = (val, len) => {
      for (let i = len - 1; i >= 0; i--) bits.push((val >>> i) & 1);
    };
    pushBits(0x4, 4);
    pushBits(bytes.length, ver >= 10 ? 16 : 8);
    for (const b of bytes) pushBits(b, 8);
    for (let i = 0; i < 4 && bits.length < totalData * 8; i++) bits.push(0);
    while (bits.length % 8) bits.push(0);
    const cw = [];
    for (let i = 0; i < bits.length; i += 8) {
      let v = 0;
      for (let j = 0; j < 8; j++) v = (v << 1) | bits[i + j];
      cw.push(v);
    }
    for (let pad = 0; cw.length < totalData; pad++) cw.push(pad % 2 ? 0x11 : 0xec);

    const blocks = [];
    const ecs = [];
    let pos = 0;
    for (const [count, len] of groups) {
      for (let i = 0; i < count; i++) {
        const blk = new Uint8Array(cw.slice(pos, pos + len));
        pos += len;
        blocks.push(blk);
        ecs.push(rsRem(blk, ecLen));
      }
    }
    const stream = [];
    const maxBlk = Math.max(...blocks.map((b) => b.length));
    for (let i = 0; i < maxBlk; i++)
      for (const b of blocks) if (i < b.length) stream.push(b[i]);
    for (let i = 0; i < ecLen; i++)
      for (const e of ecs) stream.push(e[i]);

    const size = ver * 4 + 17;
    const grid = Array.from({ length: size }, () => new Uint8Array(size));
    const reserved = Array.from({ length: size }, () => new Uint8Array(size));
    const setMod = (r, c, v) => {
      if (r >= 0 && c >= 0 && r < size && c < size) {
        grid[r][c] = v ? 1 : 0;
        reserved[r][c] = 1;
      }
    };
    const drawFinder = (r0, c0) => {
      for (let dr = -1; dr <= 7; dr++) {
        for (let dc = -1; dc <= 7; dc++) {
          const r = r0 + dr;
          const c = c0 + dc;
          if (r < 0 || c < 0 || r >= size || c >= size) continue;
          const on =
            (dr >= 0 && dr <= 6 && (dc === 0 || dc === 6)) ||
            (dc >= 0 && dc <= 6 && (dr === 0 || dr === 6)) ||
            (dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4);
          setMod(r, c, on);
        }
      }
    };
    drawFinder(0, 0);
    drawFinder(0, size - 7);
    drawFinder(size - 7, 0);
    for (let i = 8; i < size - 8; i++) {
      setMod(6, i, i % 2 === 0);
      setMod(i, 6, i % 2 === 0);
    }
    setMod(size - 8, 8, 1);
    for (const ar of align) {
      for (const ac of align) {
        if ((ar < 9 && ac < 9) || (ar < 9 && ac > size - 9) || (ar > size - 9 && ac < 9)) continue;
        for (let dr = -2; dr <= 2; dr++)
          for (let dc = -2; dc <= 2; dc++)
            setMod(ar + dr, ac + dc, Math.max(Math.abs(dr), Math.abs(dc)) !== 1);
      }
    }
    // Reserve format & optional version areas before placing data.
    for (let i = 0; i < 9; i++) {
      if (i !== 6) {
        reserved[8][i] = 1;
        reserved[i][8] = 1;
      }
    }
    for (let i = 0; i < 8; i++) {
      reserved[8][size - 1 - i] = 1;
      reserved[size - 1 - i][8] = 1;
    }
    if (VERSION_INFO[ver]) {
      const vi = VERSION_INFO[ver];
      for (let i = 0; i < 18; i++) {
        const bit = (vi >>> i) & 1;
        const r = Math.floor(i / 3);
        const c = size - 11 + (i % 3);
        setMod(r, c, bit);
        setMod(c, r, bit);
      }
    }

    let bitIdx = 0;
    let dirUp = true;
    for (let col = size - 1; col > 0; col -= 2) {
      if (col === 6) col--;
      for (let step = 0; step < size; step++) {
        const r = dirUp ? size - 1 - step : step;
        for (let dc = 0; dc < 2; dc++) {
          const c = col - dc;
          if (reserved[r][c]) continue;
          const byteIdx = bitIdx >> 3;
          const bit = byteIdx < stream.length ? (stream[byteIdx] >>> (7 - (bitIdx & 7))) & 1 : 0;
          grid[r][c] = bit;
          bitIdx++;
        }
      }
      dirUp = !dirUp;
    }

    const maskFns = [
      (r, c) => (r + c) % 2 === 0,
      (r) => r % 2 === 0,
      (_, c) => c % 3 === 0,
      (r, c) => (r + c) % 3 === 0,
      (r, c) => (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0,
      (r, c) => ((r * c) % 2) + ((r * c) % 3) === 0,
      (r, c) => (((r * c) % 2) + ((r * c) % 3)) % 2 === 0,
      (r, c) => (((r + c) % 2) + ((r * c) % 3)) % 2 === 0,
    ];

    function applyMask(m) {
      const g = grid.map((row) => row.slice());
      const fn = maskFns[m];
      for (let r = 0; r < size; r++)
        for (let c = 0; c < size; c++)
          if (!reserved[r][c] && fn(r, c)) g[r][c] ^= 1;
      const fmt = FORMAT_L[m];
      for (let i = 0; i < 15; i++) {
        const b = (fmt >>> i) & 1;
        if (i < 6) g[i][8] = b;
        else if (i < 8) g[i + 1][8] = b;
        else g[size - 15 + i][8] = b;
        if (i < 8) g[8][size - 1 - i] = b;
        else if (i < 9) g[8][15 - i] = b;
        else g[8][14 - i] = b;
      }
      return g;
    }

    function score(g) {
      let s = 0;
      for (let r = 0; r < size; r++) {
        let run = 1;
        for (let c = 1; c < size; c++) {
          if (g[r][c] === g[r][c - 1]) run++;
          else {
            if (run >= 5) s += run - 2;
            run = 1;
          }
        }
        if (run >= 5) s += run - 2;
      }
      for (let c = 0; c < size; c++) {
        let run = 1;
        for (let r = 1; r < size; r++) {
          if (g[r][c] === g[r - 1][c]) run++;
          else {
            if (run >= 5) s += run - 2;
            run = 1;
          }
        }
        if (run >= 5) s += run - 2;
      }
      return s;
    }

    let best = null;
    let bestScore = Infinity;
    for (let m = 0; m < 8; m++) {
      const g = applyMask(m);
      const sc = score(g);
      if (sc < bestScore) {
        bestScore = sc;
        best = g;
      }
    }
    return best;
  }

  function toSvg(text) {
    const mat = encode(text);
    if (!mat) return null;
    const n = mat.length;
    const quiet = 4;
    const dim = n + quiet * 2;
    const svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", `0 0 ${dim} ${dim}`);
    svg.setAttribute("width", "210");
    svg.setAttribute("height", "210");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "QR code");
    const bg = document.createElementNS(svgNS, "rect");
    bg.setAttribute("width", String(dim));
    bg.setAttribute("height", String(dim));
    bg.setAttribute("fill", "#ffffff");
    svg.appendChild(bg);
    const parts = [];
    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        if (mat[r][c]) parts.push(`M${c + quiet},${r + quiet}h1v1h-1z`);
      }
    }
    const path = document.createElementNS(svgNS, "path");
    path.setAttribute("d", parts.join(""));
    path.setAttribute("fill", "#000000");
    svg.appendChild(path);
    return svg;
  }

  const api = { encode, toSvg };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    root.KernelHubQR = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : window);

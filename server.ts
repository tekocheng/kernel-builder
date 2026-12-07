import express from "express";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  createInitialConfigState,
  type BuilderConfigState,
  type DeviceConfig,
} from "./server/configs.ts";
import {
  PlanError,
  generateMatrix,
  generatePlan,
  type MatrixInput,
  type PlanInput,
} from "./server/planner.ts";
import { SAMPLE_MANIFEST_FILES, parseManifestFiles } from "./server/manifest.ts";
import { renderAnyKernelScript } from "./server/ak3.ts";
import { validateBuilderConfig } from "./server/validator.ts";
import { generateSplitPipeline, type PipelineInput } from "./server/pipeline.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env.PORT || 3000);
const isProduction = process.env.NODE_ENV === "production";

const app = express();
app.use(express.json({ limit: "2mb" }));

// In-memory configuration state initialized from the repository's config/* definitions
let configState: BuilderConfigState = createInitialConfigState();

app.get("/api/config", (_req, res) => {
  res.json({
    ...configState,
    sampleManifests: SAMPLE_MANIFEST_FILES,
  });
});

app.post("/api/config/reset", (_req, res) => {
  configState = createInitialConfigState();
  res.json({
    ...configState,
    sampleManifests: SAMPLE_MANIFEST_FILES,
  });
});

app.post("/api/devices", (req, res) => {
  const { key, device } = req.body as { key?: string; device?: DeviceConfig };
  const trimmedKey = (key || "").trim();
  if (!/^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(trimmedKey)) {
    res.status(400).json({ error: `Invalid device key '${trimmedKey}'` });
    return;
  }
  if (!device || !device.ARCH || !device.DEVICE_NAME_1 || (!device.DEFCONFIG_SINGLE && !device.GKI_FRAGMENTS)) {
    res.status(400).json({ error: "Device requires ARCH, DEVICE_NAME_1, and DEFCONFIG_SINGLE or GKI_FRAGMENTS" });
    return;
  }
  configState.devices[trimmedKey] = {
    ARCH: device.ARCH.trim(),
    DEVICE_NAME_1: device.DEVICE_NAME_1.trim(),
    DEVICE_NAME_2: (device.DEVICE_NAME_2 || "").trim(),
    KERNEL_NAME: (device.KERNEL_NAME || "").trim(),
    DEFCONFIG_SINGLE: (device.DEFCONFIG_SINGLE || "").trim(),
    GKI_FRAGMENTS: (device.GKI_FRAGMENTS || "").trim(),
    SUSFS_BRANCH: (device.SUSFS_BRANCH || "gki-android12-5.10").trim(),
    ANYKERNEL_REPO: (device.ANYKERNEL_REPO || "https://github.com/osm0sis/AnyKernel3.git").trim(),
    ANYKERNEL_REF: (device.ANYKERNEL_REF || "master").trim(),
    KBUILD_BUILD_USER: (device.KBUILD_BUILD_USER || trimmedKey).trim(),
    KBUILD_BUILD_HOST: (device.KBUILD_BUILD_HOST || "github-actions").trim(),
  };
  res.json({ devices: configState.devices });
});

app.post("/api/plan", (req, res) => {
  try {
    const input = req.body as PlanInput;
    const result = generatePlan(input, configState);
    res.json(result);
  } catch (err) {
    if (err instanceof PlanError) {
      res.status(400).json({ error: err.message });
      return;
    }
    res.status(500).json({ error: err instanceof Error ? err.message : "Failed to resolve build plan" });
  }
});

app.post("/api/matrix", (req, res) => {
  try {
    const input = req.body as MatrixInput;
    const result = generateMatrix(input, configState);
    res.json(result);
  } catch (err) {
    if (err instanceof PlanError) {
      res.status(400).json({ error: err.message });
      return;
    }
    res.status(500).json({ error: err instanceof Error ? err.message : "Failed to expand build matrix" });
  }
});

app.post("/api/pipeline", (req, res) => {
  try {
    const input = req.body as PipelineInput;
    const result = generateSplitPipeline(input, configState);
    res.json(result);
  } catch (err) {
    if (err instanceof PlanError) {
      res.status(400).json({ error: err.message });
      return;
    }
    res.status(500).json({ error: err instanceof Error ? err.message : "Failed to compute split pipeline" });
  }
});

app.post("/api/manifest/parse", (req, res) => {
  try {
    const {
      files,
      entryFile = "default.xml",
      skip = [],
      kernelPath = "",
      kernelRef = "",
    } = req.body as {
      files?: Record<string, string>;
      entryFile?: string;
      skip?: string[];
      kernelPath?: string;
      kernelRef?: string;
    };
    if (!files || typeof files !== "object") {
      res.status(400).json({ error: "files object mapping XML paths to contents is required" });
      return;
    }
    const result = parseManifestFiles(files, entryFile, skip, kernelPath, kernelRef);
    res.json(result);
  } catch (err) {
    if (err instanceof PlanError) {
      res.status(400).json({ error: err.message });
      return;
    }
    res.status(500).json({ error: err instanceof Error ? err.message : "Failed to parse manifest XML" });
  }
});

app.post("/api/ak3/render", (req, res) => {
  try {
    const {
      style = "kernel-only",
      kernelString = "",
      deviceName1 = "marble",
      deviceName2 = "marblein",
    } = req.body as {
      style?: "kernel-only" | "patch-menu";
      kernelString?: string;
      deviceName1?: string;
      deviceName2?: string;
    };
    if (style !== "kernel-only" && style !== "patch-menu") {
      res.status(400).json({ error: "style must be 'kernel-only' or 'patch-menu'" });
      return;
    }
    if (!kernelString.trim() || !deviceName1.trim()) {
      res.status(400).json({ error: "kernelString and deviceName1 are required" });
      return;
    }
    const script = renderAnyKernelScript({
      style,
      kernelString,
      deviceName1,
      deviceName2,
    });
    res.json({ script });
  } catch (err) {
    res.status(400).json({ error: err instanceof Error ? err.message : "Failed to render AnyKernel3 script" });
  }
});

app.post("/api/validate", (req, res) => {
  try {
    const candidate = (req.body && Object.keys(req.body).length > 0
      ? req.body
      : configState) as BuilderConfigState;
    const result = validateBuilderConfig(candidate);
    res.json(result);
  } catch (err) {
    res.status(400).json({
      valid: false,
      checks: [],
      errors: [err instanceof Error ? err.message : "Validation failed"],
    });
  }
});

async function startServer() {
  if (!isProduction) {
    const { createServer: createViteServer } = await import("vite");
    const vite = await createViteServer({
      server: { middlewareMode: true, hmr: false },
      appType: "spa",
    });
    app.get("/@vite/client", (_req, res) => {
      res.type("application/javascript").send(`
const sheetsMap = new Map();
export function updateStyle(id, content) {
  let style = sheetsMap.get(id);
  if (!style) {
    style = document.createElement("style");
    style.setAttribute("type", "text/css");
    style.setAttribute("data-vite-dev-id", id);
    style.textContent = content;
    document.head.appendChild(style);
    sheetsMap.set(id, style);
  } else {
    style.textContent = content;
  }
}
export function removeStyle(id) {
  const style = sheetsMap.get(id);
  if (style) {
    document.head.removeChild(style);
    sheetsMap.delete(id);
  }
}
export function createHotContext() {
  return {
    data: {},
    accept() {},
    acceptExports() {},
    dispose() {},
    prune() {},
    decline() {},
    invalidate() {},
    on() {},
    off() {},
    send() {},
  };
}
export function injectQuery(url) {
  return url;
}
export class ErrorOverlay {}
`);
    });
    app.use(vite.middlewares);
  } else {
    const distDir = path.join(__dirname, "dist");
    if (fs.existsSync(distDir)) {
      app.use(express.static(distDir));
      app.get("*all", (_req, res) => {
        res.sendFile(path.join(distDir, "index.html"));
      });
    }
  }

  app.listen(PORT, "0.0.0.0", () => {
    console.log(`Kernel Builder Workbench listening on http://0.0.0.0:${PORT}`);
  });
}

startServer().catch((err) => {
  console.error("Failed to start server:", err);
  process.exit(1);
});

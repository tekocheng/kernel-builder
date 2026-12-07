import path from "node:path";
import { XMLParser } from "fast-xml-parser";
import { PlanError, requireSingleLine, safeRelativePath } from "./planner.ts";

export interface ManifestProjectRow {
  url: string;
  revision: string;
  path: string;
}

export interface ManifestParseResult {
  rows: ManifestProjectRow[];
  skipped: string[];
  warnings: string[];
}

export const SAMPLE_MANIFEST_FILES: Record<string, string> = {
  "default.xml": `<manifest>
  <remote name="github" fetch="https://github.com/" />
  <remote name="clo" fetch="https://git.codelinaro.org/clo/la/" />
  <default remote="github" revision="calcite-xiaomi-sm8450" />

  <include name="snippets/sm8450.xml" />

  <project name="aospa-shadedark/android_kernel_xiaomi_sm8450" path="kernel_platform/xiaomi/sm8450" revision="calcite" />
  <project name="LineageOS/android_prebuilts_clang_kernel_linux-x86_clang-r416183b" path="prebuilts/clang/host/linux-x86" />
  <project name="example/deprecated-tool" path="tools/deprecated" />

  <extend-project name="aospa-shadedark/android_kernel_xiaomi_sm8450" path="kernel_platform/xiaomi/sm8450" revision="calcite-5.10.272" />
  <remove-project name="example/deprecated-tool" />
</manifest>`,
  "snippets/sm8450.xml": `<manifest>
  <project name="aospa-shadedark/android_kernel_xiaomi_sm8450-modules" path="kernel_platform/xiaomi/sm8450-modules" revision="calcite" />
  <project name="aospa-shadedark/android_kernel_xiaomi_sm8450-devicetrees" path="kernel_platform/xiaomi/sm8450-devicetrees" revision="calcite" />
</manifest>`,
};

interface ParsedNode {
  tag: string;
  attrs: Record<string, string>;
  children: ParsedNode[];
}

const xmlParser = new XMLParser({
  ignoreAttributes: false,
  attributeNamePrefix: "",
  preserveOrder: true,
  trimValues: false,
});

function toNodes(raw: unknown[]): ParsedNode[] {
  const nodes: ParsedNode[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const record = item as Record<string, unknown>;
    const tag = Object.keys(record).find((k) => k !== ":@" && k !== "#text" && !k.startsWith("?"));
    if (!tag) continue;
    const attrsObj = (record[":@"] as Record<string, unknown>) || {};
    const attrs: Record<string, string> = {};
    for (const [k, v] of Object.entries(attrsObj)) {
      attrs[k] = String(v ?? "");
    }
    const rawChildren = Array.isArray(record[tag]) ? (record[tag] as unknown[]) : [];
    const localTag = tag.includes(":") ? tag.split(":")[1] : tag;
    nodes.push({
      tag: localTag,
      attrs,
      children: toNodes(rawChildren),
    });
  }
  return nodes;
}

function joinRemote(fetch: string, projectName: string): string {
  const f = requireSingleLine(fetch.trim(), "manifest remote fetch");
  const name = requireSingleLine(projectName.trim(), "manifest project name");
  if (!name || name.startsWith("/") || name.split("/").includes("..") || name.includes("\\")) {
    throw new PlanError(`Unsafe manifest project name: '${name}'`);
  }
  if (/\s/.test(f) || /\s/.test(name)) {
    throw new PlanError("Manifest remote fetch URL and project name must not contain whitespace");
  }
  let url = "";
  if (f.startsWith("git@") && f.endsWith(":")) {
    if (!/^git@[^:/]+:$/.test(f)) {
      throw new PlanError(`Unsupported SSH manifest remote fetch URL: '${f}'`);
    }
    url = f + name;
  } else {
    let parsed: URL;
    try {
      parsed = new URL(f);
    } catch {
      throw new PlanError(`Unsupported manifest remote fetch URL: '${f}'; use HTTPS, SSH, or git://`);
    }
    const scheme = parsed.protocol.replace(":", "");
    if (!["https", "ssh", "git"].includes(scheme) || !parsed.hostname) {
      throw new PlanError(`Unsupported manifest remote fetch URL: '${f}'; use HTTPS, SSH, or git://`);
    }
    url = f.replace(/\/+$/, "") + "/" + name;
  }
  try {
    const parsedUrl = new URL(url);
    if (parsedUrl.hostname.toLowerCase() === "github.com" && !url.endsWith(".git")) {
      url += ".git";
    }
  } catch {
    // SCP-style git@ URLs don't parse via new URL
  }
  return url;
}

export function parseManifestFiles(
  files: Record<string, string>,
  entryFile: string,
  skip: string[],
  kernelPath: string,
  kernelRef: string
): ManifestParseResult {
  const normalizedKernelPath = kernelPath ? safeRelativePath(kernelPath, "manifest kernel_path") : "";
  const visited = new Set<string>();
  const active = new Set<string>();
  const expanded: ParsedNode[] = [];
  const warnings: string[] = [];

  function visit(relPath: string): void {
    const safeName = safeRelativePath(relPath, "manifest file");
    if (active.has(safeName)) {
      throw new PlanError(`Manifest include cycle detected at ${safeName}`);
    }
    if (visited.has(safeName)) return;
    const xmlText = files[safeName];
    if (typeof xmlText !== "string") {
      throw new PlanError(`Manifest include not found: ${safeName}`);
    }
    active.add(safeName);
    let parsedRaw: unknown[];
    try {
      parsedRaw = xmlParser.parse(xmlText) as unknown[];
    } catch (err) {
      throw new PlanError(`Invalid manifest XML ${safeName}: ${err instanceof Error ? err.message : String(err)}`);
    }
    const topNodes = toNodes(parsedRaw);
    const root = topNodes.find((n) => n.tag === "manifest");
    if (!root) {
      throw new PlanError(`Expected <manifest> root in ${safeName}`);
    }
    for (const child of root.children) {
      if (child.tag === "include") {
        visit(child.attrs.name || "");
      } else {
        expanded.push(child);
      }
    }
    active.delete(safeName);
    visited.add(safeName);
  }

  visit(entryFile);

  const remotes: Record<string, { fetch: string; revision: string }> = {};
  let defaultRemote = "";
  let defaultRev = "";
  let projects: Array<{ name: string; path: string; remote: string; revision: string }> = [];
  const extendsList: ParsedNode[] = [];
  const removesList: ParsedNode[] = [];

  for (const child of expanded) {
    if (child.tag === "remote") {
      const name = child.attrs.name || "";
      const fetch = child.attrs.fetch || "";
      if (!name || !fetch) {
        throw new PlanError("Manifest <remote> needs both name and fetch");
      }
      remotes[name] = { fetch, revision: child.attrs.revision || "" };
    } else if (child.tag === "default") {
      defaultRemote = child.attrs.remote || defaultRemote;
      defaultRev = child.attrs.revision || defaultRev;
    } else if (child.tag === "project") {
      const name = child.attrs.name || "";
      const projPath = safeRelativePath(child.attrs.path || name, "manifest project path");
      const remote = child.attrs.remote || defaultRemote;
      let revision = child.attrs.revision || "";
      if (!revision && remote in remotes) {
        revision = remotes[remote].revision || "";
      }
      revision = revision || defaultRev;
      if (!name || !remote) {
        throw new PlanError(`Manifest project at ${projPath} needs a name and remote`);
      }
      projects.push({ name, path: projPath, remote, revision });
      for (const nested of child.children) {
        if (nested.tag === "copyfile" || nested.tag === "linkfile") {
          warnings.push(`Manifest <${nested.tag}> in project ${name} is not applied by this builder`);
        } else if (nested.tag === "project") {
          throw new PlanError(`Nested project entries are not supported (under ${name})`);
        }
      }
    } else if (child.tag === "extend-project") {
      extendsList.push(child);
    } else if (child.tag === "remove-project") {
      removesList.push(child);
    } else if (child.tag === "submanifest") {
      throw new PlanError("Manifest <submanifest> is not supported; flatten the manifest before using this builder");
    }
  }

  for (const ext of extendsList) {
    const name = ext.attrs.name || "";
    const matchPath = ext.attrs.path || "";
    const matches = projects.filter((p) => p.name === name && (!matchPath || p.path === matchPath));
    if (matches.length === 0 && (ext.attrs.optional || "false").toLowerCase() !== "true") {
      throw new PlanError(`Manifest <extend-project> did not match project '${name}'`);
    }
    for (const p of matches) {
      if (ext.attrs.remote) p.remote = ext.attrs.remote;
      if (ext.attrs.revision) p.revision = ext.attrs.revision;
      if (ext.attrs["dest-path"]) {
        p.path = safeRelativePath(ext.attrs["dest-path"], "extend-project dest-path");
      }
    }
  }

  for (const rem of removesList) {
    const name = rem.attrs.name || "";
    const matchPath = rem.attrs.path || "";
    const before = projects.length;
    projects = projects.filter((p) => !(p.name === name && (!matchPath || p.path === matchPath)));
    if (before === projects.length && (rem.attrs.optional || "false").toLowerCase() !== "true") {
      throw new PlanError(`Manifest <remove-project> did not match project '${name}'`);
    }
  }

  const rows: ManifestProjectRow[] = [];
  const skipped: string[] = [];
  const seenPaths = new Set<string>();
  let seenKernel = false;

  for (const project of projects) {
    const blob = `${project.path} ${project.name}`;
    if (skip.some((part) => part && blob.includes(part))) {
      skipped.push(project.path);
      continue;
    }
    if (seenPaths.has(project.path)) {
      throw new PlanError(`Manifest contains duplicate project path '${project.path}'`);
    }
    for (const prev of seenPaths) {
      if (project.path.startsWith(prev + "/") || prev.startsWith(project.path + "/")) {
        throw new PlanError(
          `Overlapping manifest project paths '${prev}' and '${project.path}' are not supported`
        );
      }
    }
    seenPaths.add(project.path);
    if (!(project.remote in remotes)) {
      throw new PlanError(`Manifest project ${project.name} references unknown remote '${project.remote}'`);
    }
    const fetch = remotes[project.remote].fetch;
    let revision = project.revision || remotes[project.remote].revision || defaultRev;
    if (!revision) {
      throw new PlanError(`Manifest project ${project.name} at ${project.path} has no revision`);
    }
    revision = requireSingleLine(revision, `manifest revision for ${project.name}`);
    const url = joinRemote(fetch, project.name);
    if (normalizedKernelPath && project.path === normalizedKernelPath) {
      seenKernel = true;
      if (kernelRef) {
        revision = requireSingleLine(kernelRef, "manifest kernel revision override");
      }
    }
    rows.push({ url, revision, path: path.posix.normalize(project.path) });
  }

  if (normalizedKernelPath && !seenKernel) {
    throw new PlanError(
      `Manifest has no project at kernel_path '${normalizedKernelPath}' (it may have been removed or skipped)`
    );
  }

  return { rows, skipped, warnings };
}

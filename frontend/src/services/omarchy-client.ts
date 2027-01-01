import { z } from "zod";
import { refusDe } from "./erreur-api";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

/** Response → zod validation → typed data → UI, not response → `as` → hope
 * (the debt this file used to carry — `response.json() as Promise<T>` cast
 * whatever the server sent straight into the type system with no check).
 * Each exported type below is `z.infer` from its schema, so a validated
 * payload and its TypeScript type can never drift apart. */
async function fetchValidated<S extends z.ZodTypeAny>(
  path: string,
  schema: S,
  init?: RequestInit,
): Promise<z.infer<S>> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...init?.headers },
    ...init,
  });
  if (!response.ok) throw await refusDe(response);
  const json: unknown = await response.json();
  const parsed = schema.safeParse(json);
  if (!parsed.success) {
    throw new Error(`Invalid response shape for ${path}: ${parsed.error.message}`);
  }
  return parsed.data;
}

const OmarchyRuntimeStatusSchema = z.object({
  status: z.enum(["ready", "degraded", "not_installed", "unbound"]),
  ready: z.boolean(),
  available: z.boolean(),
  status_detail: z.string(),
  skill_registered: z.boolean(),
  cli_available: z.boolean(),
  shell_available: z.boolean(),
  skill_available: z.boolean(),
});
export type OmarchyRuntimeStatus = z.infer<typeof OmarchyRuntimeStatusSchema>;

const OmarchyHealthSchema = z.object({
  status: z.string(),
  detected: z.boolean(),
  cli_available: z.boolean(),
  cli_path: z.string().nullable(),
  skill_available: z.boolean(),
  skill_file: z.string().nullable(),
  skill_source: z.string().nullable(),
  hermes_home: z.string(),
  config_roots: z.array(z.string()),
  protected_roots: z.array(z.string()),
  detail: z.string(),
  runtime: OmarchyRuntimeStatusSchema,
});
export type OmarchyHealth = z.infer<typeof OmarchyHealthSchema>;

const OmarchyCapabilitySchema = z.object({
  id: z.string(),
  kind: z.enum(["read", "mutation"]),
  description: z.string(),
  argv: z.array(z.string()),
  requires_human_validation: z.boolean(),
  frontend_surface: z.string(),
});
export type OmarchyCapability = z.infer<typeof OmarchyCapabilitySchema>;

const OmarchyCapabilityDirectorySchema = z.object({
  capabilities: z.array(OmarchyCapabilitySchema),
});
export type OmarchyCapabilityDirectory = z.infer<typeof OmarchyCapabilityDirectorySchema>;

const OmarchyConfigEntrySchema = z.object({
  path: z.string(),
  exists: z.boolean(),
  size_bytes: z.number().nullable(),
  modified_at: z.number().nullable(),
  sha256: z.string().nullable(),
});
export type OmarchyConfigEntry = z.infer<typeof OmarchyConfigEntrySchema>;

const OmarchyConfigInventorySchema = z.object({
  root: z.string(),
  entries: z.array(OmarchyConfigEntrySchema),
  existing_count: z.number(),
  known_count: z.number(),
});
export type OmarchyConfigInventory = z.infer<typeof OmarchyConfigInventorySchema>;

const OmarchyConfigReadResultSchema = z.object({
  path: z.string(),
  exists: z.boolean(),
  readable: z.boolean(),
  content: z.string().nullable(),
  sha256: z.string().optional(),
  reason: z.string(),
});
export type OmarchyConfigReadResult = z.infer<typeof OmarchyConfigReadResultSchema>;

const OmarchyConfigBackupSchema = z.object({
  path: z.string(),
  size_bytes: z.number().nullable(),
  modified_at: z.number().nullable(),
  sha256: z.string().nullable(),
});
export type OmarchyConfigBackup = z.infer<typeof OmarchyConfigBackupSchema>;

const OmarchyConfigBackupsResultSchema = z.object({
  path: z.string(),
  backups: z.array(OmarchyConfigBackupSchema),
  available: z.boolean(),
  reason: z.string(),
});
export type OmarchyConfigBackupsResult = z.infer<typeof OmarchyConfigBackupsResultSchema>;

const OmarchyConfigWriteResultSchema = z.object({
  path: z.string(),
  executed: z.boolean(),
  verified: z.boolean(),
  verdict: z.string(),
  reason: z.string(),
  backup_path: z.string().nullable(),
  observed_sha256: z.string().nullable(),
});
export type OmarchyConfigWriteResult = z.infer<typeof OmarchyConfigWriteResultSchema>;

const OmarchyConfigRestoreResultSchema = z.object({
  path: z.string(),
  executed: z.boolean(),
  verified: z.boolean(),
  verdict: z.string(),
  reason: z.string(),
  backup_path: z.string(),
  observed_sha256: z.string().nullable(),
  source_sha256: z.string().optional(),
});
export type OmarchyConfigRestoreResult = z.infer<typeof OmarchyConfigRestoreResultSchema>;

const OmarchyPluginEntrySchema = z.object({
  name: z.string(),
  path: z.string(),
  kind: z.enum(["directory", "file"]),
  modified_at: z.number().nullable(),
});
export type OmarchyPluginEntry = z.infer<typeof OmarchyPluginEntrySchema>;

const OmarchyPluginInventorySchema = z.object({
  root: z.string(),
  plugins: z.array(OmarchyPluginEntrySchema),
  available: z.boolean(),
});
export type OmarchyPluginInventory = z.infer<typeof OmarchyPluginInventorySchema>;

const BackendHttpCapabilitySchema = z.object({
  path: z.string(),
  methods: z.array(z.string()),
  name: z.string(),
  summary: z.string(),
  tags: z.array(z.string()),
});
export type BackendHttpCapability = z.infer<typeof BackendHttpCapabilitySchema>;

const BackendHttpCapabilityDirectorySchema = z.object({
  capabilities: z.array(BackendHttpCapabilitySchema),
  total: z.number(),
});
export type BackendHttpCapabilityDirectory = z.infer<typeof BackendHttpCapabilityDirectorySchema>;

const OmarchyThemeListResultSchema = z.object({
  themes: z.array(z.string()),
  executed: z.boolean(),
  exit_code: z.number().nullable(),
  verdict: z.string(),
  reason: z.string(),
});
export type OmarchyThemeListResult = z.infer<typeof OmarchyThemeListResultSchema>;

const OmarchyThemeCurrentResultSchema = z.object({
  theme: z.string(),
  executed: z.boolean(),
  exit_code: z.number().nullable(),
  verdict: z.string(),
  reason: z.string(),
});
export type OmarchyThemeCurrentResult = z.infer<typeof OmarchyThemeCurrentResultSchema>;

const OmarchyThemePaletteSchema = z.object({
  theme: z.string(),
  mode: z.string(),
  source: z.string().nullable(),
  colors: z.record(z.string(), z.string()),
  available: z.boolean(),
  reason: z.string(),
});
export type OmarchyThemePalette = z.infer<typeof OmarchyThemePaletteSchema>;

const OmarchyThemeSetResultSchema = z.object({
  name: z.string().nullable(),
  executed: z.boolean(),
  verified: z.boolean(),
  reason: z.string(),
  mutation: z.object({
    exit_code: z.number().nullable(),
    verdict: z.string(),
    reason: z.string(),
  }),
  verification: z
    .object({
      executed: z.boolean(),
      exit_code: z.number().nullable(),
      verdict: z.string(),
      verified: z.boolean(),
      detail: z.string(),
    })
    .nullable(),
});
export type OmarchyThemeSetResult = z.infer<typeof OmarchyThemeSetResultSchema>;

const OmarchyShellResultSchema = z.object({
  operation: z.string(),
  executed: z.boolean(),
  verified: z.boolean(),
  verdict: z.string(),
  exit_code: z.number().nullable(),
  stdout: z.string(),
  stderr: z.string(),
  reason: z.string(),
});
export type OmarchyShellResult = z.infer<typeof OmarchyShellResultSchema>;

export const omarchyClient = {
  health: () => fetchValidated("/system/integrations/omarchy/health", OmarchyHealthSchema),
  capabilities: () => fetchValidated("/system/integrations/omarchy/capabilities", OmarchyCapabilityDirectorySchema),
  config: () => fetchValidated("/bridge/omarchy/config", OmarchyConfigInventorySchema),
  configRead: (path: string) => fetchValidated(`/bridge/omarchy/config/read?path=${encodeURIComponent(path)}`, OmarchyConfigReadResultSchema),
  configBackups: (path: string) => fetchValidated(`/bridge/omarchy/config/backups?path=${encodeURIComponent(path)}`, OmarchyConfigBackupsResultSchema),
  writeConfig: (path: string, content: string, context?: { project_id?: string; task_id?: string }) =>
    fetchValidated("/bridge/omarchy/config/write", OmarchyConfigWriteResultSchema, {
      method: "POST",
      body: JSON.stringify({ path, content, ...context }),
    }),
  restoreConfig: (path: string, backup_path: string, context?: { project_id?: string; task_id?: string }) =>
    fetchValidated("/bridge/omarchy/config/restore", OmarchyConfigRestoreResultSchema, {
      method: "POST",
      body: JSON.stringify({ path, backup_path, ...context }),
    }),
  plugins: () => fetchValidated("/bridge/omarchy/plugins", OmarchyPluginInventorySchema),
  backendCapabilities: () => fetchValidated("/bridge/api/capabilities", BackendHttpCapabilityDirectorySchema),
  shell: (operation: string, context?: { project_id?: string; task_id?: string }) =>
    fetchValidated("/bridge/omarchy/shell", OmarchyShellResultSchema, {
      method: "POST",
      body: JSON.stringify({ operation, ...context }),
    }),
  themes: () => fetchValidated("/bridge/omarchy/themes", OmarchyThemeListResultSchema),
  currentTheme: () => fetchValidated("/bridge/omarchy/theme/current", OmarchyThemeCurrentResultSchema),
  // Palette réellement lue du thème actif sur disque, pas les tokens
  // SODIUM fixes de ce cockpit — deux systèmes de couleur distincts.
  themeColors: () => fetchValidated("/bridge/omarchy/theme/colors", OmarchyThemePaletteSchema),
  setTheme: (name: string) =>
    fetchValidated("/bridge/omarchy/theme/set", OmarchyThemeSetResultSchema, {
      method: "POST",
      body: JSON.stringify({ name }),
    }),
};

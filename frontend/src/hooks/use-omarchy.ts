"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { omarchyClient } from "@/services/omarchy-client";

const OMARCHY_QUERY = ["omarchy"] as const;

export function useOmarchyHealth() { return useQuery({ queryKey: [...OMARCHY_QUERY, "health"], queryFn: omarchyClient.health, staleTime: 30_000 }); }
export function useOmarchyCapabilities() { return useQuery({ queryKey: [...OMARCHY_QUERY, "capabilities"], queryFn: omarchyClient.capabilities, staleTime: 5 * 60_000 }); }
export function useOmarchyConfig() { return useQuery({ queryKey: [...OMARCHY_QUERY, "config"], queryFn: omarchyClient.config, staleTime: 30_000 }); }
export function useOmarchyConfigFile(path: string, enabled = true) { return useQuery({ queryKey: [...OMARCHY_QUERY, "config", "content", path], queryFn: () => omarchyClient.configRead(path), enabled: enabled && Boolean(path), staleTime: 0 }); }
export function useOmarchyConfigBackups(path: string, enabled = true) { return useQuery({ queryKey: [...OMARCHY_QUERY, "config", "backups", path], queryFn: () => omarchyClient.configBackups(path), enabled: enabled && Boolean(path), staleTime: 0 }); }
export function useOmarchyPlugins() { return useQuery({ queryKey: [...OMARCHY_QUERY, "plugins"], queryFn: omarchyClient.plugins, staleTime: 30_000 }); }
export function useBackendCapabilities() { return useQuery({ queryKey: ["backend", "capabilities"], queryFn: omarchyClient.backendCapabilities, staleTime: 60_000 }); }
export function useOmarchyThemes(enabled = true) { return useQuery({ queryKey: [...OMARCHY_QUERY, "themes"], queryFn: omarchyClient.themes, enabled, staleTime: 60_000 }); }
export function useOmarchyCurrentTheme(enabled = true) { return useQuery({ queryKey: [...OMARCHY_QUERY, "theme", "current"], queryFn: omarchyClient.currentTheme, enabled, staleTime: 15_000 }); }
export function useOmarchyThemeColors(enabled = true) { return useQuery({ queryKey: [...OMARCHY_QUERY, "theme", "colors"], queryFn: omarchyClient.themeColors, enabled, staleTime: 15_000 }); }

export function useSetOmarchyTheme() {
  const queryClient = useQueryClient();
  return useMutation({ mutationFn: (name: string) => omarchyClient.setTheme(name), onSuccess: () => {
    void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "themes"] });
    void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "theme", "current"] });
    void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "theme", "palette"] });
  } });
}

export function useWriteOmarchyConfig() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ path, content, project_id, task_id }: { path: string; content: string; project_id?: string; task_id?: string }) => omarchyClient.writeConfig(path, content, { project_id, task_id }),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "config"] });
      void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "config", "content", result.path] });
      void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "config", "backups", result.path] });
      void queryClient.invalidateQueries({ queryKey: ["backend", "capabilities"] });
    },
  });
}

export function useRestoreOmarchyConfig() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ path, backup_path, project_id, task_id }: { path: string; backup_path: string; project_id?: string; task_id?: string }) => omarchyClient.restoreConfig(path, backup_path, { project_id, task_id }),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "config"] });
      void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "config", "content", result.path] });
      void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "config", "backups", result.path] });
    },
  });
}

export function useOmarchyShellOperation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ operation, project_id, task_id }: { operation: string; project_id?: string; task_id?: string }) => omarchyClient.shell(operation, { project_id, task_id }),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "health"] });
      if (result.operation === "apply_theme") {
        void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "theme", "current"] });
        void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "themes"] });
        void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "theme", "palette"] });
      }
      if (result.operation === "rescan_plugins") void queryClient.invalidateQueries({ queryKey: [...OMARCHY_QUERY, "plugins"] });
      void queryClient.invalidateQueries({ queryKey: ["backend", "capabilities"] });
    },
  });
}

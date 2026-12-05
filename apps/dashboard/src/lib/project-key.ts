"use client";

import { useCallback, useEffect, useState } from "react";

export type KeyScope = "embed";

function storageKey(projectId: string, scope: KeyScope): string {
  return `embaid.${scope}.${projectId}`;
}

export function useProjectKey(
  projectId: string | null,
  scope: KeyScope = "embed",
): {
  key: string | null;
  setKey: (value: string) => void;
  clearKey: () => void;
} {
  const [key, setKeyState] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId) {
      setKeyState(null);
      return;
    }
    setKeyState(window.localStorage.getItem(storageKey(projectId, scope)));
  }, [projectId, scope]);

  const setKey = useCallback(
    (value: string) => {
      if (!projectId) return;
      const trimmed = value.trim();
      window.localStorage.setItem(storageKey(projectId, scope), trimmed);
      setKeyState(trimmed);
    },
    [projectId, scope],
  );

  const clearKey = useCallback(() => {
    if (!projectId) return;
    window.localStorage.removeItem(storageKey(projectId, scope));
    setKeyState(null);
  }, [projectId, scope]);

  return { key, setKey, clearKey };
}

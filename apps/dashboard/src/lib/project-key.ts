"use client";

import { useCallback, useSyncExternalStore } from "react";

// Holds the publishable key the user deployed on /embed, which unlocks the
// dashboard's floating bot.
export type KeyScope = "embed";

const KEY_CHANGE_EVENT = "embaid:project-key-change";

function storageKey(projectId: string, scope: KeyScope): string {
  return `embaid.${scope}.${projectId}`;
}

function subscribe(callback: () => void): () => void {
  window.addEventListener("storage", callback);
  window.addEventListener(KEY_CHANGE_EVENT, callback);
  return () => {
    window.removeEventListener("storage", callback);
    window.removeEventListener(KEY_CHANGE_EVENT, callback);
  };
}

export function useProjectKey(
  projectId: string | null,
  scope: KeyScope = "embed",
): {
  key: string | null;
  setKey: (value: string) => void;
  clearKey: () => void;
} {
  const key = useSyncExternalStore(
    subscribe,
    () => (projectId ? window.localStorage.getItem(storageKey(projectId, scope)) : null),
    () => null,
  );

  const setKey = useCallback(
    (value: string) => {
      if (!projectId) return;
      const trimmed = value.trim();
      window.localStorage.setItem(storageKey(projectId, scope), trimmed);
      window.dispatchEvent(new Event(KEY_CHANGE_EVENT));
    },
    [projectId, scope],
  );

  const clearKey = useCallback(() => {
    if (!projectId) return;
    window.localStorage.removeItem(storageKey(projectId, scope));
    window.dispatchEvent(new Event(KEY_CHANGE_EVENT));
  }, [projectId, scope]);

  return { key, setKey, clearKey };
}

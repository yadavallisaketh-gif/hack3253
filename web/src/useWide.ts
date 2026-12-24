import { useSyncExternalStore } from "react";

const query = window.matchMedia("(min-width: 900px)");

function subscribe(changed: () => void) {
  query.addEventListener("change", changed);
  return () => query.removeEventListener("change", changed);
}

/** True when there is room for two columns. styles.css uses the same width. */
export const useWide = () => useSyncExternalStore(subscribe, () => query.matches);

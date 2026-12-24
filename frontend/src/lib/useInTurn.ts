import { useCallback, useRef } from "react";

/** Runs a page's saves one after another, in the order they were asked
 *  for. Two boxes left quickly used to be on their way together, and
 *  the slower answer put the older sheet back on the page. */
export function useInTurn(): <T>(work: () => Promise<T>) => Promise<T> {
  const last = useRef<Promise<unknown>>(Promise.resolve());
  return useCallback(<T,>(work: () => Promise<T>): Promise<T> => {
    const mine = last.current.then(work, work);
    last.current = mine.catch(() => undefined);
    return mine;
  }, []);
}

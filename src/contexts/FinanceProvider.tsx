import type { ReactNode } from "react";
import { FinanceContext, useFinanceState } from "./finance-state";

export function FinanceProvider({ children }: { children: ReactNode }) {
  const state = useFinanceState();
  return <FinanceContext.Provider value={state}>{children}</FinanceContext.Provider>;
}

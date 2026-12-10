"use client";

import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";
import { ApiError, errorMessage } from "./api/client";

export function QueryProvider({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            refetchOnWindowFocus: false,
            // The backend already retries its own upstream calls (telemetry, LLM), so a
            // 502/503/504 is final; only transient transport errors and bare 500s are retried.
            retry: (count, err) => {
              if (count >= 2) return false;
              if (!(err instanceof ApiError)) return true;
              return err.status === 500;
            },
          },
        },
        queryCache: new QueryCache(),
        mutationCache: new MutationCache({
          onError: (err, _vars, _ctx, mutation) => {
            if (mutation.options.meta?.silent) return;
            toast.error(errorMessage(err));
          },
        }),
      }),
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

declare module "@tanstack/react-query" {
  interface Register {
    mutationMeta: { silent?: boolean };
  }
}

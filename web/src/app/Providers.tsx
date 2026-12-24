import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { ApiError } from "@/lib/api";
import { I18nProvider, type Language } from "@/lib/i18n";
import { SessionProvider } from "./session";

export function Providers({ children, language }: { children: ReactNode; language?: Language }) {
  const [queries] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            networkMode: "always", // let a request fail, so the person sees why nothing loads
            retry: (count, error) => count < 2 && error instanceof ApiError && error.status >= 500,
          },
          mutations: { networkMode: "always" },
        },
      }),
  );
  return (
    <QueryClientProvider client={queries}>
      <I18nProvider {...(language ? { initial: language } : {})}>
        <SessionProvider>{children}</SessionProvider>
      </I18nProvider>
    </QueryClientProvider>
  );
}
